"""Google sign-in behind the MCP SDK's OAuth authorization endpoints."""
from base64 import urlsafe_b64encode
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from os import environ
from pathlib import Path
from re import fullmatch
from secrets import compare_digest, token_urlsafe
import sqlite3
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from anyio import to_thread
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
    RefreshToken, RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse

SCOPE = 'construction'
GOOGLE_AUTHORIZE = 'https://accounts.google.com/o/oauth2/v2/auth'
GOOGLE_TOKEN = 'https://oauth2.googleapis.com/token'
GOOGLE_KEYS = 'https://www.googleapis.com/oauth2/v3/certs'
GOOGLE_ISSUERS = ('https://accounts.google.com', 'accounts.google.com')
CALLBACK = '/oauth/google/callback'
START = '/oauth/google/start'
COOKIE = '__Secure-lego-oauth'
LOGIN_SECONDS = 600
CODE_SECONDS = 60
ACCESS_SECONDS = 3600
SESSION_SECONDS = 7 * 86400
NO_CACHE = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}
CHATGPT_ORIGIN = 'https://chatgpt.com/'
CHATGPT_LEGACY_CALLBACK = CHATGPT_ORIGIN + 'connector_platform_oauth_redirect'
CHATGPT_CALLBACK_PATTERN = r'https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]+'


def https_url(value, *, origin=False):
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or (origin and parsed.path not in ('', '/'))):
        raise ValueError('Expected an HTTPS origin or exact HTTPS callback URL')
    return str(AnyHttpUrl(value))


@dataclass(frozen=True)
class Config:
    origin: str
    google_id: str
    google_secret: str
    emails: frozenset[str]
    redirects: frozenset[str]

    @classmethod
    def from_env(cls):
        def required(name):
            value = environ.get(name, '').strip()
            if not value:
                raise ValueError(f'{name} is required for HTTP transport')
            return value

        origin = https_url(required('MCP_PUBLIC_ORIGIN'), origin=True).rstrip('/')
        emails = frozenset(value.strip().casefold() for value in required('GOOGLE_ALLOWED_EMAILS').split(',')
                           if value.strip())
        redirects = frozenset(https_url(value.strip()) for value in required('MCP_OAUTH_REDIRECT_URIS').split(',')
                              if value.strip())
        if not emails or any('@' not in email for email in emails) or not redirects:
            raise ValueError('Configure allowed Google emails and OAuth redirect URLs')
        return cls(origin, required('GOOGLE_CLIENT_ID'), required('GOOGLE_CLIENT_SECRET'), emails, redirects)

    def allows_redirect(self, uri: str) -> bool:
        if uri == CHATGPT_ORIGIN:
            return False
        return uri in self.redirects or (
            CHATGPT_ORIGIN in self.redirects
            and (uri == CHATGPT_LEGACY_CALLBACK or fullmatch(CHATGPT_CALLBACK_PATTERN, uri) is not None)
        )

    @property
    def resource(self):
        return f'{self.origin}/mcp'

    @property
    def callback(self):
        return self.origin + CALLBACK

    def settings(self):
        return AuthSettings(
            issuer_url=self.origin,
            resource_server_url=self.resource,
            required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE],
            ),
            revocation_options=RevocationOptions(enabled=True),
        )


class GoogleIdentity:
    def __init__(self, config: Config):
        self.config = config
        self.keys = jwt.PyJWKClient(GOOGLE_KEYS, timeout=5)

    async def exchange(self, code, nonce, verifier):
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(GOOGLE_TOKEN, data={
                'code': code, 'grant_type': 'authorization_code', 'redirect_uri': self.config.callback,
                'client_id': self.config.google_id, 'client_secret': self.config.google_secret,
                'code_verifier': verifier,
            })
            response.raise_for_status()
            token = response.json()['id_token']
        return await to_thread.run_sync(self.verify, token, nonce)

    def verify(self, token, nonce):
        claims = jwt.decode(
            token, self.keys.get_signing_key_from_jwt(token).key, algorithms=['RS256'],
            audience=self.config.google_id, issuer=GOOGLE_ISSUERS,
            options={'require': ['sub', 'iss', 'aud', 'exp', 'iat', 'nonce']},
        )
        if (claims['nonce'] != nonce or claims.get('email_verified') is not True
                or not isinstance(claims.get('email'), str)
                or not claims['sub']
                or claims.get('azp', self.config.google_id) != self.config.google_id
                or isinstance(claims['aud'], list) and claims.get('azp') != self.config.google_id):
            raise ValueError('Unverified Google identity')
        return claims['sub'], claims['email'].casefold()


