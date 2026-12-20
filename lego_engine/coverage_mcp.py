"""Small, read-only MCP views of the same owner-bound Coverage jobs as the portal."""
import json

from .coverage_portal import (MAX_FORM_BYTES, MAX_INPUT_ROWS, MAX_QUANTITY, MAX_REPORT_BYTES,
                              JOB_TIMEOUT_SECONDS, REPORT_TTL_SECONDS, MAX_REPORTS, PAGE_SIZE,
                              parse_job, filter_parts)
from .coverage_support import LIMITATION, support_status, support_summary, ranked_categories, SUPPORT_FILTERS

PAGE_BYTES = 32 * 1024
LIMITS = {'max_active_jobs_per_process': 1, 'timeout_seconds': JOB_TIMEOUT_SECONDS,
          'report_ttl_seconds': REPORT_TTL_SECONDS, 'max_retained_reports_per_process': MAX_REPORTS,
          'max_report_bytes': MAX_REPORT_BYTES, 'max_page_bytes': PAGE_BYTES,
          'max_page_rows': PAGE_SIZE, 'max_inventory_rows': MAX_INPUT_ROWS,
          'max_inventory_quantity': MAX_QUANTITY}



def _size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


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
    return {**{k: counts[k] for k in ('unique_parts', 'quantity', 'unique_by_status', 'quantity_by_status')},
            **{k: counts[k] for k in ('geometry_proxy_quantity', 'geometry_proxy_unique_parts') if k in counts},
            'support': support_summary(counts)}


def _categories(report):
    for namespace, field in (('Rebrickable', 'rebrickable_categories'), ('LDraw', 'categories')):
        for name, counts in ranked_categories(report.get(field, {})):
            yield {'category': namespace + ': ' + name, **_counts(counts)}


def _parts(report, status, category, support='all'):
    for part in filter_parts(report, status or '', category or '', support):
        ldraw_category = 'LDraw: ' + part['category']
        for row in part['inputs']:
            metadata = row.get('rebrickable_metadata', {})
            source_category = ('Rebrickable: ' + metadata['category_name']
                               if 'category_name' in metadata else None)
            if category and category not in (ldraw_category, source_category):
                continue
            essential = {'source': row['source'], 'id': row['id'], 'color': row.get('color'),
                         'quantity': row['quantity'], 'part_id': part['part_id'],
                         'status': part['status'], 'support_status': support_status(part['status']), 'ldraw_category': ldraw_category,
                         'source_category': source_category}
            detail = {**essential, 'description': part.get('description') or metadata.get('name'),
                      'connections': part['connections'],
                      'missing_expected_connections': part['missing_expected_connections'],
                      'completeness': part['completeness'],
                      'ldraw_candidates': row['ldraw_candidates']}
            if 'element_evidence' in row:
                detail['element_evidence'] = row['element_evidence']
            if 'mechanical_reference' in row:
                essential['geometry_proxy'] = detail['geometry_proxy'] = True
                detail['mechanical_reference'] = row['mechanical_reference']
                essential['original_identity_status'] = detail['original_identity_status'] = row['mechanical_reference'].get('original_identity_status')
            if 'expectation_source' in part:
                detail.update(expectation_source=part['expectation_source'],
                              expected_connections=part['expected_connections'])
            for field in ('automatic_expectations', 'manual_expected_connections'):
                if field in part:
                    detail[field] = part[field]
            if _size(detail) > PAGE_BYTES // 2:
                detail = {**essential, 'evidence_omitted': True}
            yield detail


def get_analysis(jobs, owner, analysis_id, view, status, category, offset, limit, support=None):
    if view not in ('parts', 'gaps') and (status or category or support):
        raise ValueError('Filters are only supported for parts or gaps view.')
    if view == 'gaps' and support in ('all', 'likely_supported'):
        raise ValueError('Use parts view for likely supported parts.')
    support = support or ('gaps' if view == 'gaps' else 'all')
    if support not in SUPPORT_FILTERS:
        raise ValueError('Invalid support filter.')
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
    if 'expectation_rules_version' in report:
        result['provenance']['expectation_rules_version'] = report['expectation_rules_version']
    for key in ('element_catalog_status','element_catalog_imported_at'):
        if key in report:
            result['provenance'][key] = report[key]
    if 'set_inventory' in report:
        inventory = report['set_inventory']
        result['set_inventory'] = {k: inventory[k] for k in (
            'set_number', 'set_name', 'catalog_num_parts', 'source_url', 'catalog_imported_at',
            'include_spares', 'include_minifig_parts', 'excluded_spare_quantity')}
        result['set_inventory']['catalog_skipped_rows'] = inventory.get('catalog_skipped_rows', 0)
    if view == 'summary':
        # The primary category system is Rebrickable for sets; avoid counting
        # the same physical pieces twice across the two taxonomies.
        field, prefix = ('rebrickable_categories', 'Rebrickable: ') if report.get('rebrickable_categories') else ('categories', 'LDraw: ')
        result['top_gap_categories'] = [
            {'category': prefix+name, **{k: support_summary(counts)[k] for k in ('gap_unique_parts','gap_quantity')}}
            for name, counts in ranked_categories(report[field])[:5] if support_summary(counts)['gap_unique_parts']]
        from itertools import islice
        result['gap_preview'] = [
            {k: row[k] for k in ('source','id','quantity','part_id','status','support_status')}
            for row in islice(_parts(report, None, None, 'gaps'), 5)]
        return result
    rows = (_categories(report) if view == 'categories' else _parts(report, status, category, support))
    result.update(view=view, support_filter=support if view != 'categories' else None, offset=offset, rows=[], next_offset=None, total_rows=0,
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
                if view in ('parts', 'gaps'):
                    result['rows'].append({k: row[k] for k in
                                           ('source', 'id', 'quantity', 'part_id', 'status', 'support_status')})
                    result['rows'][0]['evidence_omitted'] = True
                else:
                    raise ValueError('Category row exceeds MCP page limit; use the portal JSON export.')
                continue
            result['next_offset'] = i
    return result
