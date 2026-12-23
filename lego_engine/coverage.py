"""Read-only coverage diagnostics, not a proof of physical buildability."""
from collections import Counter, defaultdict

from app.library.categories import category_of
from app.library.headers import release_of
from app.library.index import KIND_ALIAS, KIND_MOVED, KIND_PART, kind_of, moved_target

from .mechanics import FORMBLOCKS_COMMIT, supported_category
from .part_references import InventoryReference, element_mapping, references, csv_part_candidates
from .coverage_support import support_status, support_summary
from .coverage_expectations import SourceExpectations, SOURCE, VERSION
from .coverage_identity import fallback
from .coverage_molds import mold_reference


def _canonical_geometry(headers, part_id):
    """Follow explicit aliases even for categories outside the placement catalog."""
    seen = set()
    while part_id in headers and part_id not in seen:
        seen.add(part_id)
        header = headers[part_id]
        kind = kind_of(header)
        if kind not in {KIND_ALIAS, KIND_MOVED}:
            return part_id
        if not header.first_reference:
            break
        part_id = moved_target(header)
    return None


def _identity(mechanics, row, external_ids=(), element_rows=None):
    identifier = row.id.strip().casefold()
    source = row.source
    if source == 'element' and element_rows:
        if len(element_rows) != 1:
            return 'ambiguous_identity', [], None
        raw, _, ambiguous = csv_part_candidates(mechanics,element_rows[0])
        if ambiguous:
            return 'ambiguous_identity', raw, None
        source = 'rebrickable'
    elif source == 'element':
        entries = [e for e in element_mapping()['entries'] if e['element_id'] == identifier]
        if len(entries) != 1:
            return ('ambiguous_identity' if entries else 'unknown_identity'), [], None
        source, identifier = 'design', entries[0]['design_id']
    if not element_rows:
        raw = sorted(set(references(mechanics, source, identifier)) | set(external_ids))
    if not raw:
        return ('missing_ldraw_reference' if source == 'ldraw' else 'unknown_identity'), [], None
    # A missing referenced variant must not make another existing candidate
    # look unique. Collapse explicit aliases only when they can be resolved.
    targets = {_canonical_geometry(mechanics.catalog_headers, p) or p for p in raw}
    if len(targets) != 1:
        return 'ambiguous_identity', raw, None
    target = next(iter(targets))
    if target not in mechanics.catalog_headers:
        return 'missing_ldraw_reference', raw, None
    if any(_canonical_geometry(mechanics.catalog_headers, p) is None for p in raw):
        return 'unresolved_geometry', raw, None
    return None, raw, targets.pop()


def _describe(mechanics, part_id, expectations, source_expectations):
    header = mechanics.catalog_headers[part_id]
    category = category_of(header) or 'Unknown'
    kind = kind_of(header)
    result = {'part_id': part_id, 'description': header.description, 'category': category,
              'catalog_kind': kind, 'connections': [], 'missing_expected_connections': [],
              'completeness': 'not_verified'}
    if kind != KIND_PART or not supported_category(header, category):
        return {**result, 'status': 'unsupported_category'}
    info = mechanics.info(part_id)
    if not info.found or info.shape.bounds is None:
        return {**result, 'status': 'unresolved_geometry'}
    detected = sorted(mechanics.capabilities(part_id))
    result['connections'] = detected
    automatic = source_expectations.infer(part_id, header.description)
    manual = expectations.get(part_id)
    if automatic:
        result['automatic_expectations'] = automatic
    if manual or automatic:
        expected = set(automatic) | set(manual['connections'] if manual else ())
        missing = sorted(expected - set(detected))
        result.update(expected_connections=sorted(expected),
                      expectation_source=manual['source'] if manual else SOURCE,
                      missing_expected_connections=missing)
        if manual:
            result['manual_expected_connections'] = sorted(set(manual['connections']))
        if missing and detected:
            return {**result, 'status': 'partial'}
        # Matching family names does not prove complete connector positions,
        # orientations or multiplicities; never claim full mechanical support.
        if not missing:
            result['completeness'] = 'expected_families_detected'
    return {**result, 'status': 'connections_detected' if detected else 'no_supported_connections'}


