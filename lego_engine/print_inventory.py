"""Model-scoped references to the undecorated base of a printed part."""
from app.library.index import KIND_PART, kind_of

from .part_identity import references


METHOD = 'rebrickable_print_parent'


def load_parent_evidence(db, metadata):
    """Load direct print parents' designs and detect decorated parents.

    Read from the same CSV snapshot as the physical source; no traversal of
    mould, alternative or additional decoration relationships.
    """
    parents = {details['print_parents'][0]['id'] for details in metadata.values()
               if len(details.get('print_parents', ())) == 1}
    designs = {parent: [] for parent in parents}
    if not parents:
        return designs, set()
    ids = sorted(parents)
    placeholders = ','.join('?' for _ in ids)
    for part, design in db.execute(
        f'SELECT DISTINCT part_num,design_id FROM elements WHERE part_num IN ({placeholders}) '
        'AND design_id IS NOT NULL', ids
    ):
        designs[part.casefold()].append(design)
    decorated = {part.casefold() for part, in db.execute(
        f"SELECT DISTINCT child_part_num FROM part_relationships WHERE rel_type='P' "
        f'AND child_part_num IN ({placeholders})', ids
    )}
    return designs, decorated


def print_reference(mechanics, identifier, metadata, parent_designs, decorated_parents):
    """Approximate geometry only, never replace known or ambiguous exact evidence."""
    if (identifier in mechanics.catalog_headers or metadata['ldraw_ids']
            or references(mechanics, 'rebrickable', identifier)):
        return None
    parents = metadata.get('print_parents', ())
    if len(parents) != 1:
        return None
    parent = parents[0]
    parent_id = parent['id']
    if (parent_id == identifier or parent_id in decorated_parents
            or not parent.get('name')):
        return None
    ids = sorted(set(d for d in parent_designs.get(parent_id, ()) if d))
    if len(ids) > 64:
        return None
    by_design = {d: references(mechanics, 'design', d) for d in ids}
    explicit = references(mechanics, 'rebrickable', parent_id)
    raw = set(explicit) | {p for parts in by_design.values() for p in parts}
    # All available evidence must agree. A bare same-number match is not
    # evidence, nor is a historic moved number sufficient to override a
    # known differently named native parent.
    targets = {mechanics.canonical_part_id(p) if mechanics.native_part(p) is not None
               else None for p in raw}
    if len(targets) != 1 or None in targets:
        return None
    target = next(iter(targets))
    header = mechanics.catalog_headers[target]
    if (kind_of(header) != KIND_PART or header.org_type.casefold() != 'part'
            or (parent_id in mechanics.catalog_headers and parent_id != target)):
        return None
    if not mechanics.capabilities(target):
        return None
    info = mechanics.info(target)
    if not info.found or info.missing or info.shape.bounds is None:
        return None
    return {'method': METHOD, 'relation': 'P', 'source_id': identifier,
            'parent_id': parent_id, 'parent_name': parent['name'], 'ldraw_id': target,
            'parent_design_ldraw_references': by_design,
            'parent_rebrickable_ldraw_references': explicit,
            'rendered_decoration': 'omitted', 'geometry_equivalence': 'not_verified'}
