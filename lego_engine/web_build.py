"""Portal pages and JSON calls for manual building; portal rules still apply."""
from html import escape
import json
from pathlib import Path

from anyio import to_thread
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response

from . import manual_build
from .preview import PreviewUnavailable
from .web_page import HEADERS, page
from .web_session import SESSION_COOKIE

PART_PAGE = 24
SCRIPTS = Path(__file__).parent / 'static'
# The modules builder.js imports; nothing else under that folder is served.
MODULES = frozenset(path.name for path in (SCRIPTS / 'builder').glob('*.js'))


class ManualBuilder:
    def __init__(self, portal):
        self.portal = portal
        self.engine = portal.engine

    @staticmethod
    def error(error):
        text = str(error)
        status = (404 if 'Unknown model' in text else
                  409 if 'Stale revision' in text or 'Unknown placement' in text else 400)
        return JSONResponse({'error': text}, status, headers=HEADERS)

    async def respond(self, request, work):
        """Run owner-bound engine work for a signed-in user."""
        identity = await self.portal.identity(request)
        if identity is None:
            return JSONResponse({'error': 'Authentication required'}, 401, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            result = await to_thread.run_sync(work, model_id, identity[0])
        except PreviewUnavailable as error:
            return JSONResponse({'error': str(error)}, 422, headers=HEADERS)
        except ValueError as error:
            return self.error(error)
        if isinstance(result, bytes):
            return Response(result, media_type='application/octet-stream', headers=HEADERS)
        return JSONResponse(result, headers=HEADERS)

    async def builder(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            model = await to_thread.run_sync(lambda: self.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        colours = await to_thread.run_sync(manual_build.colours, self.engine)
        options = ''.join(f'<option value="{c["code"]}"{" selected" if c["code"] == 4 else ""} '
                          f'data-hex="{escape(c["hex"])}">{escape(c["name"])} ({c["code"]})</option>'
                          for c in colours)
        base = '/models/' + escape(model_id, quote=True)
        def keys(*rows):
            # Small buttons on top of the view; the label is what a screen reader says.
            return ''.join(
                f'<button type="button" data-action="{action}" aria-label="{escape(name)}" '
                f'title="{escape(name)} ({escape(key)})" disabled>{label}</button>'
                for action, label, name, key in rows)
        turns = keys(('rotateleft', '⟲', 'Vrid vänster', 'Skift+R'), ('rotateright', '⟳', 'Vrid höger', 'R'),
                     ('tipup', '⤴', 'Tippa upp', 'T'), ('tipdown', '⤵', 'Tippa ner', 'Skift+T'))
        moves = keys(('away', '↑', 'Bort', 'Uppil'), ('left', '←', 'Vänster', 'Vänsterpil'),
                     ('right', '→', 'Höger', 'Högerpil'), ('near', '↓', 'Närmare', 'Nedpil'),
                     ('up', 'Upp', 'Upp', 'Page Up'), ('down', 'Ner', 'Ner', 'Page Down'))
        views = ''.join(
            f'<button type="button" data-view="{view}" title="{key}">{label}</button>'
            for view, label, key in (('front', 'Framifrån', 1), ('back', 'Bakifrån', 2), ('left', 'Från vänster', 3),
                                     ('right', 'Från höger', 4), ('top', 'Uppifrån', 5),
                                     ('bottom', 'Underifrån', 6)))
        whole = ''.join(
            f'<button type="button" data-action="{action}" disabled>{label}</button>'
            for action, label in (('worldleft', '⟲ Vänster'), ('worldright', '⟳ Höger'),
                                  ('worldup', '⤴ Tippa upp'), ('worlddown', '⤵ Tippa ner')))
        overlay = (
            f'<div id="move-bar"><div class="pad turn">{turns}</div><div class="pad move">{moves}</div></div>'
            '<div class="pad top">'
            '<button type="button" data-action="pick" aria-pressed="false" title="I">Pipett</button>'
            '<button type="button" data-action="undo" aria-label="Ångra senaste" title="Ångra senaste (Ctrl+Z)" '
            'disabled>↶</button>'
            '<details class="menu help"><summary aria-label="Hjälp" title="Hjälp">?</summary>'
            '<p>Klicka på en monterad del för att ändra den. Välj en del i listan för att bygga: klicka sedan på den del du vill bygga på. '
            'Förslaget, och det du ändrar på en del, sparas med Montera eller när du går vidare. '
            'Står still gör att en del aldrig flyttas av en led. Skjut anger att den markerade delen glider, '
            'och flyttar den sedan med det som sitter på den; länkar och stötdämpare följer med när ramen står still. '
            'Placera löst lägger en ny del där du klickar, utan att den sitter fast; flytta den sedan en halv stud '
            'eller en plate i taget. '
            'En markerad stötdämpare trycks ihop och fälls ut, och en universalknut vinklas, med knapparna under vyn. '
            'Rikta mot vinklar en universalknut mot den del du klickar på och föreslår en axel som når. '
            'Dra förslaget eller den markerade delen för att flytta den. Dra annars för att vrida vyn, '
            'skift-dra för att flytta vyn och scrolla för att zooma. '
            'På pekskärm vrider ett finger vyn och två fingrar zoomar. Endast placeringar som motorn '
            'har verifierat mekaniskt kan monteras.</p></details></div>'
            '<div class="pad tools">'
            '<button type="button" data-action="seed" hidden>Montera första delen</button>'
            '<button type="button" data-action="place" title="Enter" disabled>✓ Montera</button>'
            '<button type="button" data-action="cancel" title="Esc" disabled>✕ Avbryt</button></div>'
            '<div class="pad view"><details class="menu" id="view-menu"><summary title="Byt vy">Vy ▾</summary>'
            f'<div class="choices">{views}<button type="button" data-action="reset" title="Home">Återställ vy</button>'
            f'<p class="choices-title">Vrid hela modellen</p>{whole}</div></details></div>'
            '<div class="pad joint" id="joint-bar" hidden>'
            '<button type="button" data-action="turnback" title=",">↺ −22,5°</button>'
            '<button type="button" data-action="turnforward" title=".">↻ +22,5°</button>'
            '<label for="joint-axis">Kula vrids runt</label><select id="joint-axis">'
            '<option value="y">Y</option><option value="x">X</option><option value="z">Z</option></select></div>'
            '<div class="pad joint" id="bend-bar" hidden><span id="bend-now"></span>'
            '<button type="button" data-action="bendxdown">Led 1 −</button>'
            '<button type="button" data-action="bendxup">Led 1 +</button>'
            '<button type="button" data-action="bendydown">Led 2 −</button>'
            '<button type="button" data-action="bendyup">Led 2 +</button>'
            '<button type="button" data-action="bendzero">Rakt</button></div>'
            '<div class="pad joint" id="slide-bar" hidden>'
            '<label for="slide-axis">Glider</label><select id="slide-axis">'
            '<option value="side">i sidled</option><option value="up">i höjdled</option>'
            '<option value="depth">i djupled</option></select>'
            '<label>Slag i studs − <input id="slide-back" type="number" min="0" max="50" step="0.25" value="1"></label>'
            '<label>+ <input id="slide-forward" type="number" min="0" max="50" step="0.25" value="1"></label>'
            '<button type="button" data-action="slidesave">Spara</button>'
            '<button type="button" data-action="slideback" title="," disabled>− Skjut</button>'
            '<button type="button" data-action="slideforward" title="." disabled>Skjut +</button>'
            '<button type="button" data-action="slideremove" disabled>Ta bort glidning</button></div>')
        csrf = self.portal.csrf(request.cookies[SESSION_COOKIE])
        title = 'Ändra: ' + self.portal.title(model)
        content = (
            f'<div class="bench-title"><a href="{base}">← Modellen</a><h1>{escape(title)}</h1></div>'
            f'<div id="builder" data-base="{base}/build" data-csrf="{csrf}">'
            '<section class="panel viewer" aria-label="Byggvy">'
            '<p id="build-status" role="status">Laddar…</p>'
            '<div class="stage"><canvas id="build-canvas" tabindex="0" aria-label="3D-vy för manuell byggning"></canvas>'
            f'{overlay}'
            '<p class="busy-note working" aria-hidden="true"><span class="spinner"></span>Arbetar…</p></div>'
            '<div class="viewer-bar"><div class="viewer-controls">'
            '<p id="edited" hidden><canvas></canvas><span></span></p>'
            '<p id="drive-note" hidden></p>'
            '<select id="piece-colour" aria-label="Delens färg" title="Delens färg" disabled></select>'
            '<button type="button" data-action="drive" aria-pressed="false" title="Visa allt som vrids tillsammans med delen" hidden>Visa drivkedja</button>'
            '<button type="button" data-action="joint" aria-pressed="false" title="L" disabled>Vrid led</button>'
            '<button type="button" data-action="loose" aria-pressed="false" title="Lägg delen var du vill, utan att den sitter fast" hidden>Placera löst</button>'
            '<button type="button" data-action="fixed" aria-pressed="false" title="Delen rör sig aldrig när leder vrids eller skjuts" disabled>Står still</button>'
            '<button type="button" data-action="slide" aria-pressed="false" title="G" disabled>Skjut</button>'
            '<button type="button" data-action="push" hidden>Tryck ihop</button>'
            '<button type="button" data-action="extend" hidden>Fäll ut</button>'
            '<button type="button" data-action="bend" aria-pressed="false" hidden>Vinkla</button>'
            '<button type="button" data-action="aim" aria-pressed="false" title="Vinkla knuten mot en annan knut eller ett hål" hidden>Rikta mot…</button>'
            '<button type="button" data-action="axle" hidden>Sätt dit axel</button>'
            '<button type="button" data-action="remove" title="Delete" disabled>Ta bort</button>'
            '<label id="alone"><input type="checkbox"> Flytta bara den här delen</label></div></div></section>'
            '<section class="panel" id="part-panel">'
            '<button type="button" id="part-fold" aria-expanded="true">Delar ▾</button>'
            '<div class="actions search"><input id="part-query" type="text" maxlength="80" aria-label="Del" '
            'placeholder="Sök delnummer eller namn"><button type="button" id="part-search">Sök</button></div>'
            '<div class="actions">'
            '<select id="part-category" aria-label="Kategori"><option value="">Alla kategorier</option></select>'
            f'<select id="colour" aria-label="Färg">{options}</select>'
            '<label id="only-remaining" hidden><input type="checkbox" checked> Bara delar kvar</label></div>'
            '<p id="part-busy" class="busy-note" role="status" hidden><span class="spinner"></span>Söker delar…</p>'
            '<div id="part-list"></div>'
            '<p><button type="button" id="part-more" hidden>Visa fler</button></p></section>'
            '<noscript><p>Aktivera JavaScript för att bygga manuellt.</p></noscript></div>'
            '<script src="/static/builder.js" type="module"></script>')
        title = 'Ändra: ' + self.portal.title(model)
        response = page(title, content, self.portal.account(request, identity[1]), viewer=True, workbench=True)
        return response

    async def script(self, request: Request):
        name = request.path_params.get('module')
        path = SCRIPTS / 'builder.js' if name is None else SCRIPTS / 'builder' / name
        if name is not None and name not in MODULES:
            return PlainTextResponse('Not found', status_code=404, headers=HEADERS)
        return Response(path.read_bytes(), media_type='application/javascript', headers=HEADERS)

    async def state(self, request: Request):
        return await self.respond(request, lambda model_id, owner:
                                  manual_build.state(self.engine, model_id, owner=owner))

    async def parts(self, request: Request):
        query = request.query_params.get('q', '')[:80]
        category = request.query_params.get('category', '')[:80]
        remaining = request.query_params.get('remaining') == '1'
        offset = request.query_params.get('offset', '0')

        def work(model_id, owner):
            # One row more than a page tells whether there is a next page.
            rows = self.engine.list_parts(model_id, query, category or None, limit=PART_PAGE + 1,
                                          offset=self.number(offset), simple_first=True,
                                          minimum_quantity=1 if remaining else None, owner=owner)
            return {'more': len(rows) > PART_PAGE, 'parts': [
                {key: row[key] for key in ('part_id', 'description', 'color', 'quantity_remaining') if key in row}
                for row in rows[:PART_PAGE]]}
        return await self.respond(request, work)

    async def categories(self, request: Request):
        return await self.respond(request, lambda model_id, owner:
                                  manual_build.categories(self.engine, model_id, owner=owner))

    async def part_colours(self, request: Request):
        part = request.query_params.get('part', '')[:80]
        return await self.respond(request, lambda model_id, owner:
                                  manual_build.part_colours(self.engine, model_id, part, owner=owner))

    async def joints(self, request: Request):
        piece = request.query_params.get('piece', '')[:64]
        return await self.respond(request, lambda model_id, owner:
                                  manual_build.joint_partners(self.engine, model_id, piece, owner=owner))

    async def drive(self, request: Request):
        piece = request.query_params.get('piece', '')[:64]
        return await self.respond(request, lambda model_id, owner:
                                  manual_build.drive(self.engine, model_id, piece, owner=owner))

    async def geometry(self, request: Request):
        part_id = request.query_params.get('part', '')
        color = request.query_params.get('color', '')

        def work(model_id, owner):
            if not 1 <= len(part_id) <= 80:
                raise ValueError('Unknown or unsupported catalog part')
            return manual_build.geometry(self.engine, model_id, part_id, self.number(color), owner=owner)
        return await self.respond(request, work)

    @staticmethod
    def number(value):
        if not value.isascii() or not value.isdecimal() or len(value) > 10:
            raise ValueError('Invalid number')
        return int(value)

    async def change(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return JSONResponse({'error': 'Authentication required'}, 401, headers=HEADERS)
        # A test drive sends every part that stands still, and where each body stands to carry on.
        limit = 262144 if request.path_params['operation'] == 'motion' else 16384
        form = await self.portal.read_form(request, max_bytes=limit)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        action = request.path_params['operation']

        def field(name):
            values = form.get(name, [])
            if len(values) != 1:
                raise ValueError(f'Provide {name}')
            return values[0]

        def dragged():  # The rotation of a dragged part; absent for other searches.
            return [float(v) for v in field('rotation').split(',')] if 'rotation' in form else None

        def work(model_id, owner):
            revision = self.portal.revision(field('revision'))
            if action == 'search':
                return manual_build.placements(
                    self.engine, model_id, revision, field('part'), self.number(field('color')),
                    [float(field(axis)) for axis in 'xyz'], rotation=dragged(), owner=owner)
            if action == 'move-search':
                return manual_build.move_placements(self.engine, model_id, revision, field('piece'),
                    [float(field(axis)) for axis in 'xyz'], alone=field('alone') == '1',
                    rotation=dragged(), owner=owner)
            if action == 'add':
                result = self.engine.add_part(model_id, revision, field('placement'), owner=owner)
            elif action == 'seed':
                result = manual_build.seed(self.engine, model_id, revision, field('part'),
                                           self.number(field('color')), owner=owner)
            elif action == 'turn':
                result = manual_build.turn(self.engine, model_id, revision, field('moving'), field('on'),
                                           float(field('degrees')), field('axis'), owner=owner)
            elif action == 'loose':
                dry_run = form.get('dry_run') == ['1']
                result = manual_build.place_loose(
                    self.engine, model_id, revision, field('part'), self.number(field('color')),
                    [float(v) for v in field('position').split(',')],
                    [float(v) for v in field('rotation').split(',')], dry_run=dry_run, owner=owner)
                if dry_run:
                    return {'revision': revision}
            elif action == 'bend':
                result = manual_build.bend(self.engine, model_id, revision, field('piece'),
                                           [float(field('x')), float(field('y'))], owner=owner)
            elif action == 'aim':
                return manual_build.aim(self.engine, model_id, revision, field('piece'),
                                        field('target'), owner=owner)
            elif action == 'motion':
                resume = json.loads(field('resume')) if 'resume' in form else None
                if resume is not None and not (isinstance(resume, dict) and isinstance(resume.get('bodies'), dict)
                                               and isinstance(resume.get('value'), (int, float))):
                    raise ValueError('Invalid movement state')
                line = [float(v) for v in field('line').split(',')] if 'line' in form else None
                if line is not None and len(line) != 6:
                    raise ValueError('Invalid axis')
                return manual_build.sweep(
                    self.engine, model_id, revision, field('piece'), line=line, along='slide' in form,
                    fixed=[key for key in field('fixed').split(',') if key], resume=resume,
                    backward=resume is not None and field('direction') == 'backward', owner=owner)
            elif action == 'fixed':
                result = manual_build.declare(self.engine, model_id, revision, field('piece'),
                                              fixed=field('on') == '1', owner=owner)
            elif action == 'slider':
                slider = None
                if 'axis' in form:
                    slider = {'axis_ldraw': [float(v) for v in field('axis').split(',')],
                              'min_ldu': float(field('min')), 'max_ldu': float(field('max'))}
                result = manual_build.declare(self.engine, model_id, revision, field('piece'),
                                              slider=slider, owner=owner)
            elif action == 'slide':
                result = manual_build.slide(self.engine, model_id, revision, field('piece'),
                                            float(field('amount')), owner=owner)
            elif action == 'turn-model':
                return manual_build.turn_model(self.engine, model_id, revision,
                    [float(v) for v in field('rotation').split(',')], owner=owner)
            elif action == 'move':
                result = manual_build.move(self.engine, model_id, revision, field('piece'),
                    [float(v) for v in field('position').split(',')],
                    [float(v) for v in field('rotation').split(',')],
                    alone=field('alone') == '1', dry_run=form.get('dry_run') == ['1'], owner=owner)
            elif action == 'remove':
                result = manual_build.remove(self.engine, model_id, revision, field('piece'), owner=owner)
            elif action == 'colour':
                result = manual_build.recolour(self.engine, model_id, revision, field('piece'),
                                               self.number(field('color')), owner=owner)
            elif action == 'undo':
                result = self.engine.undo(model_id, revision, owner=owner)
            else:
                raise ValueError('Unknown build operation')
            return {'revision': result['revision']}
        return await self.respond(request, work)
