"""Private model and catalog portal sharing the MCP identity and model store."""
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
import json
from html import escape
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from time import time
from urllib.parse import parse_qs, quote, urlencode

import httpx
import jwt
from anyio import to_thread
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from .auth import CALLBACK, GOOGLE_AUTHORIZE, LOGIN_SECONDS, NO_CACHE, SESSION_SECONDS
from .oauth_store import token_hash
from .preview import PreviewUnavailable, preview, preview_snapshot
from .thumbnail import ThumbnailCache
from .rebrickable_catalog import CatalogError, CatalogRefresh, snapshot_metadata
from .coverage_portal import CoverageJobs, MAX_FORM_BYTES, parse_job, filter_parts, csv_export, STATUS_LABELS
from .coverage_views import form as coverage_form, render_result, status_page
from .coverage_support import SUPPORT_FILTERS
from .part_preview import catalog_comparison
from . import web_inventory

SESSION_COOKIE = '__Host-lego-web'
LOGIN_COOKIE = '__Secure-lego-web-login'
STATE_PREFIX = 'web-'
PAGE_SIZE = 32
HEADERS = {
    **NO_CACHE,
    # A navigation POST with no-referrer can carry Origin: null, which the
    # CSRF origin check correctly rejects. Same-origin keeps cross-site
    # referrers private while preserving the origin of native portal forms.
    'Referrer-Policy': 'same-origin',
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff',
}
THUMBNAIL_HEADERS = {**HEADERS, 'Content-Security-Policy': HEADERS['Content-Security-Policy'] + "; img-src 'self'"}
VIEWER_HEADERS = {**HEADERS, 'Content-Security-Policy': HEADERS['Content-Security-Policy'] +
                  "; script-src 'self'; connect-src 'self'; img-src 'self'"}
