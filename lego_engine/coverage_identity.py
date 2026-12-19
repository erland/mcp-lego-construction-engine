"""Conservative geometry-only fallbacks for Rebrickable set coverage.

Do not use these candidates for inventory import or substitute rendered parts.
Exact external/design evidence is preserved; no identity is substituted.
"""
from re import fullmatch, search, sub

from .rigid_assemblies import components

from app.library.index import KIND_PART, KIND_ALIAS, KIND_MOVED, KIND_PHYSICAL_COLOUR, KIND_OBSOLETE, kind_of


def _family_dimensions(name):
    # Corroborate a same-number native reference for common System families.
    # An equal number alone is not cross-catalog evidence.
    name = name.casefold()
    family = search(r'\b(brick|plate|tile)\b', name)
    dimensions = search(r'\b(\d+)\s*x\s*(\d+)\b', name)
    return (family[0], dimensions.groups()) if family and dimensions else None



def _named_family(name):
    """Corroborate further same-number parts using full family descriptors.

    Keep all three panel/frame dimensions and distinguishing features. Only
    normalize documented vocabulary differences; never infer a missing size,
    stud style or holder count. This is coverage evidence, not exact identity.
    """
    name = ' '.join(sub(r'[\[\](),]', ' ', name.casefold()).split())
    name = sub(r'\bwith\b', '', name)
    name = ' '.join(name.split())
    head = fullmatch(r'minifig head (?:plain )?(blocked hollow|hollow|solid) stud', name)
    if head:
        return ('minifig_head', head[1])
    panel = fullmatch(r'panel (\d+\s*x\s*\d+\s*x\s*\d+)(?: (.*))?', name)
    if panel:
        features = panel[2] or ''
        # The catalog descriptions differ in order and in whether they
        # explicitly mention "thin" for the central divider.
        features = features.replace('thin central divider', 'central divider')
        features = tuple(sorted(w for w in features.split() if w != 'and'))
        return ('panel', tuple(sub(r'\s', '', panel[1]).split('x')), features)
    frame = fullmatch(r'(door|window) frame (\d+\s*x\s*\d+\s*x\s*\d+)(?: type (\d+))?', name)
    if not frame:
        # LDraw places Frame after the dimensions.
        frame = fullmatch(r'(door|window) (\d+\s*x\s*\d+\s*x\s*\d+) frame(?: type (\d+))?', name)
    if frame:
        return ('frame', frame[1], tuple(sub(r'\s', '', frame[2]).split('x')), frame[3])
    bin_name = fullmatch(r'(?:trash can|(?:container (\d+\s*x\s*\d+) )?rubbish bin) (\d+) cover holders', name)
    if bin_name:
        return ('bin_cover_holders', bin_name[2],
                sub(r'\s', '', bin_name[1]) if bin_name[1] else None)
    return None


def _matching_named_family(source_name, target_name):
    source, target = _named_family(source_name), _named_family(target_name)
    if source is None or target is None:
        return False
    if source[0] == target[0] == 'frame':
        # A source-only type label is not an exact LDraw variant identity.
        # It can corroborate an otherwise matching same-number frame; two
        # explicit conflicting types must remain unresolved.
        return source[:-1] == target[:-1] and (
            source[-1] == target[-1] or target[-1] is None)
    if source[0] == target[0] == 'bin_cover_holders':
        return source[1] == target[1] and (source[2] is None or source[2] == target[2])
    return source == target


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
    # New named-family fallbacks require the native part itself, not a
    # moved or obsolete reference (historical numbering may be swapped).
    if (identifier == target and target_header.org_type.casefold() == 'part'
            and _matching_named_family(name, target_header.description)):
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