def _variant_consensus(mechanics, source_id, candidates, expectations, source_expectations):
    """Report a common verified stud interface without selecting any mould.

    Restrict to explicitly source-keyword-linked canonical alternatives, with
    matching complete detected standard-stud profiles and bounding extents.
    Unresolved/unsupported/conflicting alternatives retain unknown identity.
    """
    targets = {_canonical_geometry(mechanics.catalog_headers,p) for p in candidates}
    explicit = {_canonical_geometry(mechanics.catalog_headers,p)
                for p in mechanics.external_ids.get(('rebrickable',source_id), ())}
    if None in targets or not 2 <= len(targets) <= 8 or targets != explicit:
        return None
    profiles, bounds, categories = set(), set(), set()
    descriptions = []
    for p in sorted(targets):
        header = mechanics.catalog_headers[p]
        if kind_of(header) != KIND_PART or header.org_type.casefold() != 'part':
            return None
        detail = _describe(mechanics,p,expectations,source_expectations)
        if detail['status'] != 'connections_detected':
            return None
        info = mechanics.info(p)
        if info.missing or any(c.kind not in {'stud','anti_stud'} for c in info.connectors):
            return None
        profiles.add(tuple(sorted((c.kind,c.position,c.axis,c.ref or (),c.length)
                                   for c in info.connectors)))
        bounds.add(info.shape.bounds)
        categories.add(detail['category'])
        descriptions.append(detail)
    if len(profiles)!=1 or len(bounds)!=1 or len(categories)!=1:
        return None
    shared = descriptions[0]['connections']
    if not shared or any(d['connections']!=shared for d in descriptions):
        return None
    # Deliberately omit a chosen part_id, and keep each candidate's evidence.
    evidence = {'method':'mechanical_variant_consensus','original_identity_status':'ambiguous_identity',
                'ldraw_ids':sorted(targets),'candidate_connections':[
                    {'part_id':d['part_id'],'description':d['description'],'connections':d['connections'],
                     'expected_connections':d.get('expected_connections',[])}
                    for d in descriptions],
                'connector_profile':[{'kind':k,'position':pos,'axis':axis,'ref':ref,'length':span}
                                     for k,pos,axis,ref,span in next(iter(profiles))]}
    return {'part_id':None,'category':descriptions[0]['category'],'catalog_kind':'variant_consensus',
            'connections':shared,'missing_expected_connections':[],'completeness':'not_verified',
            'status':'connections_detected'}, evidence


