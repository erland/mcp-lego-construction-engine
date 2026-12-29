"""Conservative model-scoped geometry for incomplete same-part design families."""
from app.library.index import KIND_PART, kind_of

from .part_references import references


METHOD = 'rebrickable_design_variant_reference'


def _duplo(mechanics, part):
    header = mechanics.catalog_headers.get(part)
    return header is not None and header.description.startswith('Duplo ')


def design_variant_reference(mechanics, identifier, design_ids):
    """Use a unique native geometry already linked to this Rebrickable part.

    The CSV groups physical design IDs under one Rebrickable part. This is
    evidence of a shared catalog identity, not proof of identical moulds.
    Require all available LDraw design references (across colours) to agree,
    at least one missing design, and the directly named canonical native part.
    No name-only match, moved source number or choosing between geometries.
    """
    header = mechanics.catalog_headers.get(identifier)
    ids = sorted(set(d for d in design_ids if d))
    if (header is None or kind_of(header) != KIND_PART
            or header.org_type.casefold() != 'part'
            or not 2 <= len(ids) <= 64
            or not all(d.isascii() and d.isdecimal() for d in ids)):
        return None
    by_design = {d:references(mechanics,'design',d) for d in ids}
    # An element design number can collide with the number of a Duplo part,
    # which is no geometry of a part from the ordinary system.
    if not header.description.startswith('Duplo '):
        by_design = {d:[p for p in parts if not _duplo(mechanics, p)]
                     for d, parts in by_design.items()}
    missing = [d for d, parts in by_design.items() if not parts]
    if not missing or len(missing)==len(ids):
        return None
    def canonical(part):
        return mechanics.canonical_part_id(part) if mechanics.native_part(part) is not None else None
    targets = {canonical(p) for parts in by_design.values() for p in parts}
    explicit = {canonical(p) for p in references(mechanics,'rebrickable',identifier)}
    if targets != {identifier} or explicit not in (set(),{identifier}):
        return None
    if not mechanics.capabilities(identifier):
        return None
    info = mechanics.info(identifier)
    if not info.found or info.missing or info.shape.bounds is None:
        return None
    return {'method':METHOD, 'ldraw_id':identifier, 'source_id':identifier,
            'design_ldraw_references':by_design, 'missing_design_ids':missing,
            'geometry_equivalence':'not_verified'}