@dataclass
class Login:
    client_id: str
    params: AuthorizationParams
    nonce: str
    verifier: str
    expires_at: float
    cookie: str | None = None


class Code(AuthorizationCode):
    email: str


@dataclass
class Session:
    access: AccessToken
    refresh: RefreshToken
    email: str


class GoogleOAuth:
    """Google OAuth with optional durable client and session storage."""
    def __init__(self, config, storage: Path, identity=None, *, postgres=None):
        self.config = config
        self.identity = identity if identity is not None else GoogleIdentity(config)
        self.postgres = postgres
        self.client_store = storage / 'clients.sqlite3'
        if postgres is None:
            storage.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.client_store.touch(mode=0o600, exist_ok=True)
            with closing(sqlite3.connect(self.client_store)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, metadata TEXT NOT NULL)')
        elif self.client_store.is_file():
            # Existing registrations can be retained when moving off the volume.
            # Import only known data and never overwrite PostgreSQL registrations.
            with closing(sqlite3.connect(self.client_store)) as db:
                rows = db.execute('SELECT id, metadata FROM clients').fetchall()
            postgres.import_clients(rows)
        self.logins = {}
        self.codes = {}
        self.by_access = {}
        self.by_refresh = {}

    async def get_client(self, client_id):
        if self.postgres is not None:
            metadata = await to_thread.run_sync(self.postgres.get_client, client_id)
        else:
            with closing(sqlite3.connect(self.client_store)) as db:
                row = db.execute('SELECT metadata FROM clients WHERE id = ?', (client_id,)).fetchone()
            metadata = row[0] if row else None
        return OAuthClientInformationFull.model_validate_json(metadata) if metadata else None

    async def register_client(self, client_info: OAuthClientInformationFull):
        if not client_info.redirect_uris or any(not self.config.allows_redirect(str(uri)) for uri in client_info.redirect_uris):
            raise RegistrationError('invalid_redirect_uri', 'Redirect URL is not configured')
        metadata = client_info.model_dump_json()
        if self.postgres is not None:
            inserted = await to_thread.run_sync(self.postgres.register_client, client_info.client_id, metadata)
        else:
            with closing(sqlite3.connect(self.client_store)) as db, db:
                inserted = db.execute(
                    'INSERT INTO clients SELECT ?, ? WHERE (SELECT COUNT(*) FROM clients) < 1024',
                    (client_info.client_id, metadata),
                ).rowcount == 1
        if not inserted:
            raise RegistrationError('invalid_client_metadata', 'Registration capacity reached')

    def purge(self):
        now = time()
        for store in (self.logins, self.codes):
            for key, entry in tuple(store.items()):
                if entry.expires_at <= now:
                    del store[key]
        for session in tuple(self.by_refresh.values()):
            if session.refresh.expires_at <= now:
                self.drop(session)

    async def authorize(self, client, params):
        if params.resource not in (None, self.config.resource):
            raise AuthorizeError('invalid_request', 'Unknown MCP resource')
        if not self.config.allows_redirect(str(params.redirect_uri)):
            raise AuthorizeError('invalid_request', 'Redirect URL is not configured')
        if params.scopes and params.scopes != [SCOPE]:
            raise AuthorizeError('invalid_scope', 'Unknown construction scope')
        self.purge()
        if len(self.logins) >= 256:
            raise AuthorizeError('temporarily_unavailable', 'Too many active sign-ins')
        state = token_urlsafe(32)
        self.logins[state] = Login(client.client_id, params, token_urlsafe(32),
                                  token_urlsafe(32), time() + LOGIN_SECONDS)
        return construct_redirect_uri(self.config.origin + START, request=state)

    async def start(self, request: Request):
        state = request.query_params.get('request', '')
        login = self.logins.get(state)
        if login is None or login.cookie is not None or login.expires_at <= time():
            return PlainTextResponse('Sign-in expired. Start again.', 400, headers=NO_CACHE)
        login.cookie = token_urlsafe(32)
        destination = GOOGLE_AUTHORIZE + '?' + urlencode({
            'client_id': self.config.google_id, 'redirect_uri': self.config.callback,
            'response_type': 'code', 'scope': 'openid email', 'state': state,
            'nonce': login.nonce, 'prompt': 'select_account', 'code_challenge_method': 'S256',
            'code_challenge': urlsafe_b64encode(sha256(login.verifier.encode()).digest()).decode().rstrip('='),
        })
        response = RedirectResponse(destination, status_code=303, headers=NO_CACHE)
        response.set_cookie(COOKIE, login.cookie, max_age=LOGIN_SECONDS,
                            path=CALLBACK, secure=True, httponly=True, samesite='lax')
        return response

    async def callback(self, request: Request):
        state = request.query_params.get('state', '')
        login = self.logins.get(state)
        cookie = request.cookies.get(COOKIE, '')
        if (login is None or login.cookie is None or login.expires_at <= time()
                or not compare_digest(cookie.encode(), login.cookie.encode())):
            return PlainTextResponse('Invalid or expired sign-in.', 400, headers=NO_CACHE)
        del self.logins[state]
        params = login.params

        def respond(**values):
            destination = construct_redirect_uri(str(params.redirect_uri), state=params.state, **values)
            response = RedirectResponse(destination, status_code=303, headers=NO_CACHE)
            response.delete_cookie(COOKIE, path=CALLBACK, secure=True, httponly=True, samesite='lax')
            return response

        code = request.query_params.get('code')
        if not code or 'error' in request.query_params:
            return respond(error='access_denied')
        try:
            subject, email = await self.identity.exchange(code, login.nonce, login.verifier)
        except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError):
            return respond(error='access_denied')
        if email not in self.config.emails:
            return respond(error='access_denied')
        code = token_urlsafe(32)
        self.codes[code] = Code(
            code=code, scopes=[SCOPE], expires_at=time() + CODE_SECONDS, client_id=login.client_id,
            redirect_uri=params.redirect_uri, redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            code_challenge=params.code_challenge, resource=self.config.resource, subject=subject, email=email,
        )
        return respond(code=code)

    async def load_authorization_code(self, client, authorization_code):
        code = self.codes.get(authorization_code)
        if code and code.client_id == client.client_id and code.expires_at > time():
            return code
        return None

    async def exchange_authorization_code(self, client, authorization_code):
        if (authorization_code.client_id != client.client_id or authorization_code.expires_at <= time()
                or self.codes.pop(authorization_code.code, None) is None):
            raise TokenError('invalid_grant')
        self.purge()
        if authorization_code.email not in self.config.emails:
            raise TokenError('invalid_grant')
        return await self.issue(client.client_id, authorization_code.subject, authorization_code.email,
                                authorization_code.scopes, int(time()) + SESSION_SECONDS)

    def new_session(self, client_id, subject, email, scopes, deadline):
        now = int(time())
        access = AccessToken(
            token=token_urlsafe(32), client_id=client_id, subject=subject, scopes=scopes,
            expires_at=min(now + ACCESS_SECONDS, deadline), resource=self.config.resource,
        )
        refresh = RefreshToken(token=token_urlsafe(32), client_id=client_id, subject=subject,
                               scopes=scopes, expires_at=deadline)
        return Session(access, refresh, email)

    @staticmethod
    def response(session):
        access, refresh = session.access, session.refresh
        return OAuthToken(access_token=access.token, refresh_token=refresh.token,
                          expires_in=max(0, access.expires_at - int(time())), scope=' '.join(access.scopes))

    async def issue(self, client_id, subject, email, scopes, deadline):
        session = self.new_session(client_id, subject, email, scopes, deadline)
        if self.postgres is not None:
            if not await to_thread.run_sync(self.postgres.issue, session):
                raise TokenError('invalid_grant', 'Session capacity reached')
        else:
            if len(self.by_refresh) >= 1024:
                raise TokenError('invalid_grant', 'Session capacity reached')
            self.by_access[session.access.token] = session
            self.by_refresh[session.refresh.token] = session
        return self.response(session)

    async def load_access_token(self, token):
        if self.postgres is not None:
            row = await to_thread.run_sync(self.postgres.load, token, self.config.resource)
            if row and row.email in self.config.emails:
                return AccessToken(token=token, client_id=row.client_id, subject=row.subject,
                                   scopes=row.scopes, resource=row.resource, expires_at=row.access_expires)
            return None
        session = self.by_access.get(token)
        if session and session.access.expires_at > time() and session.email in self.config.emails:
            return session.access
        return None

    async def stored_refresh(self, client, token):
        row = await to_thread.run_sync(lambda: self.postgres.load(token, self.config.resource, refresh=True))
        if row and row.client_id == client.client_id and row.email in self.config.emails:
            return row
        return None

    async def load_refresh_token(self, client, refresh_token):
        if self.postgres is not None:
            row = await self.stored_refresh(client, refresh_token)
            if row:
                return RefreshToken(token=refresh_token, client_id=row.client_id, subject=row.subject,
                                    scopes=row.scopes, expires_at=row.refresh_expires)
            return None
        session = self.by_refresh.get(refresh_token)
        if (session and session.refresh.client_id == client.client_id
                and session.refresh.expires_at > time() and session.email in self.config.emails):
            return session.refresh
        return None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        if self.postgres is not None:
            row = await self.stored_refresh(client, refresh_token.token)
            if row is None:
                raise TokenError('invalid_grant')
            session = self.new_session(row.client_id, row.subject, row.email, scopes, row.refresh_expires)
            if not await to_thread.run_sync(self.postgres.rotate, refresh_token.token, session):
                raise TokenError('invalid_grant')
            return self.response(session)
        token = await self.load_refresh_token(client, refresh_token.token)
        if token is None:
            raise TokenError('invalid_grant')
        session = self.by_refresh[token.token]
        self.drop(session)
        return await self.issue(client.client_id, token.subject, session.email, scopes, token.expires_at)

    def drop(self, session):
        self.by_access.pop(session.access.token, None)
        self.by_refresh.pop(session.refresh.token, None)

    async def revoke_token(self, token):
        if self.postgres is not None:
            await to_thread.run_sync(self.postgres.revoke, token.token, token.client_id, self.config.resource)
            return
        session = self.by_access.get(token.token) or self.by_refresh.get(token.token)
        if session:
            self.drop(session)


