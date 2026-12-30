"""The portal page that test drives a model: its movements, without changing it.

The page reads the parts and their geometry through the builder's read routes
and asks the builder's ``motion`` operation how they move.
"""
from html import escape
from pathlib import Path

from anyio import to_thread
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .web_page import HEADERS, page
from .web_session import SESSION_COOKIE

SCRIPT = Path(__file__).parent / 'static' / 'testdrive.js'


class TestDrive:
    def __init__(self, portal):
        self.portal = portal
        self.engine = portal.engine

    async def drive(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            model = await to_thread.run_sync(lambda: self.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        base = '/models/' + escape(model_id, quote=True)
        csrf = self.portal.csrf(request.cookies[SESSION_COOKIE])
        content = (
            f'<p><a href="{base}">← Modellen</a></p>'
            '<p>Se hur delarna rör sig. Ingenting i modellen ändras eller sparas.</p>'
            f'<section class="panel viewer" id="test-drive" data-base="{base}/build" data-csrf="{csrf}">'
            '<div class="stage"><canvas id="drive-canvas" tabindex="0" aria-label="3D-modell att testköra"></canvas>'
            '<svg id="drive-axes" aria-hidden="true"></svg>'
            '<p class="busy-note working" role="status"><span class="spinner" aria-hidden="true"></span>'
            '<span id="drive-working"></span></p></div>'
            '<div class="viewer-bar"><p id="drive-status" role="status">Laddar…</p>'
            '<div class="viewer-controls">'
            '<button type="button" id="drive-fixed" aria-pressed="false">Välj vad som står still</button>'
            '<button type="button" id="drive-reset">Återställ vy</button></div></div>'
            '<div class="viewer-bar" id="drive-run" hidden>'
            '<input type="range" id="drive-slider" min="0" max="0" value="0" aria-label="Rörelse">'
            '<div class="viewer-controls" id="drive-turn" hidden>'
            '<button type="button" id="drive-back">⟲ Bakåt</button>'
            '<button type="button" id="drive-play" aria-pressed="false">Spela</button>'
            '<button type="button" id="drive-forward">⟳ Framåt</button></div>'
            '<output id="drive-value" for="drive-slider"></output></div>'
            '<noscript><p>Aktivera JavaScript för att testköra.</p></noscript></section>'
            '<script src="/static/testdrive.js" type="module"></script>')
        title = 'Testkör: ' + self.portal.title(model)
        return page(title, content, self.portal.account(request, identity[1]), viewer=True)

    async def script(self, request: Request):
        return Response(SCRIPT.read_bytes(), media_type='application/javascript', headers=HEADERS)
