"""Private model and catalog portal sharing the MCP identity and model store.

Portal holds what every page needs: sign-in, sessions, forms and the shared stores. The pages
themselves are in web_models, web_coverage, web_build and web_new_model."""
import httpx
import jwt
from anyio import to_thread
from base64 import urlsafe_b64encode
from hashlib import sha256
from html import escape
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from time import time
from urllib.parse import parse_qs, urlencode
from . import web_inventory
from .auth import CALLBACK, GOOGLE_AUTHORIZE, LOGIN_SECONDS, SESSION_SECONDS
from .coverage_portal import CoverageJobs
from .oauth_store import token_hash
from .preview import PreviewUnavailable
from .rebrickable_catalog import CatalogRefresh
from .thumbnail import ThumbnailCache
from .web_page import HEADERS, IMAGE_HEADERS, page
from .web_session import LOGIN_COOKIE, SESSION_COOKIE, STATE_PREFIX, WebLogin, WebSessions


class Portal:
    def __init__(self, engine, oauth, thumbnails=None, *, catalog_refresh=None, coverage_jobs=None):
        self.engine = engine
        self.oauth = oauth
        self.config = oauth.config
        self.sessions = WebSessions(engine.storage, self.config.origin)
        self.logins = {}
        self.thumbnails = thumbnails if thumbnails is not None else ThumbnailCache()
        self.part_images = web_inventory.PartImages()
        self.catalog_refresh = catalog_refresh if catalog_refresh is not None else CatalogRefresh()
        self.coverage_jobs = (coverage_jobs if coverage_jobs is not None else
                              CoverageJobs(engine.mechanics.root, self.catalog_refresh.database))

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

    def account(self, request, email):
        return (f'<div class="account"><span>{escape(email)}</span><form method="post" action="/logout">'
                f'<input type="hidden" name="csrf" value="{self.csrf(request.cookies[SESSION_COOKIE])}">'
                '<button type="submit">Logga ut</button></form></div>')

    def fields(self, request, revision):
        return (f'<input type="hidden" name="csrf" value="{self.csrf(request.cookies[SESSION_COOKIE])}">'
                f'<input type="hidden" name="revision" value="{revision}">')

    @staticmethod
    def counted(count):
        return f'{count} {"del" if count == 1 else "delar"}'

    @staticmethod
    def title(model):
        return model['name'] or f'Modell {model["model_id"][:8]}'

    def model_error(self, error, request, identity):
        text = str(error)
        back = '<p><a class="button" href="/">Till mina modeller</a></p>'
        if 'Unknown model' in text or 'Unknown mounted submodel' in text:
            title, status, message = 'Modellen finns inte', 404, 'Den kan ha raderats.'
        elif 'Stale revision' in text:
            title, status, message = 'Modellen har ändrats', 409, 'Ladda om modellen innan du försöker igen.'
        else:
            title, status, message = 'Åtgärden kunde inte genomföras', 400, escape(text)
        return page(title, f'<section class="panel"><p>{message}</p>{back}</section>',
                    self.account(request, identity[1]), status=status)

    @staticmethod
    def revision(value):
        if not value.isascii() or not value.isdecimal() or len(value) > 18:
            raise ValueError('Invalid revision')
        return int(value)

    async def viewer_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'viewer.js').read_bytes(),
                        media_type='application/javascript', headers=HEADERS)

    async def inventory_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'inventory.js').read_bytes(),
                        media_type='application/javascript', headers=HEADERS)

    async def busy_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'busy.js').read_bytes(),
                        media_type='application/javascript', headers=HEADERS)

    async def forms_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'forms.js').read_bytes(),
                        media_type='application/javascript', headers=HEADERS)

    async def part_image(self, request: Request):
        if await self.identity(request) is None:
            return PlainTextResponse('Authentication required', status_code=401, headers=HEADERS)
        part_id = request.path_params['part_id']
        color = request.query_params.get('color', '')
        try:
            if not (1 <= len(part_id) <= 80 and 1 <= len(color) <= 10 and color.isascii() and color.isdecimal()):
                raise ValueError('Unknown part or color')
            data = await to_thread.run_sync(self.part_images.get, self.engine, part_id, int(color))
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error), status_code=422, headers=HEADERS)
        except ValueError as error:
            return PlainTextResponse(str(error), status_code=404, headers=HEADERS)
        return Response(data, media_type='image/png', headers=IMAGE_HEADERS)

    async def read_form(self, request, *, max_bytes=4096):
        token = request.cookies.get(SESSION_COOKIE)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > max_bytes:
                return None
            data.extend(chunk)
        try:
            form = parse_qs(data.decode('utf-8'), keep_blank_values=True)
        except ValueError:
            return None
        csrf = form.get('csrf', [])
        if (not token or len(csrf) != 1 or not compare_digest(csrf[0].encode(), self.csrf(token).encode())
                or request.headers.get('origin') not in (None, self.config.origin)):
            return None
        return form

    async def logout(self, request: Request):
        token = request.cookies.get(SESSION_COOKIE)
        if await self.read_form(request) is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        await to_thread.run_sync(self.sessions.delete, token_hash(token))
        response = RedirectResponse('/', status_code=303, headers=HEADERS)
        response.delete_cookie(SESSION_COOKIE, path='/', secure=True, httponly=True, samesite='lax')
        return response