def _modern_colour_reference(mechanics, source_id, metadata, obsolete, canonical):
    """Only coverage; use explicit source-keyword links for plain colour siblings."""
    old_header = mechanics.catalog_headers[obsolete]
    if (kind_of(old_header) != KIND_OBSOLETE
            or not fullmatch(r'~minifig hips and legs \(obsolete\)',old_header.description.casefold())):
        return None
    if metadata.get('category_name') != 'Minifig Lower Body' or len(metadata.get('design_ids', ())) != 1:
        return None
    candidates = {}
    for sibling in metadata.get('colour_siblings', ()):
        if not set(sibling['shared_design_ids']) & set(metadata.get('design_ids', ())):
            continue
        raw = mechanics.external_ids.get(('rebrickable',sibling['id']), ())
        if not raw:
            continue
        targets = {canonical(mechanics.catalog_headers,p) for p in raw}
        if None in targets or len(targets) > 8:
            return None
        standing = []
        leaf_signatures = set()
        walker,_ = mechanics.service.walker()
        for candidate in sorted(targets):
            header = mechanics.catalog_headers[candidate]
            # Parenthesized pose label, not a mould variant. Each explicit
            # pose must contain the same physical leaves.
            if (kind_of(header) != KIND_PART or header.org_type.casefold() != 'shortcut'
                    or not fullmatch(r'minifig hips and legs \((standing|sitting)\)',header.description.casefold())):
                return None
            leaves = components(mechanics.root,walker,candidate+'.dat')
            if not leaves:
                return None
            leaf_signatures.add(tuple(sorted(name for name,_ in leaves)))
            if header.description.casefold().endswith('(standing)'):
                standing.append(candidate)
        if len(standing) != 1 or len(leaf_signatures) != 1:
            return None
        candidates.setdefault(standing[0],[]).append({**sibling,'pose_candidates':sorted(targets)})
    if len(candidates) != 1:
        return None
    candidate, siblings = next(iter(candidates.items()))
    return candidate, {'method':'plain_colour_variant_design','obsolete_ldraw_id':obsolete,
                       'ldraw_id':candidate,'source_id':source_id,'colour_siblings':siblings}



def _wheel_native_reference(mechanics, source_id, metadata, target, canonical):
    """Correct a legacy moved-number design hint only in coverage.

    Source naming has diameter x width; LDraw uses width x diameter.
    Require the directly named native variant and the distinct hole profile.
    Never override an explicit external reference or a conflicting candidate.
    """
    if metadata.get('category_name') != 'Wheels and Tyres' or source_id == target:
        return None
    headers = mechanics.catalog_headers
    if mechanics.external_ids.get(('rebrickable',source_id)) or source_id not in headers:
        return None
    raw = metadata.get('ldraw_ids', ())
    if not raw or any(p not in headers or kind_of(headers[p]) != KIND_MOVED
                      or canonical(headers,p) != target for p in raw):
        return None
    source = fullmatch(r'wheel (\d+) x (\d+) with hole (notched|round) for wheels holder pin',
                       ' '.join(metadata['name'].casefold().split()))
    if source is None or any(kind_of(headers[p]) != KIND_PART
                            or headers[p].org_type.casefold() != 'part'
                            for p in (source_id,target)):
        return None
    def profile(part):
        return fullmatch(r'wheel rim (\d+) x (\d+) with (notched|round) hole',
                         ' '.join(headers[part].description.casefold().split()))
    native, old = profile(source_id), profile(target)
    if (native and old and native.groups() == (source[2],source[1],source[3])
            and old.groups()[:2] == native.groups()[:2] and old[3] != native[3]):
        return source_id, {'method':'wheel_variant_native_corroboration',
                           'ldraw_id':source_id,'source_name':metadata['name'],
                           'legacy_ldraw_id':target,'legacy_design_candidates':list(raw)}
    return None


def fallback(mechanics, source_id, metadata, status, target, canonical):
    """Return (mechanical target, provenance), or None without changing identity."""
    if status is None and target:
        wheel = _wheel_native_reference(mechanics,source_id,metadata,target,canonical)
        if wheel:
            return wheel
        colour = _colour_target(mechanics, target, canonical)
        if colour and colour != target:
            modern = _modern_colour_reference(mechanics,source_id,metadata,colour,canonical)
            if modern:
                candidate, evidence = modern
                return candidate, {**evidence,'source_ldraw_id':target}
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