# A catalog part's picture holds nothing private and does not change while the library is installed.
IMAGE_HEADERS = {**HEADERS, 'Cache-Control': 'private, max-age=86400'}
CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f3ef;color:#202b35;font:16px/1.5 system-ui,sans-serif}
header{background:#152c3a;color:white;padding:16px max(20px,calc((100vw - 1060px)/2));display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{font-weight:750;letter-spacing:-.02em;color:white;text-decoration:none}
.account{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:.88rem;overflow-wrap:anywhere}
main{max-width:1060px;margin:0 auto;padding:32px 20px 56px}
h1{font-size:clamp(1.6rem,4vw,2.25rem);line-height:1.15;letter-spacing:-.035em;margin:0 0 20px}
a{color:#185b77}a:focus-visible,button:focus-visible{outline:3px solid #eaaa39;outline-offset:3px}
button,.button{font:inherit;border:0;border-radius:8px;padding:10px 16px;cursor:pointer;background:#235c72;color:#fff;text-decoration:none;display:inline-block;font-weight:650}
button:disabled{opacity:.55;cursor:not-allowed}
button.secondary,.button.secondary,.button.danger-link{background:#fff;color:#235c72;box-shadow:inset 0 0 0 1px #aeb8bf}
.button.danger-link{color:#a22d36;box-shadow:inset 0 0 0 1px #a22d36}
.menubar{display:flex;align-items:center;gap:4px;margin:0 auto 0 8px;font-weight:650}
.menubar a,.menubar summary{display:flex;align-items:center;min-height:36px;padding:0 10px;border-radius:8px;color:#fff;text-decoration:none;cursor:pointer;white-space:nowrap;font-size:.95rem}
.menubar summary{list-style:none}.menubar summary::-webkit-details-marker{display:none}
.menubar a[aria-current]{background:rgba(255,255,255,.18)}
.menubar .tools{position:relative;font-size:1rem;color:inherit}
.menubar .tools div{position:absolute;right:0;top:40px;z-index:5;padding:6px;border-radius:8px;background:#152c3a;box-shadow:0 6px 18px rgba(0,0,0,.3)}
@media(max-width:640px){.menubar{order:3;width:100%;margin:0}.account span{display:none}.workbench .menubar{display:none}}
/* A finger needs more room than a pointer. */
@media(pointer:coarse){button,.button,select,input[type=text],summary,.menubar a,.menubar summary{min-height:44px}
.button{display:inline-flex;align-items:center}details:not(.menu):not(.tools)>summary{padding:10px 0}
.brand,.bench-title a{padding:10px 0}.bench-title a{margin:-10px 0}
label:has(input[type=radio]),label:has(input[type=checkbox]){display:flex;align-items:center;gap:8px;min-height:44px}
input[type=radio],input[type=checkbox]{width:22px;height:22px;flex:none}
/* The build page has no height to spare. */
.workbench header button,#part-fold{min-height:36px}}
header button{background:#fff;color:#152c3a;padding:6px 12px;font-size:.9rem}
.login,.empty{background:#fff;border:1px solid #dcded9;border-radius:12px;padding:28px;max-width:520px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:16px}
.card{background:#fff;border:1px solid #dcded9;border-radius:12px;padding:20px;min-width:0}
.thumbnail{display:block;width:100%;aspect-ratio:8/5;object-fit:contain;background:#e8f0f3;border-radius:8px;margin-bottom:12px;color:#51616d;font-size:.88rem;text-align:center}
.thumbnail-empty{display:grid;place-items:center}
.model-role{font-size:.85rem;color:#51616d;margin:0 0 8px}
.card-link{display:block;color:inherit;text-decoration:none}.card-link:hover h2{text-decoration:underline}
.panel{background:#fff;border:1px solid #dcded9;border-radius:12px;padding:20px;margin:16px 0}
.actions{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:14px 0}
select,textarea{font:inherit;max-width:100%;padding:8px;border:1px solid #aeb8bf;border-radius:8px}textarea{width:100%}
.support-bar{display:flex;height:12px;border-radius:6px;overflow:hidden;margin:16px 0;background:#e1e4e6}.support-likely_supported{background:#21834c}.support-approximate{background:#4684ba}.support-partial{background:#d79b25}.support-unsupported{background:#bd3434}.support-unknown{background:#9299a3}
.metric{font-size:1.75rem;font-weight:700;margin:0}.coverage-details td{white-space:normal;vertical-align:top;min-width:100px}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:400px}
input[type=text]{font:inherit;padding:9px 10px;border:1px solid #aeb8bf;border-radius:8px;max-width:100%;width:320px}
label{display:block;font-weight:650;margin-bottom:6px}.danger{background:#a22d36;color:#fff}
[hidden]{display:none!important}.viewer{padding:0;overflow:hidden}.viewer-controls{flex-wrap:wrap}.viewer-controls button:disabled{opacity:.45}.busy-note{display:flex;align-items:center;gap:8px;font-weight:600}.busy-note[hidden]{display:none}.spinner{width:18px;height:18px;flex:none;border:3px solid #c5d5db;border-top-color:#235c72;border-radius:50%;animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.stage{position:relative}.stage .working{display:none;position:absolute;top:10px;left:10px;margin:0;padding:8px 12px;border-radius:8px;background:#fffffff0;pointer-events:none}.is-working .stage .working{display:flex}.is-working #build-canvas{cursor:progress}#builder [hidden]{display:none!important}.modes button[aria-pressed="true"]{background:#235c72;color:#fff}.viewer #edited canvas{width:48px;height:48px;flex:none}#edited{display:flex;align-items:center;gap:8px;width:100%;margin:0;font-weight:600}#part-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr));gap:8px;max-height:340px;overflow:auto;margin:12px 0}#part-list button{display:flex;align-items:center;gap:8px;text-align:left;min-width:0;overflow-wrap:anywhere}.part-picture{width:48px;height:48px;flex:none;border-radius:6px;background:#e8eff2}#chosen{display:flex;align-items:center;gap:10px}#chosen[hidden]{display:none}.viewer-controls button[aria-pressed="true"]{background:#235c72;color:#fff}.viewer canvas.picking{cursor:crosshair}#part-list button{background:#fff;color:#235c72;border:1px solid #c9d1d6;font-size:.88rem;font-weight:400;padding:6px 10px}#part-list button[aria-pressed="true"]{background:#235c72;color:#fff}#alone,#only-remaining{font-weight:400;margin:0}
.viewer canvas{display:block;width:100%;height:clamp(280px,52vw,520px);touch-action:none;cursor:grab;background:#e8eff2}
.pad{position:absolute;display:flex;gap:4px;pointer-events:none}
.pad button,.menu summary{pointer-events:auto;min-width:44px;height:44px;padding:0 10px;border:1px solid #c9d1d6;border-radius:8px;background:rgba(255,255,255,.9);color:#235c72;font-weight:600}
.pad button:disabled{display:none}.pad.top button:disabled{display:inline-block}.pad button[aria-pressed=true]{background:#235c72;color:#fff}
.pad.modes{left:8px;top:8px}.pad.top{right:8px;top:8px}.pad.tools{right:8px;top:60px}
.menu{pointer-events:auto}.menu summary{display:flex;align-items:center;justify-content:center;list-style:none;cursor:pointer;white-space:nowrap}.menu summary::-webkit-details-marker{display:none}
.pad.view{left:8px;top:60px}.pad.view,.pad.top{z-index:3}
.choices{position:absolute;left:0;top:48px;display:grid;grid-template-columns:repeat(2,max-content);gap:4px;padding:8px;border:1px solid #c9d1d6;border-radius:8px;background:#fff;white-space:nowrap}
.help p{position:absolute;right:0;top:48px;width:min(280px,80vw);margin:0;padding:12px;border:1px solid #c9d1d6;border-radius:8px;background:#fff;z-index:2}
#build-status{position:absolute;left:76px;top:60px;max-width:calc(100% - 84px);margin:0;padding:4px 8px;border-radius:8px;background:rgba(255,255,255,.85);color:#51616d;font-size:.82rem;pointer-events:none;z-index:1}
.pad.turn{left:8px;bottom:8px;display:grid;grid-template-columns:repeat(2,44px);font-size:1.15rem}
.pad.move{right:8px;bottom:8px;display:grid;grid-template-columns:repeat(4,44px)}
.pad.turn button,.pad.move button{padding:0}
.pad.move [data-action=away]{grid-area:1/2}.pad.move [data-action=left]{grid-area:2/1}.pad.move [data-action=right]{grid-area:2/3}
.pad.move [data-action=near]{grid-area:3/2}.pad.move [data-action=up]{grid-area:1/4}.pad.move [data-action=down]{grid-area:3/4}
.pad.joint{right:8px;bottom:8px;left:8px;justify-content:flex-end;align-items:center}
.pad.joint label{display:inline;margin:0;font-size:.85rem}.pad.joint select{width:auto;pointer-events:auto}
/* The build page fills the screen: the view, with the parts beside or below it. */
body.workbench{display:flex;flex-direction:column;height:100vh;height:100dvh;margin:0;overflow:hidden}
.workbench header{padding:6px 12px;flex-wrap:nowrap}.workbench header button{padding:4px 10px}
.workbench .account{width:auto;flex-wrap:nowrap;min-width:0;white-space:nowrap}
.workbench main{flex:1;min-height:0;display:flex;flex-direction:column;width:100%;max-width:none;margin:0;padding:6px 8px 8px;box-sizing:border-box}
.bench-title{display:flex;align-items:baseline;gap:12px;margin-bottom:6px;white-space:nowrap}
.bench-title h1{font-size:1rem;margin:0;letter-spacing:0;overflow:hidden;text-overflow:ellipsis}
#builder{flex:1;min-height:0;display:grid;gap:8px;grid-template-columns:minmax(0,1fr) minmax(240px,340px);grid-template-rows:minmax(0,1fr)}
#builder .panel{margin:0;min-height:0}
#builder .viewer{display:flex;flex-direction:column;overflow:visible;position:relative}
#builder:has(#part-panel[hidden]) .viewer{grid-column:1/-1}
#builder .stage{flex:1;min-height:150px}
#builder .stage .working{top:45%;left:50%;transform:translateX(-50%);white-space:nowrap}
#edited{width:auto}#builder #piece-colour{width:auto;max-width:180px;padding:6px}
#builder [data-action=joint]:disabled{display:none}#alone{font-size:.88rem}
#build-canvas{position:absolute;inset:0;height:100%!important}
#builder .viewer-bar{padding:6px 8px}
#edited{display:flex;align-items:center;gap:8px}
#part-panel{overflow-y:auto;padding:10px}
#part-panel .actions{margin:0 0 8px;gap:8px}#part-panel .search{flex-wrap:nowrap}#part-panel #part-query{flex:1;min-width:0;width:auto}
#part-panel select{flex:1;min-width:0;padding:6px}#part-panel #chosen{margin:0 0 6px}#part-panel #part-list{margin:6px 0}
#part-panel #part-list{max-height:none;overflow:visible}
#part-fold{display:none}
@media(orientation:portrait) and (max-width:899px){
#builder{grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr) auto}
#part-panel{max-height:42vh;max-height:42dvh}
#part-fold{display:block;width:100%;margin-bottom:8px;padding:3px}
#part-panel.folded>:not(#part-fold){display:none!important}}
/* A narrow screen: the status gets a line above the view instead of covering the
   model, and the parts stand three abreast. */
@media(orientation:portrait) and (max-width:560px){
#part-panel #part-list{grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
#part-panel #part-list button{flex-direction:column;justify-content:flex-start;gap:2px;padding:4px;text-align:center;font-size:.74rem;line-height:1.25}
#part-list .part-name{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
#part-list .part-meta{display:block}#part-list .part-meta>i{display:none}
#part-panel select{min-width:120px}}
/* A very short screen keeps the status on the view: it has no line to spare. */
@media(orientation:portrait) and (max-width:560px) and (min-height:640px){
#builder #build-status{position:static;max-width:100%;min-height:2.9em;margin:0;padding:2px 8px;line-height:1.35;background:none}}
@media(max-width:560px){.workbench .account span,.workbench .account>:not(form):not(button){display:none}#edited span{display:none}}
/* A proposal brings the mount buttons to that row, so the status moves below. */
#builder:has([data-action=place]:not(:disabled),[data-action=seed]:not([hidden])) #build-status{left:8px;top:112px;max-width:calc(100% - 16px)}
@media(max-width:360px){.pad.modes button,.pad.top button,.pad.top summary{min-width:36px;padding:0 6px}}
/* A phone on its side: every line of height counts. */
@media(max-height:500px){#builder:has([data-action=place]:not(:disabled),[data-action=seed]:not([hidden])) #build-status{top:96px}.workbench header{display:none}.pad button,.menu summary{min-width:38px;height:38px}
.pad.tools,.pad.view{top:52px}#build-status{top:52px}.choices{top:42px}.pad.turn{grid-template-columns:repeat(2,38px)}.pad.move{grid-template-columns:repeat(4,38px)}
#builder .viewer-bar{padding:4px 8px}}
.viewer canvas:active{cursor:grabbing}.viewer canvas.dragging{cursor:move}.viewer canvas:focus-visible{outline:3px solid #eaaa39;outline-offset:-3px}
.viewer-bar{padding:12px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.viewer-bar p{margin:0;color:#51616d;font-size:.88rem}.viewer-controls{display:flex;gap:8px;align-items:center}
.viewer-controls button{padding:6px 12px;border:1px solid #c9d1d6;background:#fff;color:#235c72}
.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.94rem}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #e1e4e6;white-space:nowrap}th{background:#f4f3ef}
.card h2{font-size:1.07rem;margin:0 0 8px}code{font-size:.77rem;overflow-wrap:anywhere;color:#546475}
dl{margin:18px 0 0;display:grid;grid-template-columns:1fr 1fr;gap:12px}
dt{font-size:.84rem;color:#546475}dd{margin:0;font-size:1.35rem;font-weight:700}
nav{display:flex;align-items:center;gap:20px;margin-top:24px}
table.lots td{vertical-align:middle;white-space:normal}.lot-picture{display:block;width:64px;height:48px;border-radius:6px;background:#e8f0f3}
.lot-filter{position:sticky;top:0;z-index:2;margin:0 0 8px;padding:8px 0;gap:4px 14px;background:#fff;border-bottom:1px solid #e1e4e6}
.lot-filter .lot-search{flex:1;min-width:180px}.summary{margin:-10px 0 0;color:#546475}
@media(max-width:480px){.lot-filter .lot-search{flex-basis:100%}}
/* A phone on its side has no height for a filter that stays. */
@media(max-height:500px){.lot-filter{position:static}}
/* Without :has the set's fields simply stay visible. */
form:has(input[value=unlimited]:checked) .set-fields{display:none}
.set-fields{margin:0 0 8px;padding-left:28px}
.model-search{flex-wrap:nowrap}.model-search input[type=text]{flex:0 1 320px;min-width:0;width:auto}.model-search a{white-space:nowrap}
.swatch{display:inline-block;width:14px;height:14px;border-radius:3px;border:1px solid #aeb8bf;margin-right:6px;vertical-align:-2px}
details{font-size:.85rem;color:#546475}summary{cursor:pointer}.lot-filter label{display:inline;font-weight:400;margin:0}
@media(max-width:480px){table.lots{font-size:.85rem}table.lots th,table.lots td{padding:8px 3px;white-space:normal}.lot-picture{width:48px;height:36px}.panel:has(table.lots){padding:12px}}
@media(max-width:480px){main{padding-top:24px}}
"""


MENU = (('/', 'Modeller', 'Mina modeller'), ('/new', 'Ny modell', 'Ny modell'))
TOOLS = (('/coverage', 'Täckningsanalys'), ('/catalog', 'Rebrickable-katalog'))


def menu(title):
    """The same way around on every page; only signed-in pages have it."""
    def link(href, label, current):
        return f'<a href="{href}"{" aria-current=\"page\"" if current else ""}>{label}</a>'
    tools = ''.join(link(href, label, title == label) for href, label in TOOLS)
    return ('<nav class="menubar" aria-label="Huvudmeny">'
            + ''.join(link(href, label, title == heading) for href, label, heading in MENU)
            + f'<details class="tools"><summary>Verktyg ▾</summary><div>{tools}</div></details></nav>')


def page(title, content, account='', status=200, *, viewer=False, thumbnails=False, lots=False, forms=False,
         workbench=False):
    return HTMLResponse(
        '<!doctype html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)} – LEGO Construction Engine</title><style>{CSS}</style></head>'
        + ('<body class="workbench">' if workbench else '<body>') +
        '<header><a class="brand" href="/">LEGO Construction Engine</a>'
        # A workbench fills the screen and places its own heading.
        f'{menu(title) if account else ""}{account}</header><main>' + ('' if workbench else f'<h1>{escape(title)}</h1>') + f'{content}</main>'
        + ('<script src="/static/viewer.js" defer></script>' if viewer else '')
        + ('<script src="/static/inventory.js" defer></script>' if lots else '')
        + ('<script src="/static/forms.js" defer></script>' if forms else '') + '</body></html>',
        status_code=status,
        headers=VIEWER_HEADERS if viewer or lots or forms else THUMBNAIL_HEADERS if thumbnails else HEADERS)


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

    async def home(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return page('Logga in', '<section class="login"><p>Logga in med ditt Google-konto för att se dina LEGO-modeller.</p>'
                        '<a class="button" href="/login">Logga in med Google</a></section>')
        subject, email = identity
        raw = request.query_params.get('page', '1')
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 6 or int(raw) < 1:
            return page('Ogiltig sida', '<p><a href="/">Till modellöversikten</a></p>',
                        self.account(request, email), status=400)
        number = int(raw)
        query = request.query_params.get('q', '').strip()[:100]
        rows = await to_thread.run_sync(lambda: self.engine.list_portal_models(
            PAGE_SIZE + 1, (number - 1) * PAGE_SIZE, owner=subject, query=query or None))
        cards = []
        for row in rows[:PAGE_SIZE]:
            model_id = escape(row['model_id'])
            name = escape(row.get("name") or f"Modell {model_id[:8]}")
            thumb = (f'<img class="thumbnail" loading="lazy" decoding="async" width="320" height="200" '
                     f'src="/models/{model_id}/thumbnail?revision={row["revision"]}" alt="Förhandsvisning av {name}">'
                     if row['piece_count'] else '<div class="thumbnail thumbnail-empty">Tom modell</div>')
            roles = []
            if row.get('draft_origin'):
                roles.append('Delmodellutkast')
            if row.get('mounted_source'):
                roles.append('Källmodell till monterad delmodell')
            role_text = f'<p class="model-role">{escape(" · ".join(roles))}</p>' if roles else ''
            changed = (f' · ändrad {row["updated_at"]:%Y-%m-%d}' if row.get('updated_at') else '')
            cards.append(f'<article class="card"><a class="card-link" href="/models/{model_id}">{thumb}<h2>{name}</h2>{role_text}'
                         f'<p class="model-role">{self.counted(row["piece_count"])}{changed}</p></a></article>')
        content = '<section class="grid">' + ''.join(cards) + '</section>' if cards else (
            '<div class="empty">Ingen modell matchar sökningen.</div>' if query and number == 1
            else '<div class="empty">Inga modeller på den här sidan.</div>' if number > 1
            else '<div class="empty">Du har inga modeller ännu. Skapa en här eller via MCP.</div>')
        found = {'q': query} if query else {}
        links = []
        if number > 1:
            links.append(f'<a href="/?{escape(urlencode({**found, "page": number - 1}))}">Föregående</a>')
        if len(rows) > PAGE_SIZE:
            links.append(f'<a href="/?{escape(urlencode({**found, "page": number + 1}))}">Nästa</a>')
        if links:
            content += '<nav aria-label="Modellsidor">' + ''.join(links) + '</nav>'
        search = ('<form class="actions model-search" method="get" action="/" role="search">'
                  f'<input type="text" name="q" maxlength="100" value="{escape(query, quote=True)}" '
                  'aria-label="Sök modell" placeholder="Sök modellnamn">'
                  '<button type="submit" class="secondary">Sök</button>'
                  + ('<a href="/">Visa alla</a>' if query else '') + '</form>') if cards or query or number > 1 else ''
        content = '<p class="actions"><a class="button" href="/new">Ny modell</a></p>' + search + content
        return page('Mina modeller', content, self.account(request, email), thumbnails=True)

    async def catalog(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        state = self.catalog_refresh.status()
        try:
            metadata = await to_thread.run_sync(snapshot_metadata, self.catalog_refresh.database)
        except CatalogError:
            metadata = None
        if metadata:
            description = f'<p>Senaste import: <time>{escape(metadata["imported_at"])}</time></p>'
            skipped = metadata.get('skipped_rows', 0)
            if skipped:
                description += f'<p role="status">Importerad med {int(skipped)} överhoppade rader.</p><ul>'
                for name, info in metadata['files'].items():
                    if info.get('skipped_rows'):
                        description += f'<li>{escape(name)}: {int(info["skipped_rows"])} överhoppade</li>'
                description += '</ul><p>Set med identifierade inventeringsfel avvisas vid analys.</p>'
        else:
            description = '<p>Ingen användbar katalog har importerats ännu.</p>'
        if state['running']:
            description += '<p role="status">Uppdatering pågår. Ladda om sidan för aktuell status.</p>'
        elif state['failed']:
            description += '<p role="status">Uppdateringen misslyckades. En tidigare katalog behålls om den finns.</p>'
        if not state['running'] and not state['can_refresh']:
            description += '<p>En ny uppdatering kan startas tidigast fem minuter efter föregående försök.</p>'
        disabled = '' if state['can_refresh'] else ' disabled'
        cached = state.get('cached_files', False)
        description += ('<p>Nedladdade CSV-filer finns sparade.</p>' if cached
                        else '<p>Ingen komplett nedladdning sparad.</p>')
        cached_disabled = '' if cached and not state['running'] else ' disabled'
        csrf = self.csrf(request.cookies[SESSION_COOKIE])
        content = (f'<section class="panel">{description}'
                   f'<form class="actions" method="post" action="/catalog/refresh">'
                   f'<input type="hidden" name="csrf" value="{csrf}">'
                   f'<button type="submit" name="action" value="download"{disabled}>Uppdatera katalog</button>'
                   f'<button type="submit" class="secondary" name="action" value="cached"{cached_disabled}>Importera om sparade CSV-filer</button>'
                   '<a class="button secondary" href="/catalog">Ladda om status</a></form></section>')
        return page('Rebrickable-katalog', content, self.account(request, identity[1]))

    async def refresh_catalog(self, request: Request):
        if await self.identity(request) is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        action = form.get('action', ['download'])
        if action == ['cached']:
            self.catalog_refresh.start(cached_only=True)
        elif action == ['download']:
            self.catalog_refresh.start()
        else:
            return PlainTextResponse('Invalid action', 400, headers=HEADERS)
        return RedirectResponse('/catalog', status_code=303, headers=HEADERS)

    async def coverage(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        content = coverage_form(self.csrf(request.cookies[SESSION_COOKIE]), self.coverage_jobs.latest(identity[0]))
        return page('Täckningsanalys', content, self.account(request, identity[1]))

    async def start_coverage(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.read_form(request, max_bytes=MAX_FORM_BYTES)
        if form is None:
            return page('Analysen kunde inte startas',
                        '<p>Formuläret kunde inte verifieras. Ladda om analyssidan och försök igen. '
                        'Logga in på nytt om problemet kvarstår.</p><p><a href="/coverage">Tillbaka till analysen</a></p>',
                        self.account(request, identity[1]), status=403)
        try:
            spec = parse_job(form)
        except ValueError as error:
            return page('Ogiltig analys', f'<p>{escape(str(error))}</p><p><a href="/coverage">Tillbaka</a></p>',
                        self.account(request, identity[1]), status=400)
        key = self.coverage_jobs.start(identity[0], spec)
        if key is None:
            return page('Analys upptagen', '<p>En analys körs redan. Försök igen senare.</p>'
                        '<p><a href="/coverage">Tillbaka</a></p>', self.account(request, identity[1]), status=409)
        return RedirectResponse('/coverage/' + key, status_code=303, headers=HEADERS)

    @staticmethod
    def coverage_filters(request):
        status, category, number = (request.query_params.get('status', ''),
                                    request.query_params.get('category', ''),
                                    request.query_params.get('page', '1'))
        support = request.query_params.get('support', 'all' if status else 'gaps')
        if (support not in SUPPORT_FILTERS or status and status not in STATUS_LABELS or len(category) > 250 or
                not number.isascii() or not number.isdecimal() or len(number) > 6 or int(number) < 1):
            raise ValueError('Invalid filters')
        return status, category, int(number), support

    async def coverage_result(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        key = request.path_params['job_id']
        job = self.coverage_jobs.get(identity[0], key)
        if job is None:
            return page('Analys saknas', '<p>Rapporten finns inte eller har löpt ut.</p><a href="/coverage">Ny analys</a>',
                        self.account(request, identity[1]), status=404)
        if job.state != 'complete':
            content = status_page(job, key)
        else:
            try:
                status, category, number, support = self.coverage_filters(request)
            except ValueError:
                return PlainTextResponse('Invalid filters', 400, headers=HEADERS)
            content = await to_thread.run_sync(lambda: render_result(json.loads(job.report), key, status, category, number, support))
        return page('Täckningsanalys', content, self.account(request, identity[1]))

    async def coverage_export(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        job = self.coverage_jobs.get(identity[0], request.path_params['job_id'])
        if job is None or job.state != 'complete':
            return PlainTextResponse('Report not available', 404, headers=HEADERS)
        format = request.path_params['format']
        if format == 'json':
            data, media_type = job.report, 'application/json'
        elif format == 'preview':
            part_id = request.query_params.get('part', '')
            if len(part_id) > 80 or not part_id:
                return PlainTextResponse('Del saknas', 404, headers=HEADERS)
            def render_part():
                report = json.loads(job.report)
                if not any(p['part_id'] == part_id for p in report['parts']):
                    return None
                with self.thumbnails.lock:
                    rows, image = catalog_comparison(self.engine, [{'ldraw_id': part_id}], view='isometric')
                return image if rows[0]['preview_available'] else None
            try:
                image = await to_thread.run_sync(render_part)
            except (PreviewUnavailable, ValueError):
                image = None
            if image is None:
                return page('Förhandsvisning saknas', '<p>Ingen lokal LDraw-bild tillgänglig för delen.</p>'
                            f'<a href="/coverage/{escape(request.path_params["job_id"])}">Tillbaka</a>',
                            self.account(request, identity[1]), status=404)
            return Response(image, media_type='image/png', headers=HEADERS)
        elif format == 'csv':
            try:
                status, category, _, support = self.coverage_filters(request)
            except ValueError:
                return PlainTextResponse('Invalid filters', 400, headers=HEADERS)
            data = await to_thread.run_sync(lambda: csv_export(filter_parts(json.loads(job.report), status, category, support)))
            media_type = 'text/csv'
        else:
            return PlainTextResponse('Not found', 404, headers=HEADERS)
        return Response(data, media_type=media_type, headers={
            **HEADERS, 'Content-Disposition': f'attachment; filename="coverage.{format}"'})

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
    def table(headers, rows, keys):
        head = ''.join(f'<th scope="col">{escape(h)}</th>' for h in headers)
        body = ''.join('<tr>' + ''.join(f'<td>{escape(str(row[key]))}</td>' for key in keys) + '</tr>' for row in rows)
        return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

    async def history(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            cursor = request.query_params.get('before')
            before = self.revision(cursor) if cursor is not None else None
            rows = await to_thread.run_sync(lambda: self.engine.list_model_revisions(
                model_id, owner=identity[0], limit=21, before_revision=before))
        except ValueError as error:
            return self.model_error(error, request, identity)
        base = '/models/' + escape(model_id, quote=True)
        items = []
        for row in rows[:20]:
            revision = row['revision']
            name = escape(row['name'] or 'Namnlös modell')
            status = ('Aktuell revision' if row['current'] else 'Tidigare revision')
            if row['backfilled']:
                status += ' · sparad vid migrering'
            items.append(f'<tr><td><a href="{base}/revisions/{revision}">Revision {revision}</a>'
                         f'<br>{name}</td><td>{escape(row["saved_at"])}</td>'
                         f'<td>{row["piece_count"]}</td><td>{status}</td></tr>')
        content = (f'<p><a href="{base}">← Aktuell modell</a></p>'
                   '<p>Tidigare revisioner är skrivskyddade. Historik från före migreringen kan saknas.</p>')
        if items:
            content += ('<div class="table-wrap"><table><thead><tr><th>Revision</th><th>Sparad tid</th>'
                        '<th>Delar</th><th>Status</th></tr></thead><tbody>'
                        + ''.join(items) + '</tbody></table></div>')
        else:
            content += '<p>Inga fler sparade revisioner.</p>'
        if before is not None:
            content += f'<p><a href="{base}/history">Senaste revisionerna</a></p>'
        if len(rows) > 20:
            content += f'<p><a href="{base}/history?before={rows[19]["revision"]}">Äldre revisioner</a></p>'
        return page('Versionshistorik', content, self.account(request, identity[1]))

    async def detail(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        subject, email = identity
        model_id = request.path_params['model_id']
        try:
            revision_arg = request.path_params.get('revision')
            historical = revision_arg is not None
            revision = self.revision(revision_arg) if historical else None
            model = await to_thread.run_sync(lambda: self.engine.model_details(
                model_id, owner=subject, historical_revision=revision))
            rows = await to_thread.run_sync(lambda: web_inventory.lots(
                self.engine, model_id, owner=subject, historical_revision=revision))
        except ValueError as error:
            return self.model_error(error, request, identity)
        base = '/models/' + escape(model_id)
        revision_base = f'{base}/revisions/{revision}' if historical else base
        query = '' if historical else f'?revision={model["revision"]}'
        history = (f'<a class="button secondary" href="{base}/history">Versionshistorik</a>'
                   if self.engine.storage is not None else '')
        if historical:
            actions = (f'<a class="button" href="{base}">Visa aktuell modell</a>' + history
                       + f'<form method="post" action="{revision_base}/copy">{self.fields(request, revision)}'
                       '<button type="submit" class="secondary">Skapa kopia från revision</button></form>'
                       f'<a class="button secondary" href="{revision_base}/restore">Återställ revision</a>')
            edit = '<p>Historisk revision – skrivskyddad.</p>'
        else:
            fields = self.fields(request, model['revision'])
            name = escape(model['name'] or '', quote=True)
            actions = (f'<a class="button" href="{base}/build">Bygg</a>'
                       f'<form method="post" action="{base}/duplicate">{fields}<button type="submit" class="secondary">Duplicera</button></form>'
                       f'<a class="button danger-link" href="{base}/delete">Radera modell</a>' + history)
            edit = (f'<section class="panel"><form method="post" action="{base}/rename">{fields}'
                    f'<label for="name">Modellnamn</label><div class="actions"><input id="name" name="name" type="text" maxlength="100" value="{name}">'
                    '<button type="submit" class="secondary">Spara namn</button></div></form></section>')
        if model['piece_count']:
            # After the main action, which comes first.
            end = actions.index('</a>') + len('</a>')
            actions = (actions[:end] + f'<a class="button secondary" href="{revision_base}/download{query}">'
                       'Ladda ned MPD</a>' + actions[end:])
        stock = model['inventory']
        if stock is not None and not stock and not rows:
            inventory = '<p>Inga delar att bygga med.</p>'
        else:
            inventory = (('<p>Obegränsat antal.</p>' if stock is None else '')
                         + web_inventory.table(rows, stock=stock is not None))
        allowed = model['allowed_parts']
        if allowed is not None:
            listed = ', '.join(escape(part) for part in allowed) or 'inga'
            inventory += f'<details><summary>Tillåtna delar ({len(allowed)})</summary><p>{listed}</p></details>'
        groups = self.mounted_groups(model.get('submodels',[]),revision_base,query)
        viewer = self.model_viewer(f'{revision_base}/preview{query}') if model['piece_count'] else ''
        draft = ''
        if model.get('draft_origin'):
            draft = ('<p><strong>Delmodellutkast.</strong> Detta är ett fristående original. '
                     'Monterade kopior visas i respektive huvudmodell och ändras oberoende av utkastet.</p>')
        count = model['piece_count']
        summary = f'<p class="summary">{self.counted(count)} i modellen</p>'
        details = (f'<details><summary>Detaljer</summary><p>Modell-ID <code>{escape(model_id)}</code><br>'
                   f'Revision {model["revision"]}</p></details>')
        # What can be done with the model comes first, what it is made of last.
        content = (f'{summary}{draft}{edit if historical else ""}<div class="actions">{actions}</div>{viewer}'
                   f'{"" if historical else edit}{groups}'
                   f'<section class="panel"><h2>Delar</h2>{inventory}</section>{details}')
        return page(self.title(model), content, self.account(request, email), viewer=bool(viewer), lots=True)

    @staticmethod
    def model_viewer(mesh_url):
        return (f'<section class="panel viewer" aria-label="3D-förhandsvisning">'
                      f'<canvas id="model-canvas" tabindex="0" aria-label="3D-modell; piltangenter roterar, plus och minus zoomar" '
                      f'data-mesh="{escape(mesh_url,quote=True)}"></canvas>'
                      '<div class="viewer-bar"><p id="viewer-status" role="status">Laddar 3D-förhandsvisning…</p>'
                      '<div id="viewer-controls" class="viewer-controls" hidden>'
                      '<button type="button" id="viewer-out" aria-label="Zooma ut">−</button>'
                      '<button type="button" id="viewer-in" aria-label="Zooma in">+</button>'
                      '<button type="button" id="viewer-reset">Återställ vy</button></div></div>'
                      '<noscript><p>Aktivera JavaScript för att se 3D-modellen.</p></noscript></section>')

    @staticmethod
    def mounted_groups(rows, base, query, enclosing=None):
        if not rows:
            return ''
        names = {row['submodel_id']:row['name'] for row in rows}
        if enclosing:
            names[enclosing['submodel_id']] = enclosing['name']
        items = []
        for row in rows:
            url = f'{base}/submodels/{escape(row["submodel_id"],quote=True)}{query}'
            parent = names.get(row.get('parent_submodel_id'),'Huvudmodell')
            items.append(f'<tr><td><a href="{url}">{escape(row["name"])}</a></td>'
                         f'<td>{escape(parent)}</td><td>{row["piece_count"]}</td>'
                         f'<td>{row["source_revision"]}</td></tr>')
        return ('<section class="panel"><h2>Monterade delmodeller</h2>'
                '<p>Öppna den monterade delmodellen för att se delarna i denna modellrevision, '
                'inte det fristående källutkastet.</p>'
                '<div class="table-wrap"><table><thead><tr><th>Namn</th><th>Ingår i</th>'
                '<th>Delar inkl. undergrupper</th><th>Källrevision vid montering</th>'
                '</tr></thead><tbody>'+''.join(items)+'</tbody></table></div></section>')

    def group_address(self, request):
        model_id = request.path_params['model_id']
        group_id = request.path_params['group_id']
        historical_arg = request.path_params.get('revision')
        historical = historical_arg is not None
        revision = self.revision(historical_arg if historical else request.query_params.get('revision',''))
        return model_id,group_id,revision,historical

    async def mounted_group(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        try:
            model_id,group_id,revision,historical = self.group_address(request)
            view = await to_thread.run_sync(lambda: self.engine.mounted_submodel_view(
                model_id,group_id,owner=identity[0],
                historical_revision=revision if historical else None,
                expected_revision=None if historical else revision))
        except ValueError as error:
            return self.model_error(error, request, identity)
        base = f'/models/{escape(model_id,quote=True)}'
        if historical:
            base += f'/revisions/{revision}'
        query = '' if historical else f'?revision={revision}'
        group = view['group']
        group_base = f'{base}/submodels/{escape(group_id,quote=True)}'
        parent = view['parent_group']
        parent_link = (f'<p><a href="{base}/submodels/{escape(parent["submodel_id"],quote=True)}{query}">'
                       f'← {escape(parent["name"])}</a></p>' if parent else '')
        source = escape(group['source_model_id'])
        description = (f'<p>Monterad delmodell i revision {revision} av huvudmodellen. '
                       'Visningen visar hur delen faktiskt sitter i modellen, inklusive senare ändringar.</p>'
                       f'<p>Källmodell vid montering: <code>{source}</code>, revision {group["source_revision"]}. '
                       'Källmodellen är ett separat original och ändras inte automatiskt.</p>')
        viewer = self.model_viewer(f'{group_base}/preview{query}') if view['pieces'] else ''
        ids = {p['instance_id'] for p in view['pieces']}
        rows = await to_thread.run_sync(lambda: web_inventory.lots(
            self.engine, model_id, owner=identity[0], instance_ids=ids,
            historical_revision=revision if historical else None))
        content = (f'<p><a href="{base}">← Huvudmodell</a></p>'
                   f'{parent_link}{description}<dl><div><dt>Delar</dt><dd>{len(view["pieces"])}</dd></div></dl>'
                   f'{viewer}{self.mounted_groups(view["submodels"],base,query,group)}'
                   '<section class="panel"><h2>Delar i delmodellen</h2>'
                   f'{web_inventory.table(rows, stock=False)}</section>')
        return page(group['name'],content,self.account(request,identity[1]),viewer=bool(viewer),lots=True)

    async def mounted_group_preview(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required',status_code=401,headers=HEADERS)
        try:
            model_id,group_id,revision,historical = self.group_address(request)
            def render():
                view = self.engine.mounted_submodel_view(model_id,group_id,owner=identity[0],
                    historical_revision=revision if historical else None,
                    expected_revision=None if historical else revision)
                return preview_snapshot(self.engine,view)
            data = await to_thread.run_sync(render)
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error),status_code=422,headers=HEADERS)
        except ValueError as error:
            return self.model_error(error, request, identity)
        return Response(data,media_type='application/octet-stream',headers=HEADERS)

    @staticmethod
    def revision(value):
        if not value.isascii() or not value.isdecimal() or len(value) > 18:
            raise ValueError('Invalid revision')
        return int(value)

    async def viewer_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'viewer.js').read_bytes(),
                        media_type='application/javascript', headers=HEADERS)

    async def thumbnail(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', status_code=401, headers=HEADERS)
        try:
            revision = self.revision(request.query_params.get('revision', ''))
            data = await to_thread.run_sync(lambda: self.thumbnails.get(
                self.engine, request.path_params['model_id'], revision, identity[0]))
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error), status_code=422, headers=HEADERS)
        except ValueError as error:
            return self.model_error(error, request, identity)
        return Response(data, media_type='image/png', headers=HEADERS)

    async def inventory_script(self, request: Request):
        return Response((Path(__file__).parent / 'static' / 'inventory.js').read_bytes(),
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

    async def preview_mesh(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', status_code=401, headers=HEADERS)
        try:
            model_id = request.path_params['model_id']
            revision_arg = request.path_params.get('revision')
            if revision_arg is not None:
                revision = self.revision(revision_arg)
                def historical_preview():
                    snapshot = self.engine.inspect_model(model_id, owner=identity[0], historical_revision=revision)
                    return preview_snapshot(self.engine, snapshot)
                data = await to_thread.run_sync(historical_preview)
            else:
                revision = self.revision(request.query_params.get('revision', ''))
                data = await to_thread.run_sync(lambda: preview(self.engine, model_id, revision, identity[0]))
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error), status_code=422, headers=HEADERS)
        except ValueError as error:
            return self.model_error(error, request, identity)
        return Response(data, media_type='application/octet-stream', headers=HEADERS)

    async def download(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            revision_arg = request.path_params.get('revision')
            historical = revision_arg is not None
            historical_revision = self.revision(revision_arg) if historical else None
            model = await to_thread.run_sync(lambda: self.engine.model_details(
                model_id, owner=identity[0], historical_revision=historical_revision))
            value = request.query_params.get('revision')
            revision = model['revision'] if historical or value is None else self.revision(value)
            result = await to_thread.run_sync(lambda: self.engine.export_model(
                model_id, revision, owner=identity[0], historical=historical))
        except ValueError as error:
            return self.model_error(error, request, identity)
        filename = self.title(model).replace('/', '_').replace(chr(92), '_') + (f'-rev-{revision}' if historical else '') + '.mpd'
        disposition = f"attachment; filename=\"{model_id}.mpd\"; filename*=UTF-8''{quote(filename, safe='')}"
        return Response(result['mpd'], media_type='application/octet-stream',
                        headers={**HEADERS, 'Content-Disposition': disposition})

    async def confirm_restore(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            revision = self.revision(request.path_params['revision'])
            source = await to_thread.run_sync(lambda: self.engine.model_details(
                model_id, owner=identity[0], historical_revision=revision))
            current = await to_thread.run_sync(lambda: self.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.model_error(error, request, identity)
        base = '/models/' + escape(model_id, quote=True)
        if revision >= current['revision']:
            return page('Revisionen är redan aktuell',
                        f'<p><a href="{base}">Till modellen</a></p>', self.account(request, identity[1]))
        content = (f'<section class="panel"><p>Återställ <strong>{escape(self.title(source))}</strong> '
                   f'från revision {revision} ({source["piece_count"]} delar)?</p>'
                   f'<p>Aktuell revision {current["revision"]} ({current["piece_count"]} delar) '
                   'ersätts av en ny revision. Alla tidigare revisioner bevaras, inklusive den nuvarande. '
                   'Modellnamn, dellista och andra sparade inställningar återställs.</p>'
                   f'<form class="actions" method="post" action="{base}/revisions/{revision}/restore">'
                   f'{self.fields(request, current["revision"])}'
                   '<button type="submit">Bekräfta återställning</button>'
                   f'<a class="button secondary" href="{base}/revisions/{revision}">Avbryt</a></form></section>')
        return page('Återställ revision', content, self.account(request, identity[1]))

    async def change_revision(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            source = self.revision(request.path_params['revision'])
            revisions = form.get('revision', [])
            if len(revisions) != 1:
                raise ValueError('Invalid revision')
            expected = self.revision(revisions[0])
            action = request.path_params['revision_action']
            if action == 'restore':
                await to_thread.run_sync(lambda: self.engine.restore_revision(
                    model_id, expected, source, owner=identity[0]))
            elif action == 'copy':
                if expected != source:
                    raise ValueError('Invalid revision')
                result = await to_thread.run_sync(lambda: self.engine.copy_revision(
                    model_id, source, owner=identity[0]))
                model_id = result['model_id']
            else:
                return PlainTextResponse('Not found', 404, headers=HEADERS)
        except ValueError as error:
            return self.model_error(error, request, identity)
        return RedirectResponse('/models/' + model_id, status_code=303, headers=HEADERS)

    async def confirm_delete(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            model = await to_thread.run_sync(lambda: self.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.model_error(error, request, identity)
        content = (f'<section class="panel"><p>Radera <strong>{escape(self.title(model))}</strong> '
                   'permanent? Det går inte att ångra.</p>'
                   f'<form class="actions" method="post" action="/models/{escape(model_id)}/delete">'
                   f'{self.fields(request, model["revision"])}'
                   f'<button type="submit" class="danger">Radera permanent</button>'
                   f'<a class="button secondary" href="/models/{escape(model_id)}">Avbryt</a></form></section>')
        return page('Radera modell', content, self.account(request, identity[1]))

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

    async def change_model(self, request: Request):
        identity = await self.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        model_id, action = request.path_params['model_id'], request.path_params['action']
        try:
            revision = self.revision(form.get('revision', [''])[0])
            if action == 'rename':
                await to_thread.run_sync(lambda: self.engine.rename_model(model_id, revision,
                                                                           form.get('name', [''])[0], owner=identity[0]))
            elif action == 'duplicate':
                result = await to_thread.run_sync(lambda: self.engine.duplicate_model(model_id, revision, owner=identity[0]))
                model_id = result['model_id']
            elif action == 'delete':
                await to_thread.run_sync(lambda: self.engine.delete_model(model_id, revision, owner=identity[0]))
                return RedirectResponse('/', status_code=303, headers=HEADERS)
            else:
                return PlainTextResponse('Not found', 404, headers=HEADERS)
        except ValueError as error:
            return self.model_error(error, request, identity)
        return RedirectResponse('/models/' + model_id, status_code=303, headers=HEADERS)

    async def logout(self, request: Request):
        token = request.cookies.get(SESSION_COOKIE)
        if await self.read_form(request) is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        await to_thread.run_sync(self.sessions.delete, token_hash(token))
        response = RedirectResponse('/', status_code=303, headers=HEADERS)
        response.delete_cookie(SESSION_COOKIE, path='/', secure=True, httponly=True, samesite='lax')
        return response
