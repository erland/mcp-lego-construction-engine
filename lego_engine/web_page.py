"""The frame every portal page is rendered in, and its response headers."""
from html import escape
from pathlib import Path
from starlette.responses import HTMLResponse
from .auth import NO_CACHE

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
CSS = '\n' + (Path(__file__).parent / 'static' / 'portal.css').read_text()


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
    headers = VIEWER_HEADERS if viewer or lots or forms else THUMBNAIL_HEADERS if thumbnails else HEADERS
    if "script-src" not in headers['Content-Security-Policy']:  # Every page has the busy overlay.
        headers = {**headers, 'Content-Security-Policy': headers['Content-Security-Policy'] + "; script-src 'self'"}
    return HTMLResponse(
        '<!doctype html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)} – LEGO Construction Engine</title><style>{CSS}</style></head>'
        + ('<body class="workbench">' if workbench else '<body>') +
        '<header><a class="brand" href="/">LEGO Construction Engine</a>'
        # A workbench fills the screen and places its own heading.
        f'{menu(title) if account else ""}{account}</header><main>' + ('' if workbench else f'<h1>{escape(title)}</h1>') + f'{content}</main>'
        '<div id="page-busy" class="page-busy" role="status" hidden><div><span class="spinner" aria-hidden="true"></span>'
        'Laddar…<button type="button" class="secondary">Dölj</button></div></div>'
        '<script src="/static/busy.js" defer></script>'
        + ('<script src="/static/viewer.js" defer></script>' if viewer else '')
        + ('<script src="/static/inventory.js" defer></script>' if lots else '')
        + ('<script src="/static/forms.js" defer></script>' if forms else '') + '</body></html>',
        status_code=status,
        headers=headers)
