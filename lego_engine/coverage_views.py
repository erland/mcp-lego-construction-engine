"""Escaped HTML views over an immutable Coverage report."""
from html import escape
import json
from urllib.parse import urlencode, quote

from .coverage_portal import STATUS_LABELS, PAGE_SIZE, category_keys, filter_parts
from .coverage_support import SUPPORT_LABELS, SUPPORT_FILTERS, support_summary, support_status, ranked_categories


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
        '<details><summary>Komplettera automatiska LDraw-förväntningar (valfritt)</summary>'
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


def pct(value):
    return '—' if value is None else f'{value:.1f} %'.replace('.', ',')


def category_table(categories, prefix, key, *, physical_label):
    if not categories:
        return ''
    rows = []
    for category, data in ranked_categories(categories):
        support = support_summary(data)
        url = f'/coverage/{key}?' + urlencode({'category': prefix + category, 'support': 'gaps'}) + '#coverage-details'
        rows.append(f'<tr><td><a href="{h(url)}">{h(category)}</a></td><td>{data["unique_parts"]}</td>'
                    f'<td>{data["quantity"]}</td><td>{pct(support["likely_supported_quantity_pct"])}</td>'
                    f'<td>{pct(support["likely_supported_unique_pct"])}</td>'
                    f'<td>{support["by_support"]["approximate"]["quantity"]}</td>'
                    f'<td>{support["gap_unique_parts"]}</td><td>{support["gap_quantity"]}</td></tr>')
    return ('<div class="table-wrap"><table><thead><tr><th>Kategori</th><th>Deltyper</th>'
            f'<th>{h(physical_label)}</th><th>Sannolikt stöd (antal)</th><th>Sannolikt stöd (deltyper)</th>'
            '<th>Approximativt antal</th><th>Deltyper att undersöka</th><th>Antal att undersöka</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def render_result(report, key, status='', category='', number=1, support=None):
    if support is None:
        support = 'all' if status else 'gaps'
    summary = report['summary']
    scope = report['scope']
    inv = report.get('set_inventory')
    physical_label = 'Antal delar' if scope != 'canonical_ldraw_parts' else 'Katalogposter'
    title = f'{inv["set_number"]} – {inv["set_name"]}' if inv else (
        'Hela LDraw-katalogen' if scope == 'canonical_ldraw_parts' else 'Eget inventarium')
    metrics = support_summary(summary)
    qty, unique = summary['quantity'], summary['unique_parts']
    by = metrics['by_support']
    url = f'/coverage/{key}'
    status_rows = ''.join(
        f'<tr><td><a href="{h(url+"?"+urlencode({"support": group})+"#coverage-details")}">{h(label)}</a></td>'
        f'<td>{by[group]["unique_parts"]}</td><td>{by[group]["quantity"]}</td></tr>'
        for group, label in SUPPORT_LABELS.items())
    # Fixed class names and integer-derived widths only; no source strings in CSS.
    segments = ''.join(f'<span class="support-{group}" style="width:{by[group]["quantity"]*100/qty:.3f}%"></span>'
                       for group in SUPPORT_LABELS if qty and by[group]['quantity'])
    counts = (
        '<section class="grid">'
        f'<article class="card"><h2>Sannolikt stöd (antal)</h2><p class="metric">{pct(metrics["likely_supported_quantity_pct"])}</p>'
        f'<p>{by["likely_supported"]["quantity"]} av {qty}</p></article>'
        f'<article class="card"><h2>Sannolikt stöd (deltyper)</h2><p class="metric">{pct(metrics["likely_supported_unique_pct"])}</p>'
        f'<p>{by["likely_supported"]["unique_parts"]} av {unique}</p></article>'
        f'<article class="card"><h2>Sannolikt eller approximativt stöd</h2><p class="metric">{pct(metrics["likely_or_approximate_quantity_pct"])}</p>'
        f'<p>{by["approximate"]["quantity"]} via relaterad gjutvariant</p></article>'
        f'<article class="card"><h2>Att undersöka</h2><p class="metric">{metrics["gap_unique_parts"]} deltyper</p>'
        f'<p>{metrics["gap_quantity"]} delar</p></article></section>'
        f'<div class="support-bar" aria-hidden="true">{segments}</div>'
        '<div class="table-wrap"><table><thead><tr><th>Stödstatus</th><th>Deltyper</th><th>Antal</th></tr></thead>'
        '<tbody>' + status_rows + '</tbody></table></div>'
        '<p>Sannolikt stöd är en preliminär uppskattning: minst en stödd kopplingsfamilj och ingen känd brist. '
        'Det är inte bevis för komplett mekaniskt stöd. Delvis stöd kräver källbelagda förväntningar. Automatiska LDraw-regler är inte uttömmande. '
        'Approximativt stöd bedömer endast en relaterad gjutvariant; passform för originaldelen är inte verifierad. '
        'Okänt stöd är inte konstaterat saknat stöd. Mekaniska referenser är inte verifierad exakt delidentitet.</p>')
    if summary.get('geometry_proxy_quantity'):
        counts += f'<p>{summary["geometry_proxy_quantity"]} bitar bedömda via mekanisk referens, utan verifierad exakt delidentitet.</p>'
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
    grouping = '<section class="panel"><h2>Kategorier – störst brister först</h2>'
    if source_categories:
        grouping += ('<h3>Rebrickable-kategorier</h3>' + category_table(source_categories, 'Rebrickable: ', key,
                     physical_label=physical_label) + '<p>Rebrickable räknar källtyper; LDraw räknar kanoniska grupper.</p>'
                     '<details><summary>LDraw-kategorier</summary>'
                     + category_table(report['categories'], 'LDraw: ', key, physical_label=physical_label) + '</details>')
    else:
        grouping += category_table(report['categories'], 'LDraw: ', key, physical_label=physical_label)
    grouping += '</section>'
    def options(values, selected):
        return ''.join(f'<option value="{h(value)}"{" selected" if value == selected else ""}>{h(label)}</option>'
                       for value, label in values)
    categories = sorted({c for p in report['parts'] for c in category_keys(p)})
    selected = filter_parts(report, status, category, support)
    pages = max(1, (len(selected)+PAGE_SIZE-1)//PAGE_SIZE)
    number = min(number, pages)
    parameters = {'support': support, 'status': status, 'category': category}
    detail_rows = []
    for part in selected[(number-1)*PAGE_SIZE:number*PAGE_SIZE]:
        ids = ', '.join(f'{r["source"]}:{r["id"]} × {r["quantity"]}' for r in part['inputs'])
        evidence = json.dumps(part['inputs'], ensure_ascii=False, indent=2)
        description = part.get('description') or next((r.get('rebrickable_metadata', {}).get('name')
                                                       for r in part['inputs'] if r.get('rebrickable_metadata')), '')
        group = support_status(part['status'])
        links = []
        if part['part_id']:
            links.append(f'<a href="{h(url+"/preview?"+urlencode({"part":part["part_id"]}))}">{"Visa mekanisk referens" if part.get("mechanical_reference") else "Visa LDraw-del"}</a>')
        for row in part['inputs'][:3]:
            if row['source'] == 'rebrickable':
                links.append(f'<a rel="noreferrer" href="https://rebrickable.com/parts/{quote(row["id"], safe="")}/">{h(row["id"])}</a>')
        source = ' · '.join(links)
        if part.get('mechanical_reference'):
            reference = part['mechanical_reference']
            if reference['method'] == 'mechanical_variant_consensus':
                source += '<p>Gemensam verifierad kopplingsprofil – ingen variant vald: ' + h(', '.join(reference['ldraw_ids'])) + '</p>'
            elif reference['method'] == 'rebrickable_mold_reference':
                source += '<p>Approximativ gjutvariant – originaldelens passform ej verifierad</p>'
            else:
                source += '<p>Mekanisk referens – exakt delidentitet ej verifierad</p>'
        cats = sorted(set(category_keys(part)))
        detail_rows.append(
            f'<tr><td><strong>{h(part["part_id"] or "—")}</strong><p>{h(ids[:200])}</p>{source}'
            f'<details><summary>Alla käll-ID:n och evidens</summary><pre>{h(evidence)}</pre></details></td>'
            f'<td>{h(description)}</td><td>{h(", ".join(cats))}</td>'
            f'<td>{part["quantity"]}</td><td><strong>{h(SUPPORT_LABELS[group])}</strong><br>{h(STATUS_LABELS.get(part["status"],part["status"]))}</td>'
            f'<td>{h(", ".join(part["connections"]) or "—")}'
            + (f'<p>Saknas: {h(", ".join(part["missing_expected_connections"]))}</p>' if part['missing_expected_connections'] else '')
            + (f'<p>Förväntningar: {h(part["expectation_source"])}</p>' if part.get('expectation_source') else '')
            + (f'<details><summary>Automatisk LDraw-evidens</summary><pre>{h(json.dumps(part["automatic_expectations"], ensure_ascii=False, indent=2))}</pre></details>' if part.get('automatic_expectations') else '')
            + ('<p>Kompletthet ej verifierad</p>' if part.get('completeness') != 'expected_families_detected'
               else '<p>Kända förväntade familjer detekterade; fysisk passning ej verifierad.</p>')
            + '</td></tr>')
    filters = (f'<form class="actions" method="get" action="{h(url)}#coverage-details">'
               '<label>Visa <select name="support">' + options(SUPPORT_FILTERS.items(), support) + '</select></label>'
               '<label>Orsak <select name="status">' + options([('', 'Alla'), *STATUS_LABELS.items()], status) + '</select></label>'
               '<label>Kategori <select name="category">' + options([('', 'Alla'), *((c,c) for c in categories)], category) + '</select></label>'
               '<button type="submit">Filtrera</button></form>')
    links = ''.join(f'<a href="{h(url+"?"+urlencode({**parameters,"page":n})+"#coverage-details")}">{label}</a>'
                    for n,label in ((number-1,'Föregående'),(number+1,'Nästa')) if 1 <= n <= pages)
    exports = (f'<p><a href="{h(url+"/csv?"+urlencode(parameters))}">Exportera filtrerade rader (CSV)</a> · '
               f'<a href="{h(url+"/json")}">Exportera hela rapporten (JSON)</a></p>')
    details = ('<section class="panel" id="coverage-details"><h2>Deldetaljer – ' + h(SUPPORT_FILTERS[support])
               + '</h2>' + filters + exports
               + f'<p>{len(selected)} deltyper · {sum(p["quantity"] for p in selected)} delar · Sida {number} av {pages}</p>'
               + '<div class="table-wrap"><table class="coverage-details"><thead><tr><th>LDraw-ID / käll-ID</th>'
               '<th>Beskrivning</th><th>Kategori</th><th>Antal</th><th>Stöd / orsak</th><th>Kopplingsfamiljer</th>'
               '</tr></thead><tbody>' + ''.join(detail_rows) + '</tbody></table></div>'
               + ('<p>Inga delar matchar filtret.</p>' if not selected else '')
               + f'<nav>{links}</nav></section>')
    return f'<h2>{h(title)}</h2>{counts}{details}{grouping}<details><summary>Källor och kataloginformation</summary>{metadata}</details><p><a href="/coverage">Ny analys</a></p>'
