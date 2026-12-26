"""Portal pages for coverage analysis and the Rebrickable catalog it uses."""
import json
from anyio import to_thread
from html import escape
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from .coverage_portal import MAX_FORM_BYTES, STATUS_LABELS, csv_export, filter_parts, parse_job
from .coverage_support import SUPPORT_FILTERS
from .coverage_views import form as coverage_form, render_result, status_page
from .part_preview import catalog_comparison
from .preview import PreviewUnavailable
from .rebrickable_catalog import CatalogError, snapshot_metadata
from .web_page import HEADERS, page
from .web_session import SESSION_COOKIE


class CoveragePages:
    """Which sets the inventory covers, and the downloaded catalog that answers it."""

    def __init__(self, portal):
        self.portal = portal

    async def catalog(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        state = self.portal.catalog_refresh.status()
        try:
            metadata = await to_thread.run_sync(snapshot_metadata, self.portal.catalog_refresh.database)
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
        csrf = self.portal.csrf(request.cookies[SESSION_COOKIE])
        content = (f'<section class="panel">{description}'
                   f'<form class="actions" method="post" action="/catalog/refresh">'
                   f'<input type="hidden" name="csrf" value="{csrf}">'
                   f'<button type="submit" name="action" value="download"{disabled}>Uppdatera katalog</button>'
                   f'<button type="submit" class="secondary" name="action" value="cached"{cached_disabled}>Importera om sparade CSV-filer</button>'
                   '<a class="button secondary" href="/catalog">Ladda om status</a></form></section>')
        return page('Rebrickable-katalog', content, self.portal.account(request, identity[1]))

    async def refresh_catalog(self, request: Request):
        if await self.portal.identity(request) is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.portal.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        action = form.get('action', ['download'])
        if action == ['cached']:
            self.portal.catalog_refresh.start(cached_only=True)
        elif action == ['download']:
            self.portal.catalog_refresh.start()
        else:
            return PlainTextResponse('Invalid action', 400, headers=HEADERS)
        return RedirectResponse('/catalog', status_code=303, headers=HEADERS)

    async def coverage(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        content = coverage_form(self.portal.csrf(request.cookies[SESSION_COOKIE]), self.portal.coverage_jobs.latest(identity[0]))
        return page('Täckningsanalys', content, self.portal.account(request, identity[1]))

    async def start_coverage(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.portal.read_form(request, max_bytes=MAX_FORM_BYTES)
        if form is None:
            return page('Analysen kunde inte startas',
                        '<p>Formuläret kunde inte verifieras. Ladda om analyssidan och försök igen. '
                        'Logga in på nytt om problemet kvarstår.</p><p><a href="/coverage">Tillbaka till analysen</a></p>',
                        self.portal.account(request, identity[1]), status=403)
        try:
            spec = parse_job(form)
        except ValueError as error:
            return page('Ogiltig analys', f'<p>{escape(str(error))}</p><p><a href="/coverage">Tillbaka</a></p>',
                        self.portal.account(request, identity[1]), status=400)
        key = self.portal.coverage_jobs.start(identity[0], spec)
        if key is None:
            return page('Analys upptagen', '<p>En analys körs redan. Försök igen senare.</p>'
                        '<p><a href="/coverage">Tillbaka</a></p>', self.portal.account(request, identity[1]), status=409)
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
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        key = request.path_params['job_id']
        job = self.portal.coverage_jobs.get(identity[0], key)
        if job is None:
            return page('Analys saknas', '<p>Rapporten finns inte eller har löpt ut.</p><a href="/coverage">Ny analys</a>',
                        self.portal.account(request, identity[1]), status=404)
        if job.state != 'complete':
            content = status_page(job, key)
        else:
            try:
                status, category, number, support = self.coverage_filters(request)
            except ValueError:
                return PlainTextResponse('Invalid filters', 400, headers=HEADERS)
            content = await to_thread.run_sync(lambda: render_result(json.loads(job.report), key, status, category, number, support))
        return page('Täckningsanalys', content, self.portal.account(request, identity[1]))

    async def coverage_export(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        job = self.portal.coverage_jobs.get(identity[0], request.path_params['job_id'])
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
                with self.portal.thumbnails.lock:
                    rows, image = catalog_comparison(self.portal.engine, [{'ldraw_id': part_id}], view='isometric')
                return image if rows[0]['preview_available'] else None
            try:
                image = await to_thread.run_sync(render_part)
            except (PreviewUnavailable, ValueError):
                image = None
            if image is None:
                return page('Förhandsvisning saknas', '<p>Ingen lokal LDraw-bild tillgänglig för delen.</p>'
                            f'<a href="/coverage/{escape(request.path_params["job_id"])}">Tillbaka</a>',
                            self.portal.account(request, identity[1]), status=404)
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
