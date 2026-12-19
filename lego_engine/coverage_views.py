"""Escaped HTML views over an immutable Coverage report."""
from html import escape
import json
from urllib.parse import urlencode

from .coverage_portal import STATUS_LABELS, PAGE_SIZE, category_keys, filter_parts


def h(value):
    return escape(str(value))


def form(csrf, latest):
    previous = ''.join(f'<li><a href="/coverage/{h(key)}">{h(label)}</a> – '
                       f'{h({"running":"Pågår","complete":"Klar","failed":"Misslyckad"}.get(state,state))}</li>'
                       for key, label, state in latest)
    return (
        '<section class="panel"><form method="post" action="/coverage">'
        f'<input type="hidden" name="csrf" value="{h(csrf)}">'
        '<label for="scope">Analysomfattning</label><select id="scope" name="scope">'
        '<option value="set">LEGO-set (Rebrickable)</option><option value="inventory">Eget inventarium</option>'
        '<option value="catalog">Hela LDraw-katalogen</option></select>'
        '<p><label for="set_number">Setnummer (för LEGO-set)</label>'
        '<input type="text" id="set_number" name="set_number" placeholder="60383" maxlength="14"></p>'
        '<p><label><input type="checkbox" name="include_spares" value="1"> Inkludera reservdelar</label></p>'
        '<p><label for="inventory">Eget inventarium (JSON, max 256 rader)</label>'
        '<textarea id="inventory" name="inventory" rows="4" placeholder="'
        + h('[{"source":"ldraw","id":"3023","quantity":4}]') + '"></textarea></p>'
        '<details><summary>Oberoende förväntningar på kopplingsfamiljer (valfritt)</summary>'
        '<label for="expectations">Källbelagd JSON</label><textarea id="expectations" name="expectations" rows="4" placeholder="'
        + h('{"3004":{"connections":["top_stud"],"source":"oberoende facit"}}') + '"></textarea></details>'
        '<p>En analys åt gången. Hela katalogen kan ta lång tid; den körs i bakgrunden.</p>'
        '<button type="submit">Starta analys</button></form></section>'
        + ('<section class="panel"><h2>Senaste analyser</h2><ul>' + previous + '</ul></section>' if previous else '')
        + '<p><a href="/catalog">Rebrickable-katalogens status</a> · <a href="/">Mina modeller</a></p>')


def status_page(job, key):
    if job.state == 'running':
        return (f'<section class="panel"><p role="status">Analyserar {h(job.label)}…</p>'
                f'<a class="button" href="/coverage/{h(key)}">Ladda om status</a></section>'
                '<p>Analysen fortsätter även om du lämnar sidan.</p>')
    return f'<section class="panel"><p role="alert">{h(job.error)}</p><a href="/coverage">Starta ny analys</a></section>'


