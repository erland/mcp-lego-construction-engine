"""Portal page that creates a model with unlimited stock or with a set's parts."""
from html import escape

from anyio import to_thread
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse

from .part_identity import resolve_inventory
from .rebrickable_catalog import CatalogError, snapshot_metadata
from .set_inventory import SetInventoryError
from .web_page import HEADERS, page
from .web_session import SESSION_COOKIE

REASONS = {
    'unknown_id': 'Delnumret finns inte',
    'unresolved_set_part': 'Ingen LDraw-del för delnumret',
    'ambiguous_id': 'Flera LDraw-delar passar',
    'unsupported_part': 'Delen går inte att montera',
    'unmapped_set_color': 'Färgen saknas i LDraw',
    'color_conflict': 'Färgen stämmer inte',
    'assembly_color_conflict': 'Färgen stämmer inte',
}


def busy_note(text):
    """Shown by forms.js while the form's request is running."""
    return f'<p class="busy-note" role="status" hidden><span class="spinner"></span>{text}</p>'


class NewModel:
    def __init__(self, portal):
        self.portal = portal
        self.engine = portal.engine

    def render(self, request, email, *, values=None, notice='', status=200):
        values = values or {}
        chosen = values.get('stock', 'set')
        csrf = self.portal.csrf(request.cookies[SESSION_COOKIE])

        def radio(value, text):
            return (f'<label><input type="radio" name="stock" value="{value}"'
                    f'{" checked" if chosen == value else ""}> {text}</label>')

        content = (
            f'{notice}<section class="panel"><form method="post" action="/new" data-busy>'
            f'<input type="hidden" name="csrf" value="{csrf}">'
            '<label for="name">Modellnamn</label>'
            f'<input id="name" name="name" type="text" maxlength="100" value="{escape(values.get("name", ""), quote=True)}">'
            f'<p>Vilka delar får du bygga med?</p>{radio("set", "Delarna i ett LEGO-set")}'
            f'<div class="set-fields">{self.catalog_note()}'
            '<label for="set_number">Setnummer</label>'
            f'<input id="set_number" name="set_number" type="text" inputmode="numeric" maxlength="14" '
            f'placeholder="t.ex. 60383" value="{escape(values.get("set_number", ""), quote=True)}">'
            '<label><input type="checkbox" name="spares" value="1"'
            f'{" checked" if values.get("spares") else ""}> Ta med reservdelar</label></div>'
            f'{radio("unlimited", "Alla delar, obegränsat antal")}'
            '<p><button type="submit">Skapa modell</button></p>'
            f'{busy_note("Arbetar… Att hämta ett sets delar kan ta en stund.")}</form></section>')
        return page('Ny modell', content, self.portal.account(request, email), status=status, forms=True)

    def catalog_note(self):
        try:
            ready = snapshot_metadata(self.portal.catalog_refresh.database) is not None
        except CatalogError:
            ready = False
        return '' if ready else ('<p role="status">Setens delar kan inte hämtas än. '
                                 '<a href="/catalog">Ladda ned Rebrickable-katalogen</a> först.</p>')

    async def form(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return RedirectResponse('/', status_code=303, headers=HEADERS)
        return self.render(request, identity[1])

    async def create(self, request: Request):
        identity = await self.portal.identity(request)
        if identity is None:
            return PlainTextResponse('Authentication required', 401, headers=HEADERS)
        form = await self.portal.read_form(request)
        if form is None:
            return PlainTextResponse('Invalid request', 403, headers=HEADERS)
        values = {key: form.get(key, [''])[0].strip()
                  for key in ('name', 'stock', 'set_number', 'spares', 'confirm')}
        owner, email = identity
        try:
            if values['stock'] == 'unlimited':
                return await self.created(owner, name=values['name'] or None)
            if values['stock'] != 'set':
                raise ValueError('Välj vilka delar du får bygga med.')
            database = self.portal.catalog_refresh.database
            found = await to_thread.run_sync(lambda: resolve_inventory(
                self.engine, set_number=values['set_number'], include_spares=bool(values['spares']),
                database=database))
            if not found['ready_to_create']:
                raise ValueError('Inga av setets delar går att använda, så ingen modell skapades.')
            approximate = sum(r['input']['quantity'] for r in found['rows']
                              if r['status'] == 'resolved_approximate')
            # Anything left out or replaced is shown before the model is made.
            if (found['omitted_rows'] or approximate) and values['confirm'] != '1':
                return self.render(request, email, values=values,
                                   notice=self.summary(request, values, found, approximate))
            return await self.created(owner, name=values['name'] or found['set_inventory']['set_name'][:100],
                                      color_inventory=found['color_inventory'],
                                      allow_mold_references=found['allow_mold_references'],
                                      catalog_database=database)
        except ValueError as error:
            notice = f'<p role="alert">{escape(str(error))}</p>'
            if isinstance(error, (CatalogError, SetInventoryError)):
                notice += '<p>Setets delar hämtas från <a href="/catalog">Rebrickable-katalogen</a>.</p>'
            return self.render(request, email, values=values, notice=notice, status=400)

    async def created(self, owner, **options):
        model = await to_thread.run_sync(lambda: self.engine.create_model(owner=owner, **options))
        return RedirectResponse(f'/models/{model["model_id"]}/build', status_code=303, headers=HEADERS)

    def summary(self, request, values, found, approximate):
        """What the set import leaves out or approximates, with a button to accept it."""
        totals = found['inventory_summary']
        text = (f'<p><strong>{escape(found["set_inventory"]["set_name"])}</strong>: '
                f'{totals["accepted_quantity"]} av {totals["requested_quantity"]} delar kan användas.</p>')
        if approximate:
            text += (f'<p>{approximate} delar visas med en liknande del (≈). '
                     'Fysisk passform är inte verifierad för dem.</p>')
        if found['omitted_rows']:
            rows = ''.join(
                f'<tr><td>{escape(r["input"]["id"])}<br><small>{escape(REASONS.get(r["status"], r["status"]))}</small></td>'
                f'<td>{escape(str(r.get("color_name", "")))}</td><td>{r["input"]["quantity"]}</td></tr>'
                for r in found['omitted_rows'])
            text += (f'<details><summary>{totals["omitted_quantity"]} delar utelämnas</summary>'
                     '<div class="table-wrap"><table class="lots"><thead><tr><th>Del</th><th>Färg</th>'
                     f'<th>Antal</th></tr></thead><tbody>{rows}</tbody></table></div></details>')
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(value, quote=True)}">'
                         for key, value in {**values, 'confirm': '1'}.items())
        return (f'<section class="panel">{text}<form method="post" action="/new" data-busy>'
                f'<input type="hidden" name="csrf" value="{self.portal.csrf(request.cookies[SESSION_COOKIE])}">'
                f'{hidden}<button type="submit">Skapa modellen med dessa delar</button>'
                f'{busy_note("Skapar modellen…")}</form></section>')
