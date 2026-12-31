"""Portal pages that list, show, restore and delete models."""
from anyio import to_thread
from html import escape
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from urllib.parse import quote, urlencode
from . import web_inventory
from .preview import PreviewUnavailable, preview, preview_snapshot
from .thumbnail import RENDERER
from .web_page import HEADERS, IMAGE_HEADERS, page

PAGE_SIZE = 32


class ModelPages:
    """A model's pages, its history, mounted submodels, pictures and file downloads."""

    def __init__(self, portal):
        self.portal = portal

    async def home(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return page('Logga in', '<section class="login"><p>Logga in med ditt Google-konto för att se dina LEGO-modeller.</p>'
                        '<a class="button" href="/login">Logga in med Google</a></section>')
        subject, email = identity
        raw = request.query_params.get('page', '1')
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 6 or int(raw) < 1:
            return page('Ogiltig sida', '<p><a href="/">Till modellöversikten</a></p>',
                        self.portal.account(request, email), status=400)
        number = int(raw)
        query = request.query_params.get('q', '').strip()[:100]
        rows = await to_thread.run_sync(lambda: self.portal.engine.list_portal_models(
            PAGE_SIZE + 1, (number - 1) * PAGE_SIZE, owner=subject, query=query or None))
        cards = []
        for row in rows[:PAGE_SIZE]:
            model_id = escape(row['model_id'])
            name = escape(row.get("name") or f"Modell {model_id[:8]}")
            thumb = (f'<img class="thumbnail" loading="lazy" decoding="async" width="320" height="200" '
                     f'src="/models/{model_id}/thumbnail?revision={row["revision"]}&amp;v={RENDERER}" alt="Förhandsvisning av {name}">'
                     if row['piece_count'] else '<div class="thumbnail thumbnail-empty">Tom modell</div>')
            roles = []
            if row.get('draft_origin'):
                roles.append('Delmodellutkast')
            if row.get('mounted_source'):
                roles.append('Källmodell till monterad delmodell')
            role_text = f'<p class="model-role">{escape(" · ".join(roles))}</p>' if roles else ''
            changed = (f' · ändrad {row["updated_at"]:%Y-%m-%d}' if row.get('updated_at') else '')
            cards.append(f'<article class="card"><a class="card-link" href="/models/{model_id}">{thumb}<h2>{name}</h2>{role_text}'
                         f'<p class="model-role">{self.portal.counted(row["piece_count"])}{changed}</p></a></article>')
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
        return page('Mina modeller', content, self.portal.account(request, email), thumbnails=True)

    async def history(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            cursor = request.query_params.get('before')
            before = self.portal.revision(cursor) if cursor is not None else None
            rows = await to_thread.run_sync(lambda: self.portal.engine.list_model_revisions(
                model_id, owner=identity[0], limit=21, before_revision=before))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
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
        return page('Versionshistorik', content, self.portal.account(request, identity[1]))

    async def detail(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        subject, email = identity
        model_id = request.path_params['model_id']
        try:
            revision_arg = request.path_params.get('revision')
            historical = revision_arg is not None
            revision = self.portal.revision(revision_arg) if historical else None
            model = await to_thread.run_sync(lambda: self.portal.engine.model_details(
                model_id, owner=subject, historical_revision=revision))
            rows = await to_thread.run_sync(lambda: web_inventory.lots(
                self.portal.engine, model_id, owner=subject, historical_revision=revision))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        base = '/models/' + escape(model_id)
        revision_base = f'{base}/revisions/{revision}' if historical else base
        query = '' if historical else f'?revision={model["revision"]}'
        history = (f'<a class="button secondary" href="{base}/history">Versionshistorik</a>'
                   if self.portal.engine.storage is not None else '')
        if historical:
            actions = (f'<a class="button" href="{base}">Visa aktuell modell</a>' + history
                       + f'<form method="post" action="{revision_base}/copy">{self.portal.fields(request, revision)}'
                       '<button type="submit" class="secondary">Skapa kopia från revision</button></form>'
                       f'<a class="button secondary" href="{revision_base}/restore">Återställ revision</a>')
            edit = '<p>Historisk revision – skrivskyddad.</p>'
        else:
            fields = self.portal.fields(request, model['revision'])
            name = escape(model['name'] or '', quote=True)
            actions = (f'<a class="button" href="{base}/build">Ändra</a>'
                       f'<form method="post" action="{base}/duplicate">{fields}<button type="submit" class="secondary">Duplicera</button></form>'
                       f'<a class="button danger-link" href="{base}/delete">Radera modell</a>' + history)
            edit = (f'<section class="panel"><form method="post" action="{base}/rename">{fields}'
                    f'<label for="name">Modellnamn</label><div class="actions"><input id="name" name="name" type="text" maxlength="100" value="{name}">'
                    '<button type="submit" class="secondary">Spara namn</button></div></form></section>')
        if model['piece_count']:
            # After the main action, which comes first.
            end = actions.index('</a>') + len('</a>')
            actions = (actions[:end] + f'<a class="button secondary" data-download href="{revision_base}/download{query}">'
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
        drive = None if historical else f'{base}/drive'
        viewer = self.model_viewer(f'{revision_base}/preview{query}', drive) if model['piece_count'] else ''
        draft = ''
        if model.get('draft_origin'):
            draft = ('<p><strong>Delmodellutkast.</strong> Detta är ett fristående original. '
                     'Monterade kopior visas i respektive huvudmodell och ändras oberoende av utkastet.</p>')
        count = model['piece_count']
        summary = f'<p class="summary">{self.portal.counted(count)} i modellen</p>'
        details = (f'<details><summary>Detaljer</summary><p>Modell-ID <code>{escape(model_id)}</code><br>'
                   f'Revision {model["revision"]}</p></details>')
        # What can be done with the model comes first, what it is made of last.
        content = (f'{summary}{draft}{edit if historical else ""}<div class="actions">{actions}</div>{viewer}'
                   f'{"" if historical else edit}{groups}'
                   f'<section class="panel"><h2>Delar</h2>{inventory}</section>{details}')
        return page(self.portal.title(model), content, self.portal.account(request, email), viewer=bool(viewer), lots=True)

    @staticmethod
    def model_viewer(mesh_url, drive_url=None):
        drive = f'<a class="button secondary" href="{drive_url}">Testkör</a>' if drive_url else ''
        return (f'<section class="panel viewer" aria-label="3D-förhandsvisning">'
                      '<div class="stage">'
                      f'<canvas id="model-canvas" tabindex="0" aria-label="3D-modell; piltangenter roterar, plus och minus zoomar" '
                      f'data-mesh="{escape(mesh_url,quote=True)}"></canvas>'
                      '<p class="busy-note working"><span class="spinner" aria-hidden="true"></span>Laddar 3D-modellen…</p></div>'
                      '<div class="viewer-bar"><p id="viewer-status" role="status">Laddar 3D-förhandsvisning…</p>'
                      '<div id="viewer-controls" class="viewer-controls" hidden>'
                      '<button type="button" id="viewer-out" aria-label="Zooma ut">−</button>'
                      '<button type="button" id="viewer-in" aria-label="Zooma in">+</button>'
                      f'<button type="button" id="viewer-reset">Återställ vy</button></div>{drive}</div>'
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
        revision = self.portal.revision(historical_arg if historical else request.query_params.get('revision',''))
        return model_id,group_id,revision,historical

    async def mounted_group(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        try:
            model_id,group_id,revision,historical = self.group_address(request)
            view = await to_thread.run_sync(lambda: self.portal.engine.mounted_submodel_view(
                model_id,group_id,owner=identity[0],
                historical_revision=revision if historical else None,
                expected_revision=None if historical else revision))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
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
            self.portal.engine, model_id, owner=identity[0], instance_ids=ids,
            historical_revision=revision if historical else None))
        content = (f'<p><a href="{base}">← Huvudmodell</a></p>'
                   f'{parent_link}{description}<dl><div><dt>Delar</dt><dd>{len(view["pieces"])}</dd></div></dl>'
                   f'{viewer}{self.mounted_groups(view["submodels"],base,query,group)}'
                   '<section class="panel"><h2>Delar i delmodellen</h2>'
                   f'{web_inventory.table(rows, stock=False)}</section>')
        return page(group['name'],content,self.portal.account(request,identity[1]),viewer=bool(viewer),lots=True)

    async def mounted_group_preview(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required',status_code=401,headers=HEADERS)
        try:
            model_id,group_id,revision,historical = self.group_address(request)
            def render():
                view = self.portal.engine.mounted_submodel_view(model_id,group_id,owner=identity[0],
                    historical_revision=revision if historical else None,
                    expected_revision=None if historical else revision)
                return preview_snapshot(self.portal.engine,view)
            data = await to_thread.run_sync(render)
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error),status_code=422,headers=HEADERS)
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        return Response(data,media_type='application/octet-stream',headers=HEADERS)

    async def thumbnail(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', status_code=401, headers=HEADERS)
        try:
            revision = self.portal.revision(request.query_params.get('revision', ''))
            data = await to_thread.run_sync(lambda: self.portal.thumbnails.card(
                self.portal.engine, request.path_params['model_id'], revision, identity[0]))
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error), status_code=422, headers=HEADERS)
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        # The address names the revision and how it was drawn: the browser may keep it.
        return Response(data, media_type='image/png', headers=IMAGE_HEADERS)

    async def preview_mesh(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', status_code=401, headers=HEADERS)
        try:
            model_id = request.path_params['model_id']
            revision_arg = request.path_params.get('revision')
            if revision_arg is not None:
                revision = self.portal.revision(revision_arg)
                def historical_preview():
                    snapshot = self.portal.engine.inspect_model(model_id, owner=identity[0], historical_revision=revision)
                    return preview_snapshot(self.portal.engine, snapshot)
                data = await to_thread.run_sync(historical_preview)
            else:
                revision = self.portal.revision(request.query_params.get('revision', ''))
                data = await to_thread.run_sync(lambda: preview(self.portal.engine, model_id, revision, identity[0]))
        except PreviewUnavailable as error:
            return PlainTextResponse(str(error), status_code=422, headers=HEADERS)
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        return Response(data, media_type='application/octet-stream', headers=HEADERS)

    async def download(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            revision_arg = request.path_params.get('revision')
            historical = revision_arg is not None
            historical_revision = self.portal.revision(revision_arg) if historical else None
            model = await to_thread.run_sync(lambda: self.portal.engine.model_details(
                model_id, owner=identity[0], historical_revision=historical_revision))
            value = request.query_params.get('revision')
            revision = model['revision'] if historical or value is None else self.portal.revision(value)
            result = await to_thread.run_sync(lambda: self.portal.engine.export_model(
                model_id, revision, owner=identity[0], historical=historical))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        filename = self.portal.title(model).replace('/', '_').replace(chr(92), '_') + (f'-rev-{revision}' if historical else '') + '.mpd'
        disposition = f"attachment; filename=\"{model_id}.mpd\"; filename*=UTF-8''{quote(filename, safe='')}"
        return Response(result['mpd'], media_type='application/octet-stream',
                        headers={**HEADERS, 'Content-Disposition': disposition})

    async def confirm_restore(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            revision = self.portal.revision(request.path_params['revision'])
            source = await to_thread.run_sync(lambda: self.portal.engine.model_details(
                model_id, owner=identity[0], historical_revision=revision))
            current = await to_thread.run_sync(lambda: self.portal.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        base = '/models/' + escape(model_id, quote=True)
        if revision >= current['revision']:
            return page('Revisionen är redan aktuell',
                        f'<p><a href="{base}">Till modellen</a></p>', self.portal.account(request, identity[1]))
        content = (f'<section class="panel"><p>Återställ <strong>{escape(self.portal.title(source))}</strong> '
                   f'från revision {revision} ({source["piece_count"]} delar)?</p>'
                   f'<p>Aktuell revision {current["revision"]} ({current["piece_count"]} delar) '
                   'ersätts av en ny revision. Alla tidigare revisioner bevaras, inklusive den nuvarande. '
                   'Modellnamn, dellista och andra sparade inställningar återställs.</p>'
                   f'<form class="actions" method="post" action="{base}/revisions/{revision}/restore">'
                   f'{self.portal.fields(request, current["revision"])}'
                   '<button type="submit">Bekräfta återställning</button>'
                   f'<a class="button secondary" href="{base}/revisions/{revision}">Avbryt</a></form></section>')
        return page('Återställ revision', content, self.portal.account(request, identity[1]))

    async def change_revision(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.portal.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            source = self.portal.revision(request.path_params['revision'])
            revisions = form.get('revision', [])
            if len(revisions) != 1:
                raise ValueError('Invalid revision')
            expected = self.portal.revision(revisions[0])
            action = request.path_params['revision_action']
            if action == 'restore':
                await to_thread.run_sync(lambda: self.portal.engine.restore_revision(
                    model_id, expected, source, owner=identity[0]))
            elif action == 'copy':
                if expected != source:
                    raise ValueError('Invalid revision')
                result = await to_thread.run_sync(lambda: self.portal.engine.copy_revision(
                    model_id, source, owner=identity[0]))
                model_id = result['model_id']
            else:
                return PlainTextResponse('Not found', 404, headers=HEADERS)
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        return RedirectResponse('/models/' + model_id, status_code=303, headers=HEADERS)

    async def confirm_delete(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        model_id = request.path_params['model_id']
        try:
            model = await to_thread.run_sync(lambda: self.portal.engine.model_details(model_id, owner=identity[0]))
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        content = (f'<section class="panel"><p>Radera <strong>{escape(self.portal.title(model))}</strong> '
                   'permanent? Det går inte att ångra.</p>'
                   f'<form class="actions" method="post" action="/models/{escape(model_id)}/delete">'
                   f'{self.portal.fields(request, model["revision"])}'
                   f'<button type="submit" class="danger">Radera permanent</button>'
                   f'<a class="button secondary" href="/models/{escape(model_id)}">Avbryt</a></form></section>')
        return page('Radera modell', content, self.portal.account(request, identity[1]))

    async def change_model(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.portal.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        model_id, action = request.path_params['model_id'], request.path_params['action']
        try:
            revision = self.portal.revision(form.get('revision', [''])[0])
            if action == 'rename':
                await to_thread.run_sync(lambda: self.portal.engine.rename_model(model_id, revision,
                                                                           form.get('name', [''])[0], owner=identity[0]))
            elif action == 'duplicate':
                result = await to_thread.run_sync(lambda: self.portal.engine.duplicate_model(model_id, revision, owner=identity[0]))
                model_id = result['model_id']
            elif action == 'delete':
                await to_thread.run_sync(lambda: self.portal.engine.delete_model(model_id, revision, owner=identity[0]))
                return RedirectResponse('/', status_code=303, headers=HEADERS)
            else:
                return PlainTextResponse('Not found', 404, headers=HEADERS)
        except ValueError as error:
            return self.portal.model_error(error, request, identity)
        return RedirectResponse('/models/' + model_id, status_code=303, headers=HEADERS)