def category_table(categories, prefix, key, *, physical_label):
    if not categories:
        return ''
    rows = []
    for category, data in categories.items():
        qty = data['quantity']
        by_status = data['quantity_by_status']
        detected = by_status.get('connections_detected', 0)
        partial = by_status.get('partial', 0)
        other = qty - detected - partial
        url = f'/coverage/{key}?' + urlencode({'category': prefix + category}) + '#coverage-details'
        rows.append(f'<tr><td><a href="{h(url)}">{h(category)}</a></td><td>{data["unique_parts"]}</td>'
                    f'<td>{qty}</td><td>{detected}</td><td>{partial}</td><td>{other}</td></tr>')
    return ('<div class="table-wrap"><table><thead><tr><th>Kategori</th><th>Deltyper</th>'
            f'<th>{h(physical_label)}</th><th>Detekterade</th><th>Delvis</th><th>Övriga statusar</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def render_result(report, key, status='', category='', number=1):
    summary = report['summary']
    scope = report['scope']
    inv = report.get('set_inventory')
    physical_label = 'Antal delar' if scope != 'canonical_ldraw_parts' else 'Katalogposter'
    title = f'{inv["set_number"]} – {inv["set_name"]}' if inv else (
        'Hela LDraw-katalogen' if scope == 'canonical_ldraw_parts' else 'Eget inventarium')
    qty = summary['quantity']
    by = summary['quantity_by_status']
    unique = summary['unique_parts']
    detected = by.get('connections_detected', 0)
    partial = by.get('partial', 0)
    status_rows = ''.join(f'<tr><td>{h(STATUS_LABELS.get(s,s))}</td>'
                          f'<td>{summary["unique_by_status"][s]}</td><td>{n}</td></tr>'
                          for s, n in by.items())
    counts = (
        f'<section class="grid"><article class="card"><h2>{h(physical_label)}</h2><p class="metric">{qty}</p></article>'
        f'<article class="card"><h2>Deltyper</h2><p class="metric">{unique}</p></article>'
        f'<article class="card"><h2>Kopplingar detekterade</h2><p class="metric">{detected}/{qty}</p></article>'
        f'<article class="card"><h2>Övriga statusar</h2><p class="metric">{qty-detected}</p><p>Varav delvis: {partial}</p></article></section>'
        '<p>Detekterade kopplingsfamiljer är inte bevis för fullständigt mekaniskt stöd. '
        'Delvis stöd kräver oberoende källbelagda förväntningar.</p>')
    metadata = (f'<p><strong>LDraw:</strong> {h(report["ldraw_latest_part_update"])} · '
                f'<strong>FormBlocks:</strong> {h(report["formblocks_commit"])} · '
                f'<strong>Elementmappning:</strong> {h(report["element_mapping_version"])}</p>')
    if inv:
        metadata += (f'<p>Rebrickable-import: {h(inv["catalog_imported_at"])} · '
                     f'Angivet katalogantal: {inv["catalog_num_parts"]} · '
                     f'Exkluderade reservdelar: {inv["excluded_spare_quantity"]}</p>')
        if inv.get('catalog_skipped_rows'):
            metadata += f'<p>Katalogimporten hoppade över {int(inv["catalog_skipped_rows"])} rader globalt.</p>'
    source_categories = report.get('rebrickable_categories', {})
    grouping = ('<section class="panel"><h2>Statusöversikt</h2><div class="table-wrap">'
                '<table><thead><tr><th>Status</th><th>Deltyper</th><th>Antal</th></tr></thead>'
                '<tbody>' + status_rows + '</tbody></table></div></section>')
    if source_categories:
        grouping += ('<section class="panel"><h2>Rebrickable-kategorier</h2>'
                     + category_table(source_categories, 'Rebrickable: ', key, physical_label=physical_label)
                     + '</section>')
    grouping += ('<section class="panel"><h2>LDraw-kategorier</h2>'
                 + category_table(report['categories'], 'LDraw: ', key, physical_label=physical_label)
                 + '</section>')
    def options(values, selected):
        return '<option value="">Alla</option>' + ''.join(
            f'<option value="{h(value)}"{" selected" if value == selected else ""}>{h(label)}</option>'
            for value, label in values)
    categories = sorted({c for p in report['parts'] for c in category_keys(p)})
    selected = filter_parts(report, status, category)
    pages = max(1, (len(selected)+PAGE_SIZE-1)//PAGE_SIZE)
    number = min(number, pages)
    url = f'/coverage/{key}'
    parameters = {'status': status, 'category': category}
    detail_rows = []
    for part in selected[(number-1)*PAGE_SIZE:number*PAGE_SIZE]:
        ids = ', '.join(f'{r["source"]}:{r["id"]} × {r["quantity"]}' for r in part['inputs'])
        evidence = json.dumps(part['inputs'], ensure_ascii=False, indent=2)
        description = part.get('description') or next((r.get('rebrickable_metadata', {}).get('name')
                                                       for r in part['inputs'] if r.get('rebrickable_metadata')), '')
        detail_rows.append(
            f'<tr><td>{h(part["part_id"] or "—")}<details><summary>{h(ids[:200])}</summary>'
            f'<pre>{h(evidence)}</pre></details></td><td>{h(description)}</td><td>{h(part["category"])}</td>'
            f'<td>{part["quantity"]}</td><td>{h(STATUS_LABELS.get(part["status"],part["status"]))}</td>'
            f'<td>{h(", ".join(part["connections"]) or "—")}'
            + (f'<p>Saknas: {h(", ".join(part["missing_expected_connections"]))}</p>' if part['missing_expected_connections'] else '')
            + '</td></tr>')
    filters = (f'<form class="actions" method="get" action="{h(url)}#coverage-details">'
               '<label>Status <select name="status">' + options(STATUS_LABELS.items(), status) + '</select></label>'
               '<label>Kategori <select name="category">' + options([(c,c) for c in categories], category) + '</select></label>'
               '<button type="submit">Filtrera</button></form>')
    links = ''.join(f'<a href="{h(url+"?"+urlencode({**parameters,"page":n})+"#coverage-details")}">{label}</a>'
                    for n,label in ((number-1,'Föregående'),(number+1,'Nästa')) if 1 <= n <= pages)
    exports = (f'<p><a href="{h(url+"/csv?"+urlencode(parameters))}">Exportera filtrerade rader (CSV)</a> · '
               f'<a href="{h(url+"/json")}">Exportera hela rapporten (JSON)</a></p>')
    details = ('<section class="panel" id="coverage-details"><h2>Deldetaljer</h2>' + filters + exports
               + f'<p>{len(selected)} deltyper · Sida {number} av {pages}</p>'
               + '<div class="table-wrap"><table class="coverage-details"><thead><tr><th>LDraw-ID / käll-ID</th>'
               '<th>Beskrivning</th><th>Kategori</th><th>Antal</th><th>Status</th><th>Kopplingsfamiljer</th>'
               '</tr></thead><tbody>' + ''.join(detail_rows) + '</tbody></table></div>'
               + ('<p>Inga delar matchar filtret.</p>' if not selected else '')
               + f'<nav>{links}</nav></section>')
    return f'<h2>{h(title)}</h2>{metadata}{counts}{grouping}{details}<p><a href="/coverage">Ny analys</a></p>'
