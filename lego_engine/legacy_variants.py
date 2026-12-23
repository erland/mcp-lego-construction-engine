"""Conservative model-scoped correction of legacy design-number hints."""
from re import fullmatch, sub

from app.library.index import KIND_ALIAS, KIND_MOVED, KIND_PART, kind_of

from .part_references import references


METHOD = 'rebrickable_legacy_variant_reference'


def variant_profile(name):
    """Recognize only explicit, distinguishing descriptors in known families.

    Return family/dimensions, variant, clip count, and explicit thickness.
    The two catalog vocabularies differ for hollow studs and C/O clips.
    """
    name = ' '.join(sub(r'[\[\](),]', ' ', name.casefold()).split())
    name = ' '.join(sub(r'\b(?:with|plain|special)\b', '', name).split())
    head = fullmatch(r'minifig head (solid|hollow|blocked hollow|blocked open) stud', name)
    if head:
        profile = head[1].replace('blocked open', 'blocked hollow')
        return ('head', (), profile, None, None)
    panel = fullmatch(r'panel (\d+) x (\d+) x (\d+) rounded corners (thin|thick) wall', name)
    if panel:
        return ('panel', panel.groups()[:3], panel[4], None, None)
    clips = fullmatch(r'plate (\d+) x (\d+) (?:(2) )?clips horizontal (?:(thick|thin) )?(?:open )?([cou])[- ]clips', name)
    if clips:
        return ('horizontal_plate_clips', clips.groups()[:2],
                'c' if clips[5] == 'o' else clips[5], clips[3], clips[4])
    return None


def _matches(source, native):
    return (source is not None and native is not None and source[:3] == native[:3]
            and all(a is None or b is None or a == b for a,b in zip(source[3:],native[3:])))


def _native_profile(mechanics, identifier):
    header = mechanics.catalog_headers.get(identifier)
    if (header is None or kind_of(header) != KIND_PART
            or header.org_type.casefold() != 'part'
            or mechanics.native_part(identifier) is None):
        return None
    return variant_profile(header.description)


def legacy_variant_reference(mechanics, identifier, metadata):
    """Prefer a corroborated directly named native variant over legacy hints.

    Every contradictory available design reference must be an LDraw alias
    or moved part, and its target independently corroborated by a direct
    same-category M relation with a different explicit variant descriptor.
    Never choose between conflicting direct native designs or override
    explicit Rebrickable cross-references.
    """
    native = _native_profile(mechanics, identifier)
    source = variant_profile(metadata['name'])
    if not _matches(source,native) or references(mechanics,'rebrickable',identifier):
        return None
    ids = sorted(set(d for d in metadata.get('design_ids', ()) if d))
    if not 1 <= len(ids) <= 64:
        return None
    by_design = {d:references(mechanics,'design',d) for d in ids}
    conflicts = {}
    relations = metadata.get('mold_relations', ())
    for raw in sorted({p for parts in by_design.values() for p in parts}):
        if mechanics.native_part(raw) is None:
            return None
        target = mechanics.canonical_part_id(raw)
        if target == identifier:
            continue
        if kind_of(mechanics.catalog_headers[raw]) not in {KIND_ALIAS,KIND_MOVED}:
            return None
        alternative = _native_profile(mechanics,target)
        if (alternative is None or alternative[:2] != native[:2]
                or alternative[2] == native[2]
                or alternative[3] != native[3]):
            return None
        matches = [r for r in relations if r['id'] in (raw,target)
                   and r['part_cat_id'] == metadata['part_cat_id']
                   and _matches(variant_profile(r['name']),alternative)]
        if not matches:
            return None
        conflicts[raw] = {'ldraw_id':target,'description':mechanics.catalog_headers[target].description,
                          'mold_relations':matches}
    if not conflicts or not mechanics.capabilities(identifier):
        return None
    info = mechanics.info(identifier)
    if not info.found or info.missing or info.shape.bounds is None:
        return None
    return {'method':METHOD,'source_id':identifier,'ldraw_id':identifier,
            'source_profile':{'family':source[0], 'dimensions':list(source[1]),
                              'variant':source[2], 'clip_count':source[3], 'thickness':source[4]},
            'native_description':mechanics.catalog_headers[identifier].description,
            'design_ldraw_references':by_design,'legacy_references':conflicts,
            'legacy_ldraw_targets':sorted({x['ldraw_id'] for x in conflicts.values()}),
            'geometry_equivalence':'not_verified'}
