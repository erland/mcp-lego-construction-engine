"""Direct source-grounded mould references, not exact part identities."""
from re import search, sub

from app.library.index import KIND_PART, kind_of

from .coverage_identity import _native_candidate


def _dimension_signature(name):
    """Corroborate a native number with family and all leading dimensions."""
    match = search(r'^(\w+)\s+(\d+(?:\s*x\s*\d+)+)\b',
                   ' '.join(name.casefold().split()))
    return (match[1], sub(r'\s', '', match[2])) if match else None


def _related_native(mechanics, related, canonical):
    identifier = related['id']
    headers = mechanics.catalog_headers
    explicit = mechanics.external_ids.get(('rebrickable', identifier), ())
    if explicit:
        targets = {canonical(headers, p) for p in explicit}
        if len(targets) != 1 or None in targets:
            return None
        return next(iter(targets))
    # A direct native number is not sufficient by itself. Use the existing
    # name rules, or all dimensions and the named leading family. No moved
    # number (the historic number may refer to a different mould).
    header = headers.get(identifier)
    if header is None or kind_of(header) != KIND_PART or header.org_type.casefold() != 'part':
        return None
    if _native_candidate(mechanics, identifier, related['name'], canonical) == identifier:
        return identifier
    signature = _dimension_signature(related['name'])
    if signature and signature == _dimension_signature(header.description):
        return identifier
    return None


def mold_reference(mechanics, identifier, metadata, status, canonical):
    """Select a unique available related geometry; never resolve exact ambiguity.

    The M relationship establishes a related mould, not geometric equivalence.
    Both directions are meaningful for approximation. No transitive traversal,
    cross-category substitutions or arbitrary choice between available moulds.
    """
    if status not in ('unknown_identity', 'missing_ldraw_reference'):
        return None
    if identifier in mechanics.catalog_headers:
        return None
    related = metadata.get('mold_relations', ())
    if not related or len(related) > 32:
        return None
    candidates = {}
    for relation in related:
        if (relation['id'] == identifier or not relation.get('name')
                or relation['part_cat_id'] != metadata['part_cat_id']):
            continue
        target = _related_native(mechanics, relation, canonical)
        if target is None or kind_of(mechanics.catalog_headers[target]) != KIND_PART:
            continue
        candidates.setdefault(target, []).append(relation)
    if len(candidates) != 1:
        return None
    target, evidence = next(iter(candidates.items()))
    if not mechanics.capabilities(target):
        return None
    info = mechanics.info(target)
    if not info.found or info.missing or info.shape.bounds is None:
        return None
    return target, {'method': 'rebrickable_mold_reference', 'relation': 'M',
                    'ldraw_id': target, 'source_id': identifier,
                    'related_parts': evidence, 'geometry_equivalence': 'not_verified'}
