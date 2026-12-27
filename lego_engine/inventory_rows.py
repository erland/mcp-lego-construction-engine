"""Exact resolution of one inventory row."""
import re

from .element_catalog import ldraw_color
from .part_references import csv_part_candidates, element_mapping, references


def resolve_row(engine, row, *, element_rows=None, set_entry=None, catalog_status=None, imported_at=None,
                own_number=False):
    """Resolve from the set entry, the element catalog or the reference itself."""
    out = {'input': row.model_dump(), 'status': 'unknown_id'}
    if set_entry is not None:
        return _from_csv(engine, out, row, set_entry, 'set_evidence', 'unmapped_set_color',
                         'unresolved_set_part', imported_at, own_number)
    if row.source == 'element' and element_rows:
        if len(element_rows) != 1:
            return {**out, 'status': 'ambiguous_id', 'element_candidates': element_rows}
        return _from_csv(engine, out, row, element_rows[0], 'element_evidence', 'unmapped_element_color',
                         'unresolved_element_part', imported_at)
    identifier = row.id.strip().casefold()
    if row.source == 'element':
        return _from_element_mapping(engine, out, row, identifier, catalog_status)
    raw = references(engine.mechanics, row.source, identifier)
    # LDraw names parts by design number: the catalog giving this part that
    # very number settles it where no LDraw header names Rebrickable.
    if not raw and own_number:
        raw = _by_design_number(engine, out, identifier)
    if not raw:
        return out
    return _select_part(engine, out, row, raw, row.source, identifier, row.color)


def _from_csv(engine, out, row, entry, field, unmapped, unresolved, imported_at, own_number=False):
    color_code, color_candidates = ldraw_color(engine.mechanics, entry)
    out[field] = {**entry, 'source': 'rebrickable_csv', 'catalog_imported_at': imported_at,
                  'ldraw_color': color_code, 'color_candidates': color_candidates}
    if color_code is None:
        return {**out, 'status': unmapped}
    if row.color is not None and row.color != color_code:
        return {**out, 'status': 'color_conflict'}
    raw, evidence, ambiguous = csv_part_candidates(engine.mechanics, entry)
    out[field].update(evidence)
    # A design number shared by two mould letters leads to the wrong one: the
    # set names 3070b, and design 3070 is the file 3070a.
    number = entry['part_num'].casefold()
    if (own_number and raw and not evidence['rebrickable_ldraw_references']
            and all(_other_mould(part, number) for part in raw)
            and (own := _by_design_number(engine, out, number))):
        raw, ambiguous = own, False
    if ambiguous:
        return {**out, 'status': 'ambiguous_id', 'candidates': raw}
    if not raw:
        return {**out, 'status': unresolved}
    return _select_part(engine, out, row, raw, 'rebrickable', entry['part_num'], color_code)


def _other_mould(part, number):
    """3070a for 3070b: the same number with another mould letter."""
    letter = re.compile(r'(?<=[0-9])[a-z]$')
    return part != number and bool(letter.search(number)) and letter.sub('', part) == letter.sub('', number)


def _by_design_number(engine, out, identifier):
    raw = references(engine.mechanics, 'design' if identifier.isdecimal() else 'ldraw', identifier)
    if raw:
        out['design_number_evidence'] = identifier
    return raw


def _from_element_mapping(engine, out, row, identifier, catalog_status):
    """The small bundled element list, for elements the local catalog does not hold."""
    mapping = element_mapping()
    out['element_catalog_status'] = catalog_status or 'not_requested'
    entries = [item for item in mapping['entries'] if item['element_id'] == identifier]
    if not entries:
        return out
    if len(entries) != 1:
        return {**out, 'status': 'ambiguous_id', 'element_candidates': entries}
    entry = entries[0]
    design_id = entry['design_id']
    out['element_evidence'] = {'design_id': design_id, 'color': entry['ldraw_color'],
                               'source': mapping['sources'][entry['source']],
                               'mapping_version': mapping['version']}
    if row.color is not None and row.color != entry['ldraw_color']:
        return {**out, 'status': 'color_conflict'}
    raw = references(engine.mechanics, 'design', design_id)
    if not raw:
        return out
    return _select_part(engine, out, row, raw, 'design', design_id, entry['ldraw_color'])


def _select_part(engine, out, row, raw, source, identifier, color):
    """Accept the references only when they name one supported part in a real color."""
    mechanics = engine.mechanics
    out['catalog_evidence'] = {'source': source, 'id': identifier, 'ldraw_references': raw}
    # Keep unsupported candidates in ambiguity decisions. Only collapse aliases
    # whose canonical identity is known, without silently choosing a supported mold.
    candidates = {}
    for part in raw:
        metadata = mechanics.native_part(part)
        canonical = mechanics.canonical_part_id(part) if metadata is not None else part
        candidates.setdefault(canonical, []).append(part)
    if len(candidates) != 1:
        return {**out, 'status': 'ambiguous_id', 'candidates': sorted(candidates)}
    canonical = next(iter(candidates))
    if not mechanics.capabilities(canonical):
        return {**out, 'status': 'unsupported_part', 'part_id': canonical}
    out['part_id'] = canonical
    if color is None:
        return {**out, 'status': 'missing_color'}
    try:
        engine._validate_color(color, physical=True)
    except ValueError:
        return {**out, 'status': 'invalid_color'}
    return {**out, 'status': 'resolved', 'color': color, 'quantity': row.quantity}
