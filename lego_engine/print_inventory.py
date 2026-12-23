"""Model-scoped references to the undecorated base of a printed part."""
from app.library.index import KIND_PART, kind_of

from .part_references import references
from .set_inventory import add_part_relationships
from .legacy_variants import legacy_variant_reference


METHOD = 'rebrickable_print_parent'


def load_parent_evidence(db, metadata):
    """Load direct print parents' designs and detect decorated parents.

    Read from the same CSV snapshot as the physical source; no traversal of
    mould, alternative or additional decoration relationships.
    """
    parents = {details['print_parents'][0]['id'] for details in metadata.values()
               if len(details.get('print_parents', ())) == 1}
    if not parents:
        return {}
    ids = sorted(parents)
    placeholders = ','.join('?' for _ in ids)
    details = {part.casefold(): {'name': name, 'part_cat_id': category, 'design_ids': []}
               for part,name,category in db.execute(
                   f'SELECT part_num,name,part_cat_id FROM parts WHERE part_num IN ({placeholders})', ids)}
    for part, design in db.execute(
        f'SELECT DISTINCT part_num,design_id FROM elements WHERE part_num IN ({placeholders}) '
        'AND design_id IS NOT NULL', ids
    ):
        if part.casefold() in details:
            details[part.casefold()]['design_ids'].append(design)
    add_part_relationships(db,details)
    return details


def print_reference(mechanics, identifier, metadata, parent_evidence):
    """Approximate geometry only, never replace known or ambiguous exact evidence."""
    if (identifier in mechanics.catalog_headers or metadata['ldraw_ids']
            or references(mechanics, 'rebrickable', identifier)):
        return None
    parents = metadata.get('print_parents', ())
    if len(parents) != 1:
        return None
    parent = parents[0]
    parent_id = parent['id']
    details = parent_evidence.get(parent_id)
    if (parent_id == identifier or not details or details.get('print_parents')
            or not parent.get('name')):
        return None
    ids = sorted(set(d for d in details['design_ids'] if d))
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
    legacy = None
    target = next(iter(targets)) if len(targets) == 1 and None not in targets else None
    if target is None or (parent_id in mechanics.catalog_headers and parent_id != target):
        legacy = legacy_variant_reference(mechanics,parent_id,details)
        if not legacy:
            return None
        target = legacy['ldraw_id']
    header = mechanics.catalog_headers[target]
    if kind_of(header) != KIND_PART or header.org_type.casefold() != 'part':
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
            'rendered_decoration': 'omitted', 'geometry_equivalence': 'not_verified',
            **({'parent_legacy_resolution':legacy} if legacy else {})}
