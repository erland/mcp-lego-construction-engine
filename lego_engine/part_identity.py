"""Non-mutating inventory import: exact rows, then approximations, then finite stock."""
from collections import Counter

from .element_catalog import lookup_elements
from .inventory_approximation import approximate
from .inventory_rows import resolve_row
# Keep the existing public imports from part_identity stable.
from .part_references import (MAX_IMPORT_ROWS, MAX_SET_IMPORT_ROWS, InventoryReference,
                              csv_part_candidates, design_candidates, element_mapping, references)
from .set_inventory import fetch_set_inventory

RESOLVED = ('resolved', 'resolved_approximate')


def _set_rows(engine, set_number, include_spares, database):
    inventory = fetch_set_inventory(set_number, database=database, include_spares=include_spares)
    entries = inventory['color_rows']
    if not 1 <= len(entries) <= MAX_SET_IMPORT_ROWS:
        raise ValueError(f'Set must contain 1 to {MAX_SET_IMPORT_ROWS} distinct part/color rows')
    imported_at = inventory['catalog_imported_at']
    set_info = {k: v for k, v in inventory.items() if k not in ('rows', 'part_metadata', 'color_rows')}
    results = [resolve_row(engine, InventoryReference(source='rebrickable', id=e['part_num'], quantity=e['quantity']),
                           set_entry=e, imported_at=imported_at) for e in entries]
    return results, set_info, 'not_requested', imported_at


def _listed_rows(engine, rows, database):
    if not 1 <= len(rows) <= MAX_IMPORT_ROWS:
        raise ValueError(f'Provide one to {MAX_IMPORT_ROWS} inventory rows')
    inputs = [InventoryReference.model_validate(row) for row in rows]
    catalog, status, imported_at = lookup_elements(
        [r.id.strip().casefold() for r in inputs if r.source == 'element'], database)
    results = [resolve_row(engine, row,
                           element_rows=catalog.get(row.id.strip().casefold()) if row.source == 'element' else None,
                           catalog_status=status, imported_at=imported_at) for row in inputs]
    return results, None, status, imported_at


def _omission(row):
    source = row.get('set_evidence') or row.get('element_evidence', {})
    return {'input': row['input'], 'status': row['status'],
            **{k: source[k] for k in ('color_id', 'color_name', 'ldraw_color') if k in source},
            **({'part_id': row['part_id']} if 'part_id' in row else {})}


def resolve_inventory(engine, rows=None, *, set_number=None, include_spares=False,
                      allow_mold_references=True, allow_partial_inventory=True, database=None):
    """Resolve inventory; return finite accepted stock and explicit exclusions."""
    if (rows is None) == (set_number is None):
        raise ValueError('Provide exactly one of rows or set_number')
    if include_spares and set_number is None:
        raise ValueError('include_spares requires set_number')
    if set_number is not None:
        results, set_info, catalog_status, imported_at = _set_rows(engine, set_number, include_spares, database)
    else:
        results, set_info, catalog_status, imported_at = _listed_rows(engine, rows, database)
    approximation_status = approximate(engine, results, database) if allow_mold_references else None
    if set_info is None:
        # Set rows are independent physical catalog records; only a manually
        # listed part/color may not be given twice. Never choose one or double count.
        counts = Counter((r['part_id'], r['color']) for r in results if r['status'] in RESOLVED)
        for row in results:
            if row['status'] in RESOLVED and counts[row['part_id'], row['color']] > 1:
                row['status'] = 'duplicate_combination'
    complete = all(r['status'] in RESOLVED for r in results)
    accepted = [r for r in results if r['status'] in RESOLVED]
    omitted = [r for r in results if r['status'] not in RESOLVED]
    # Set rows that are aliases of one canonical part add up per physical color.
    stock = Counter()
    for r in accepted:
        stock[r['part_id'], r['color']] += r['quantity']
    accepted_quantity = sum(stock.values())
    omitted_quantity = sum(r['input']['quantity'] for r in omitted)
    catalog_changed = any(r['status'] == 'catalog_changed' for r in omitted)
    # A partial result is safe only when it contains usable stock and no
    # mixed catalog snapshot. Complete retains its original literal meaning.
    partial = not complete and allow_partial_inventory and accepted_quantity > 0 and not catalog_changed
    ready = complete or partial

    return {'mapping_version': element_mapping()['version'], 'complete': complete,
            'ready_to_create': ready, 'partial_inventory': partial,
            'allow_partial_inventory': allow_partial_inventory,
            'inventory_summary': {'requested_rows': len(results), 'accepted_rows': len(accepted),
                'omitted_rows': len(omitted), 'requested_quantity': accepted_quantity + omitted_quantity,
                'accepted_quantity': accepted_quantity, 'omitted_quantity': omitted_quantity},
            'omitted_rows': [_omission(r) for r in omitted],
            **({'approximation_catalog_status': approximation_status} if approximation_status else {}),
            **({'set_inventory': set_info} if set_info is not None else {}),
            **({'element_catalog_status': catalog_status, 'element_catalog_imported_at': imported_at}
               if catalog_status != 'not_requested' else {}),
            'rows': results,
            'allow_mold_references': any(r['status'] == 'resolved_approximate' for r in accepted),
            'color_inventory': ([{'part_id': p, 'color': c, 'quantity': q} for (p, c), q in stock.items()]
                                if ready else None)}