class OAuthRequestPolicy:
    """Bound public OAuth request bodies and validate the token resource."""
    def __init__(self, app, resource):
        self.app = app
        self.resource = resource

    async def __call__(self, scope, receive, send):
        if (scope['type'] != 'http' or scope['method'] != 'POST'
                or scope['path'] not in ('/register', '/token', '/revoke')):
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            chunk = message.get('body', b'')
            if len(body) + len(chunk) > 16_384:
                await JSONResponse({'error': 'invalid_request'}, 413, headers=NO_CACHE)(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get('more_body'):
                break

        if scope['path'] == '/token':
            content_type = Headers(scope=scope).get('content-type', '').partition(';')[0].strip().lower()
            try:
                if content_type != 'application/x-www-form-urlencoded':
                    raise ValueError('Expected URL-encoded OAuth token request')
                resources = parse_qs(body.decode('utf-8'), keep_blank_values=True).get('resource')
            except ValueError:
                await JSONResponse({'error': 'invalid_request'}, 400, headers=NO_CACHE)(scope, receive, send)
                return
            if resources is not None and resources != [self.resource]:
                await JSONResponse({'error': 'invalid_target'}, 400, headers=NO_CACHE)(scope, receive, send)
                return

        first = True

        async def replay():
            nonlocal first
            if first:
                first = False
                return {'type': 'http.request', 'body': bytes(body), 'more_body': False}
            return await receive()

        await self.app(scope, replay, send)
