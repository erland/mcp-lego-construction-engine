"""Conservative geometry-only fallbacks for Rebrickable set coverage.

Do not use these candidates for inventory import or substitute rendered parts.
Exact external/design evidence (including ambiguity) always wins.
"""
from re import fullmatch, search

from app.library.index import KIND_PART, KIND_ALIAS, KIND_MOVED, KIND_PHYSICAL_COLOUR, kind_of


def _family_dimensions(name):
    # Corroborate a same-number native reference for common System families.
    # An equal number alone is not cross-catalog evidence.
    name = name.casefold()
    family = search(r'\b(brick|plate|tile)\b', name)
    dimensions = search(r'\b(\d+)\s*x\s*(\d+)\b', name)
    return (family[0], dimensions.groups()) if family and dimensions else None


def _native_candidate(mechanics, identifier, name, canonical):
    header = mechanics.catalog_headers.get(identifier)
    if header is None or kind_of(header) not in {KIND_PART, KIND_ALIAS, KIND_MOVED}:
        return None
    target = canonical(mechanics.catalog_headers, identifier)
    if not target:
        return None
    target_header = mechanics.catalog_headers[target]
    if kind_of(target_header) != KIND_PART:
        return None
    signature = _family_dimensions(name)
    if signature and signature == _family_dimensions(target_header.description):
        return target
    return None


def _colour_target(mechanics, part_id, canonical):
    """Only unwrap one explicitly physical-colour shortcut with identity pose."""
    header = mechanics.catalog_headers[part_id]
    if kind_of(header) != KIND_PHYSICAL_COLOUR:
        return None
    try:
        lines = (mechanics.root / 'parts' / f'{part_id}.dat').read_text(encoding='utf-8-sig').splitlines()
        geometry = [line.split(maxsplit=14) for line in lines if line.strip()
                    and line.split()[0] in ('1', '2', '3', '4', '5')]
        if len(geometry) != 1 or len(geometry[0]) != 15 or geometry[0][0] != '1':
            return None
        fields = geometry[0]
        if (not fullmatch(r'\d+', fields[1])
                or int(fields[1]) in (16, 24)
                or tuple(float(v) for v in fields[2:14]) != (0,0,0,1,0,0,0,1,0,0,0,1)):
            return None
        name = fields[14].casefold()
        if not fullmatch(r'[a-z0-9][a-z0-9_-]*\.dat', name):
            return None
        return canonical(mechanics.catalog_headers, name[:-4])
    except (OSError, UnicodeError, ValueError):
        return None


def fallback(mechanics, source_id, metadata, status, target, canonical):
    """Return (mechanical target, provenance), or None without changing identity."""
    if status is None and target:
        colour = _colour_target(mechanics, target, canonical)
        if colour and colour != target:
            return colour, {'method': 'physical_colour_shortcut', 'source_ldraw_id': target,
                            'ldraw_id': colour}
        return None
    if status != 'unknown_identity':
        return None
    native = _native_candidate(mechanics, source_id, metadata['name'], canonical)
    if native:
        return native, {'method': 'same_number_corroborated', 'source_name': metadata['name'],
                        'ldraw_id': native}
    # Only a single direct decoration relationship. Mold/alternate, assembly
    # and other relationships do not establish mechanically equivalent geometry.
    parents = metadata.get('print_parents', [])
    if len(parents) != 1 or parents[0]['id'] == source_id or not parents[0]['name']:
        return None
    parent = parents[0]
    explicit = mechanics.external_ids.get(('rebrickable', parent['id']), ())
    if explicit:
        targets = {canonical(mechanics.catalog_headers, p) for p in explicit}
        candidate = next(iter(targets)) if len(targets) == 1 and None not in targets else None
        if candidate and kind_of(mechanics.catalog_headers[candidate]) != KIND_PART:
            candidate = None
    else:
        candidate = _native_candidate(mechanics, parent['id'], parent['name'], canonical)
    if candidate:
        return candidate, {'method': 'rebrickable_print_parent', 'relation': 'P',
                           'parent_id': parent['id'], 'parent_name': parent['name'],
                           'ldraw_id': candidate}
    return None
