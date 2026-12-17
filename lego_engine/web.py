"""Private, read-only model portal sharing the MCP identity and model store."""
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from secrets import compare_digest, token_urlsafe
from time import time
from urllib.parse import parse_qs, urlencode

import httpx
import jwt
from anyio import to_thread
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from .auth import CALLBACK, GOOGLE_AUTHORIZE, LOGIN_SECONDS, NO_CACHE, SESSION_SECONDS
from .oauth_store import token_hash

SESSION_COOKIE = '__Host-lego-web'
LOGIN_COOKIE = '__Secure-lego-web-login'
STATE_PREFIX = 'web-'
PAGE_SIZE = 32
HEADERS = {
    **NO_CACHE,
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff',
}
CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f3ef;color:#202b35;font:16px/1.5 system-ui,sans-serif}
header{background:#152c3a;color:white;padding:16px max(20px,calc((100vw - 1060px)/2));display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{font-weight:750;letter-spacing:-.02em;color:white;text-decoration:none}
.account{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:.88rem;overflow-wrap:anywhere}
main{max-width:1060px;margin:0 auto;padding:32px 20px 56px}
h1{font-size:clamp(1.6rem,4vw,2.25rem);line-height:1.15;letter-spacing:-.035em;margin:0 0 20px}
a{color:#185b77}a:focus-visible,button:focus-visible{outline:3px solid #eaaa39;outline-offset:3px}
button,.button{font:inherit;border:0;border-radius:8px;padding:10px 16px;cursor:pointer;background:#235c72;color:#fff;text-decoration:none;display:inline-block;font-weight:650}
header button{background:#fff;color:#152c3a;padding:6px 12px;font-size:.9rem}
.login,.empty{background:#fff;border:1px solid #dcded9;border-radius:12px;padding:28px;max-width:520px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:16px}
.card{background:#fff;border:1px solid #dcded9;border-radius:12px;padding:20px;min-width:0}
.card h2{font-size:1.07rem;margin:0 0 8px}code{font-size:.77rem;overflow-wrap:anywhere;color:#546475}
dl{margin:18px 0 0;display:grid;grid-template-columns:1fr 1fr;gap:12px}
dt{font-size:.84rem;color:#546475}dd{margin:0;font-size:1.35rem;font-weight:700}
nav{display:flex;align-items:center;gap:20px;margin-top:24px}
@media(max-width:480px){main{padding-top:24px}.account{width:100%;justify-content:space-between}}
"""


def page(title, content, account='', status=200):
    return HTMLResponse(
        '<!doctype html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)} – LEGO Construction Engine</title><style>{CSS}</style></head>'
        '<body><header><a class="brand" href="/">LEGO Construction Engine</a>'
        f'{account}</header><main><h1>{escape(title)}</h1>{content}</main></body></html>',
        status_code=status, headers=HEADERS)


@dataclass(frozen=True)
class WebLogin:
    nonce: str
    verifier: str
    cookie_hash: str
    expires_at: float


class WebSessions:
    """Hash-only, origin-bound browser sessions, durable when PG is configured."""
    def __init__(self, database, origin):
        self.database = database
        self.origin = origin
        self.local = {}

    def create(self, hashed, subject, email):
        now = int(time())
        if self.database is None:
            self.local = {key: row for key, row in self.local.items() if row[2] > now}
            if len(self.local) >= 1024:
                return False
            self.local[hashed] = (subject, email, now + SESSION_SECONDS)
            return True
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533004)")
            db.execute("DELETE FROM lego_web_sessions WHERE expires_at <= %s", (now,))
            result = db.execute("""
                INSERT INTO lego_web_sessions (token_hash, subject, email, origin, expires_at)
                SELECT %s, %s, %s, %s, %s WHERE (SELECT COUNT(*) FROM lego_web_sessions) < 1024
            """, (hashed, subject, email, self.origin, now + SESSION_SECONDS))
            return result.rowcount == 1

    def load(self, hashed):
        now = int(time())
        if self.database is None:
            row = self.local.get(hashed)
            return row[:2] if row and row[2] > now else None
        with self.database.connect() as db:
            return db.execute("""
                SELECT subject, email FROM lego_web_sessions
                WHERE token_hash = %s AND origin = %s AND expires_at > %s
            """, (hashed, self.origin, now)).fetchone()

    def delete(self, hashed):
        if self.database is None:
            self.local.pop(hashed, None)
        else:
            with self.database.connect() as db:
                db.execute("DELETE FROM lego_web_sessions WHERE token_hash = %s AND origin = %s",
                           (hashed, self.origin))


class Portal:
    def __init__(self, engine, oauth):
        self.engine = engine
        self.oauth = oauth
        self.config = oauth.config
        self.sessions = WebSessions(engine.storage, self.config.origin)
        self.logins = {}

    async def login(self, request: Request):
        now = time()
        self.logins = {key: login for key, login in self.logins.items() if login.expires_at > now}
        if len(self.logins) >= 256:
            return page('Inloggning', '<p>För många pågående inloggningar. Försök igen senare.</p>', status=503)
        state, cookie = STATE_PREFIX + token_urlsafe(32), token_urlsafe(32)
        login = WebLogin(token_urlsafe(32), token_urlsafe(32), token_hash(cookie), now + LOGIN_SECONDS)
        self.logins[state] = login
        destination = GOOGLE_AUTHORIZE + '?' + urlencode({
            'client_id': self.config.google_id, 'redirect_uri': self.config.callback,
            'response_type': 'code', 'scope': 'openid email', 'state': state,
            'nonce': login.nonce, 'prompt': 'select_account', 'code_challenge_method': 'S256',
            'code_challenge': urlsafe_b64encode(sha256(login.verifier.encode()).digest()).decode().rstrip('='),
        })
        response = RedirectResponse(destination, status_code=303, headers=HEADERS)
        response.set_cookie(LOGIN_COOKIE, cookie, max_age=LOGIN_SECONDS,
                            path=CALLBACK, secure=True, httponly=True, samesite='lax')
        return response

    async def callback(self, request: Request):
        state = request.query_params.get('state', '')
        if not state.startswith(STATE_PREFIX):
            return await self.oauth.callback(request)
        login = self.logins.get(state)
        cookie = request.cookies.get(LOGIN_COOKIE, '')
        if (login is None or login.expires_at <= time() or
                not compare_digest(login.cookie_hash, token_hash(cookie))):
            return page('Inloggning', '<p>Inloggningen har upphört. <a href="/">Försök igen</a>.</p>', status=400)
        del self.logins[state]
        try:
            code = request.query_params.get('code')
            if not code or 'error' in request.query_params:
                raise ValueError('Sign-in denied')
            subject, email = await self.oauth.identity.exchange(code, login.nonce, login.verifier)
            if email not in self.config.emails:
                raise ValueError('Sign-in denied')
        except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError):
            response = page('Åtkomst nekad', '<p>Kontot har inte tillgång till tjänsten. <a href="/">Försök igen</a>.</p>', status=403)
        else:
            old_token = request.cookies.get(SESSION_COOKIE)
            if old_token:
                await to_thread.run_sync(self.sessions.delete, token_hash(old_token))
            token = token_urlsafe(32)
            if not await to_thread.run_sync(self.sessions.create, token_hash(token), subject, email):
                response = page('Inloggning', '<p>För många sessioner. Försök igen senare.</p>', status=503)
            else:
                response = RedirectResponse('/', status_code=303, headers=HEADERS)
                response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, path='/',
                                    secure=True, httponly=True, samesite='lax')
        response.delete_cookie(LOGIN_COOKIE, path=CALLBACK, secure=True, httponly=True, samesite='lax')
        return response

    async def identity(self, request):
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return None
        row = await to_thread.run_sync(self.sessions.load, token_hash(token))
        return row if row and row[1] in self.config.emails else None

    @staticmethod
    def csrf(token):
        return token_hash('web-csrf:' + token)

    async def home(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return page('Logga in', '<section class="login"><p>Logga in med ditt Google-konto för att se dina LEGO-modeller.</p>'
                        '<a class="button" href="/login">Logga in med Google</a></section>')
        subject, email = identity
        raw = request.query_params.get('page', '1')
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 6 or int(raw) < 1:
            return page('Ogiltig sida', '<p><a href="/">Till modellöversikten</a></p>', status=400)
        number = int(raw)
        rows = await to_thread.run_sync(lambda: self.engine.list_models(PAGE_SIZE + 1, (number - 1) * PAGE_SIZE,
                                                                        owner=subject))
        cards = []
        for row in rows[:PAGE_SIZE]:
            model_id = escape(row['model_id'])
            cards.append(f'<article class="card"><h2>Modell {model_id[:8]}</h2><code>{model_id}</code>'
                         f'<dl><div><dt>Delar</dt><dd>{row["piece_count"]}</dd></div>'
                         f'<div><dt>Revision</dt><dd>{row["revision"]}</dd></div></dl></article>')
        content = '<section class="grid">' + ''.join(cards) + '</section>' if cards else (
            '<div class="empty">Inga modeller på den här sidan.</div>' if number > 1
            else '<div class="empty">Du har inga modeller ännu. Skapa en modell via MCP så visas den här.</div>')
        links = []
        if number > 1:
            links.append(f'<a href="/?page={number - 1}">Föregående</a>')
        if len(rows) > PAGE_SIZE:
            links.append(f'<a href="/?page={number + 1}">Nästa</a>')
        if links:
            content += '<nav aria-label="Modellsidor">' + ''.join(links) + '</nav>'
        account = (f'<div class="account"><span>{escape(email)}</span><form method="post" action="/logout">'
                   f'<input type="hidden" name="csrf" value="{self.csrf(request.cookies[SESSION_COOKIE])}">'
                   '<button type="submit">Logga ut</button></form></div>')
        return page('Mina modeller', content, account)

    async def logout(self, request: Request):
        token = request.cookies.get(SESSION_COOKIE)
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > 4096:
                return PlainTextResponse('Invalid request', 413, headers=HEADERS)
        try:
            csrf = parse_qs(data.decode('utf-8')).get('csrf', [])
        except ValueError:
            csrf = []
        if not token or csrf != [self.csrf(token)] or request.headers.get('origin') not in (None, self.config.origin):
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        await to_thread.run_sync(self.sessions.delete, token_hash(token))
        response = RedirectResponse('/', status_code=303, headers=HEADERS)
        response.delete_cookie(SESSION_COOKIE, path='/', secure=True, httponly=True, samesite='lax')
        return response
