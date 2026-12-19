"""Small, read-only MCP views of the same owner-bound Coverage jobs as the portal."""
import json

from .coverage_portal import (MAX_FORM_BYTES, MAX_INPUT_ROWS, MAX_QUANTITY, MAX_REPORT_BYTES,
                              JOB_TIMEOUT_SECONDS, REPORT_TTL_SECONDS, MAX_REPORTS, PAGE_SIZE,
                              parse_job)

PAGE_BYTES = 32 * 1024
LIMITS = {'max_active_jobs_per_process': 1, 'timeout_seconds': JOB_TIMEOUT_SECONDS,
          'report_ttl_seconds': REPORT_TTL_SECONDS, 'max_retained_reports_per_process': MAX_REPORTS,
          'max_report_bytes': MAX_REPORT_BYTES, 'max_page_bytes': PAGE_BYTES,
          'max_page_rows': PAGE_SIZE, 'max_inventory_rows': MAX_INPUT_ROWS,
          'max_inventory_quantity': MAX_QUANTITY}
LIMITATION = ('Detected connection families do not prove full mechanical support. '
              'Partial status requires independent expected-family evidence; '
              'unknown or ambiguous identity is not proof of missing mechanical support.')


def _size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode())


def start_analysis(jobs, owner, scope, set_number, inventory, include_spares, expectations):
    if (scope == 'set') != (set_number is not None) or (scope == 'inventory') != (inventory is not None):
        raise ValueError('Supply only the input matching scope: set_number or inventory; neither for catalog.')
    if include_spares and scope != 'set':
        raise ValueError('include_spares is only available for set scope.')
    form = {'scope': [scope], 'set_number': [set_number or ''],
            'include_spares': ['1' if include_spares else '0'],
            'inventory': [json.dumps(inventory) if inventory is not None else ''],
            'expectations': [json.dumps(expectations) if expectations is not None else '']}
    if _size(form) > MAX_FORM_BYTES:
        raise ValueError('Coverage input exceeds 64 KiB.')
    spec = parse_job(form)
    key = jobs.start(owner, spec)
    return {'state': 'running' if key else 'busy', 'analysis_id': key,
            'limits': LIMITS, 'limitation': LIMITATION}


def _counts(counts):
    return {k: counts[k] for k in ('unique_parts', 'quantity', 'unique_by_status', 'quantity_by_status')}


def _categories(report):
    for namespace, field in (('LDraw', 'categories'), ('Rebrickable', 'rebrickable_categories')):
        for name, counts in report.get(field, {}).items():
            yield {'category': namespace + ': ' + name, **_counts(counts)}


def _parts(report, status, category):
    for part in report['parts']:
        if status and status != part['status']:
            continue
        ldraw_category = 'LDraw: ' + part['category']
        for row in part['inputs']:
            metadata = row.get('rebrickable_metadata', {})
            source_category = ('Rebrickable: ' + metadata['category_name']
                               if 'category_name' in metadata else None)
            if category and category not in (ldraw_category, source_category):
                continue
            essential = {'source': row['source'], 'id': row['id'], 'color': row.get('color'),
                         'quantity': row['quantity'], 'part_id': part['part_id'],
                         'status': part['status'], 'ldraw_category': ldraw_category,
                         'source_category': source_category}
            detail = {**essential, 'description': part.get('description'),
                      'connections': part['connections'],
                      'missing_expected_connections': part['missing_expected_connections'],
                      'completeness': part['completeness'],
                      'ldraw_candidates': row['ldraw_candidates']}
            if 'expectation_source' in part:
                detail.update(expectation_source=part['expectation_source'],
                              expected_connections=part['expected_connections'])
            if _size(detail) > PAGE_BYTES // 2:
                detail = {**essential, 'evidence_omitted': True}
            yield detail


def get_analysis(jobs, owner, analysis_id, view, status, category, offset, limit):
    if view != 'parts' and (status or category):
        raise ValueError('Filters are only supported for parts view.')
    job = jobs.get(owner, analysis_id)
    if job is None:
        return {'state': 'not_found'}
    result = {'state': job.state, 'analysis_id': analysis_id, 'scope': job.scope}
    if job.state != 'complete':
        if job.error:
            result['error'] = job.error
        return result
    report = json.loads(job.report)
    result.update(report_scope=report['scope'], limitation=LIMITATION,
                  summary=_counts(report['summary']),
                  provenance={k: report[k] for k in ('formblocks_commit', 'ldraw_latest_part_update',
                                                    'element_mapping_version')})
    if 'set_inventory' in report:
        inventory = report['set_inventory']
        result['set_inventory'] = {k: inventory[k] for k in (
            'set_number', 'set_name', 'catalog_num_parts', 'source_url', 'catalog_imported_at',
            'include_spares', 'include_minifig_parts', 'excluded_spare_quantity')}
        result['set_inventory']['catalog_skipped_rows'] = inventory.get('catalog_skipped_rows', 0)
    if view == 'summary':
        return result
    rows = (_categories(report) if view == 'categories' else _parts(report, status, category))
    result.update(view=view, offset=offset, rows=[], next_offset=None, total_rows=0,
                  row_unit='category' if view == 'categories' else 'source_inventory_row')
    # Iterate once; retain only a bounded page, not another full report.
    for i, row in enumerate(rows):
        result['total_rows'] += 1
        if i < offset or result['next_offset'] is not None:
            continue
        if len(result['rows']) >= limit:
            result['next_offset'] = i
            continue
        result['rows'].append(row)
        if _size(result) > PAGE_BYTES - 256:
            result['rows'].pop()
            if not result['rows']:
                # Defensive: input IDs and statuses remain available even for a
                # pathological category/description; skip no source rows.
                if view == 'parts':
                    result['rows'].append({k: row[k] for k in
                                           ('source', 'id', 'quantity', 'part_id', 'status')})
                    result['rows'][0]['evidence_omitted'] = True
                else:
                    raise ValueError('Category row exceeds MCP page limit; use the portal JSON export.')
                continue
            result['next_offset'] = i
    return result