def analyze_coverage(mechanics, rows=None, *, expectations=None, rebrickable_metadata=None, database=None):
    """Analyze explicit source IDs or all canonical LDraw Part headers (rows=None).

    Expectations are optional independently sourced family-level evidence, keyed by
    canonical ID, with connections and a source string. No model or color needed.
    Duplicate/colored rows are quantities of the same physical part type.
    """
    expectations = {} if expectations is None else expectations
    if not isinstance(expectations, dict):
        raise ValueError('Expectations must be keyed by canonical LDraw ID')
    for part, evidence in expectations.items():
        if (not isinstance(evidence, dict) or not isinstance(evidence.get('source'), str) or not evidence['source'].strip()
                or not isinstance(evidence.get('connections'), list)
                or not evidence['connections']
                or not all(isinstance(c, str) and c for c in evidence['connections'])):
            raise ValueError(f'Invalid connection expectations for {part}')
    # Optional per-request metadata supplied exclusively by the set inventory adapter.
    rebrickable_metadata = rebrickable_metadata or {}
    catalog_mode = rows is None
    if catalog_mode:
        rows = (dict(source='ldraw', id=p, quantity=1)
                for p, h in mechanics.catalog_headers.items() if kind_of(h) == KIND_PART)
    elements, element_status, imported_at = {}, 'not_requested', None
    if not catalog_mode:
        rows = [InventoryReference.model_validate(data) for data in rows]
        from .element_catalog import lookup_elements
        elements, element_status, imported_at = lookup_elements([r.id.strip().casefold() for r in rows if r.source=='element'], database)
    grouped = {}
    source_expectations = SourceExpectations(mechanics.root)
    for data in rows:
        row = InventoryReference.model_validate(data)
        if row.quantity == 0:
            continue
        source_metadata = (rebrickable_metadata.get(row.id.strip().casefold())
                           if row.source == 'rebrickable' else None)
        status, candidates, part_id = _identity(mechanics, row,
                                                source_metadata['ldraw_ids'] if source_metadata else (),
                                                elements.get(row.id.strip().casefold()) if row.source=='element' else None)
        consensus = (_variant_consensus(mechanics,row.id.strip().casefold(),candidates,
                         expectations,source_expectations)
                     if source_metadata is not None and status=='ambiguous_identity' else None)
        mechanical_reference = (fallback(mechanics, row.id.strip().casefold(), source_metadata,
                                         status, part_id, _canonical_geometry)
                                if source_metadata is not None else None)
        if not consensus and not mechanical_reference and source_metadata is not None:
            mechanical_reference = mold_reference(mechanics,row.id.strip().casefold(),
                                                 source_metadata,status,_canonical_geometry)
        if consensus:
            consensus_result,evidence = consensus
            consensus_result['description'] = source_metadata.get('name','')
            mechanical_reference = (None,evidence)
        elif mechanical_reference:
            part_id, evidence = mechanical_reference
            evidence = {**evidence, 'original_identity_status': status or 'resolved'}
            status = None
        # A geometry proxy is not an exact part identity; preserve source
        # variant groups even when they use the same underlying geometry.
        key = (('geometry_proxy', row.id.strip().casefold()) if mechanical_reference else
               ('part', part_id) if part_id is not None else (row.source, row.id.strip().casefold()))
        if key not in grouped:
            grouped[key] = (consensus_result if consensus else {'part_id': None, 'category': 'Unknown', 'status': status,
                             'connections': [], 'missing_expected_connections': [],
                             'completeness': 'not_verified'} if status else
                            _describe(mechanics, part_id, expectations, source_expectations))
            if mechanical_reference and evidence['method'] == 'rebrickable_mold_reference':
                detail = grouped[key]
                evidence['reference_status'] = detail['status']
                if detail['status'] == 'connections_detected':
                    detail['status'] = 'approximate_mold'
                detail['completeness'] = 'not_verified'
            grouped[key].update(quantity=0, inputs=[], support_status=support_status(grouped[key]['status']))
        entry = grouped[key]
        entry['quantity'] += row.quantity
        input_entry = {'source': row.source, 'id': row.id, 'quantity': row.quantity, 'color': row.color,
                       'ldraw_candidates': candidates}
        if row.source == 'element' and elements.get(row.id.strip().casefold()):
            input_entry['element_evidence'] = elements[row.id.strip().casefold()]
        if source_metadata is not None:
            input_entry['rebrickable_metadata'] = source_metadata
        if mechanical_reference:
            if evidence['method'] == 'rebrickable_mold_reference' and 'reference_status' not in evidence:
                evidence['reference_status'] = entry['mechanical_reference']['reference_status']
            input_entry['mechanical_reference'] = evidence
            entry['mechanical_reference'] = evidence
        entry['inputs'].append(input_entry)
    parts = sorted(grouped.values(), key=lambda p: (p['category'].casefold(), p['part_id'] or '',
                                                    p['inputs'][0]['source'], p['inputs'][0]['id']))
    def counts(items):
        unique, quantity, connections, missing = Counter(), Counter(), Counter(), Counter()
        for item in items:
            unique[item['status']] += 1
            quantity[item['status']] += item['quantity']
            connections.update(item['connections'])
            missing.update(item['missing_expected_connections'])
        result = {'unique_parts': sum(unique.values()), 'quantity': sum(quantity.values()),
                'unique_by_status': dict(sorted(unique.items())),
                'quantity_by_status': dict(sorted(quantity.items())),
                'connection_family_unique_counts': dict(sorted(connections.items())),
                'missing_expected_family_unique_counts': dict(sorted(missing.items()))}
        proxies = [item for item in items if item.get('mechanical_reference')]
        result['geometry_proxy_quantity'] = sum(item['quantity'] for item in proxies)
        result['geometry_proxy_unique_parts'] = len(proxies)
        result['support'] = support_summary(result)
        return result
    by_category = defaultdict(list)
    for part in parts:
        by_category[part['category']].append(part)
    return {'scope': 'canonical_ldraw_parts' if catalog_mode else 'inventory',
            'formblocks_commit': FORMBLOCKS_COMMIT,
            'expectation_rules_version': VERSION,
            'ldraw_latest_part_update': max((release_of(h) for h in mechanics.catalog_headers.values()), default=''),
            'element_mapping_version': element_mapping()['version'],
            **({'element_catalog_status':element_status,'element_catalog_imported_at':imported_at}
               if element_status!='not_requested' else {}),
            'summary': counts(parts),
            'categories': {k: counts(v) for k, v in sorted(by_category.items())},
            'parts': parts}
