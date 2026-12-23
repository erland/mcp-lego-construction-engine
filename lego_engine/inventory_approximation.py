"""Approximate references for rows that no exact reference resolved."""
from app.library.index import KIND_PHYSICAL_COLOUR, kind_of

from . import mold_inventory
from .assembly_inventory import METHOD as ASSEMBLY_METHOD
from .design_variants import METHOD as DESIGN_METHOD
from .legacy_variants import METHOD as LEGACY_METHOD
from .print_inventory import METHOD as PRINT_METHOD


def _csv_evidence(row):
    return row.get('set_evidence') or row.get('element_evidence', {})


def _from_snapshot(row):
    return _csv_evidence(row).get('source') == 'rebrickable_csv'


def _physical_source(row):
    """The Rebrickable part number and color behind a row, if it has one."""
    if row.get('set_evidence'):
        info = row['set_evidence']
        return info['part_num'], info['ldraw_color']
    if row['input']['source'] == 'rebrickable':
        return row['input']['id'].strip().casefold(), row['input']['color']
    info = row.get('element_evidence', {})
    if row['input']['source'] == 'element' and info.get('source') == 'rebrickable_csv':
        return info['part_num'], info['ldraw_color']
    return None, None


def _eligible(engine, row):
    status = row['status']
    if status in ('unknown_id', 'unresolved_element_part', 'unresolved_set_part'):
        return True
    if status == 'unsupported_part' and (row.get('set_evidence')
            or row.get('element_evidence', {}).get('source') == 'rebrickable_csv'):
        header = engine.mechanics.catalog_headers.get(row.get('part_id'))
        return header is not None and kind_of(header) == KIND_PHYSICAL_COLOUR
    return (status == 'ambiguous_id' and len(row.get('candidates', [])) <= 1
            and bool(row.get('set_evidence') or row.get('element_evidence')))


def _overrides(row, reference):
    """Whether this kind of reference may replace the row's exact outcome."""
    method = reference.get('method')
    if row['status'] == 'unsupported_part':
        return method == ASSEMBLY_METHOD and reference['source_ldraw_id'] == row.get('part_id')
    if row['status'] != 'ambiguous_id':
        return True
    candidates = row.get('candidates', [])
    if method == DESIGN_METHOD:
        return all(p == reference['ldraw_id'] for p in candidates)
    if method == PRINT_METHOD:
        return not candidates
    return method == LEGACY_METHOD and all(
        p == reference['ldraw_id'] or p in reference['legacy_ldraw_targets'] for p in candidates)


def _apply(engine, row, part_id, reference, color):
    if _from_snapshot(row) and _csv_evidence(row).get('catalog_imported_at') != reference['catalog_imported_at']:
        row['status'] = 'catalog_changed'
        return
    row.update(part_id=part_id, mechanical_reference=reference)
    if color is None:
        row['status'] = 'missing_color'
        return
    if 'required_ldraw_color' in reference and color != reference['required_ldraw_color']:
        row['status'] = 'assembly_color_conflict'
        return
    try:
        engine._validate_color(color, physical=True)
    except ValueError:
        row['status'] = 'invalid_color'
        return
    row.update(status='resolved_approximate', color=color, quantity=row['input']['quantity'])


def approximate(engine, results, database):
    """Update eligible rows in place; return 'unavailable' if the catalog could not be read."""
    eligible = [(row, *_physical_source(row)) for row in results if _eligible(engine, row)]
    prefix = mold_inventory.PREFIX
    eligible = [(row, identifier, color) for row, identifier, color in eligible
                if identifier and mold_inventory.source_id(prefix + identifier) is not None]
    try:
        evidence = mold_inventory.resolve_mold_references(
            engine.mechanics, [identifier for _, identifier, _ in eligible], database=database)
    except mold_inventory.CatalogUnavailableError:
        # Offline exact lookup still works. Never silently treat a missing
        # catalog as evidence of equivalence or mix a changed snapshot.
        for row, _, _ in eligible:
            if _from_snapshot(row):
                row['status'] = 'catalog_changed'
        return 'unavailable'
    for row, identifier, color in eligible:
        part_id = prefix + identifier
        if part_id in evidence and _overrides(row, evidence[part_id]):
            _apply(engine, row, part_id, evidence[part_id], color)
    return None
