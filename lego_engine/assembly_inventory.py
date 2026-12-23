"""Model-scoped references for obsolete physical-colour rigid assemblies."""
from re import fullmatch

from app.library.index import KIND_PART, KIND_PHYSICAL_COLOUR, kind_of

from .coverage_colour_variants import add_colour_variant_evidence
from .element_catalog import ldraw_color
from .part_references import references
from .rigid_assemblies import components


METHOD = 'rebrickable_colour_assembly_reference'


def add_assembly_evidence(db, metadata, mechanics):
    """Read sibling evidence and the exact named colours in the same snapshot."""
    add_colour_variant_evidence(db, metadata)
    colours = list(db.execute('SELECT name,is_trans FROM colors')) if any(
        m.get('colour_siblings') for m in metadata.values()) else []
    for details in metadata.values():
        names = {s['source_colour'] for s in details.get('colour_siblings', ())}
        if len(names) != 1:
            continue
        name = next(iter(names))
        rows = [dict(color_name=n,is_trans=t) for n,t in colours if n.casefold() == name]
        if len(rows) == 1:
            details['assembly_color'] = ldraw_color(mechanics,rows[0])[0]


def direct_refs(mechanics, identifier):
    """Only direct type-1 instances, no inline faces, no guessed colours."""
    try:
        lines = (mechanics.root/'parts'/f'{identifier}.dat').read_text(encoding='utf-8-sig').splitlines()
        geometry = [line.split(maxsplit=14) for line in lines if line.strip()
                    and line.split()[0] in ('1','2','3','4','5')]
        if not geometry or any(len(f)!=15 or f[0]!='1' or not f[1].isdecimal()
                               or not fullmatch(r'[a-z0-9][a-z0-9_-]*\.dat',f[14].casefold())
                               for f in geometry):
            return None
        return [(int(f[1]),f[14].casefold().removesuffix('.dat')) for f in geometry]
    except (OSError,UnicodeError,ValueError):
        return None


def assembly_reference(mechanics, identifier, metadata, evidence):
    """Promote only two verified rigid families from read-only coverage evidence.

    The legacy wrapper is not rendered. For the plain lower body, a colour
    sibling is valid only when both hips and legs inherit the requested
    matching physical colour. All other source colours remain unresolved.
    """
    method = evidence.get('method')
    wrapper = evidence.get('source_ldraw_id')
    target = evidence.get('ldraw_id')
    if (method not in ('physical_colour_shortcut','plain_colour_variant_design')
            or wrapper not in mechanics.catalog_headers or target not in mechanics.catalog_headers
            or kind_of(mechanics.catalog_headers[wrapper]) != KIND_PHYSICAL_COLOUR
            or kind_of(mechanics.catalog_headers[target]) != KIND_PART
            or mechanics.catalog_headers[target].org_type.casefold() != 'shortcut'):
        return None
    # Source evidence across all colours must be unambiguous. Never replace
    # a directly identified different part or a second available reference.
    raw = set(metadata['ldraw_ids']) | set(references(mechanics,'rebrickable',identifier))
    if raw != {wrapper}:
        return None
    refs = direct_refs(mechanics,target)
    walker,_ = mechanics.service.walker()
    leaves = components(mechanics.root,walker,target+'.dat')
    if not refs or not leaves or len(refs)!=len(leaves):
        return None
    if any((p not in mechanics.catalog_headers
            or mechanics.catalog_headers[p].org_type.casefold() != 'part') for _,p in refs):
        return None
    descriptions = [(c,mechanics.catalog_headers[p].description.casefold().lstrip('~'))
                    for c,p in refs]
    if method == 'physical_colour_shortcut':
        if (identifier != target or metadata.get('category_name') != 'Transportation - Land'
                or not fullmatch(r'steering stand 1 x 2 with black steering wheel',metadata['name'].casefold())
                or mechanics.catalog_headers[target].description.casefold() != 'car steering stand and wheel (complete)'
                or sorted(descriptions) != [(0,'car steering wheel'),(16,'car steering wheel stand')]):
            return None
        colour = {}
    else:
        required = metadata.get('assembly_color')
        if (required is None or metadata.get('category_name') != 'Minifig Lower Body'
                or sorted(descriptions) != [(16,'minifig hips'),(16,'minifig leg left'),
                                            (16,'minifig leg right')]):
            return None
        colour = {'required_ldraw_color':required}
    caps = mechanics.capabilities(target)
    if 'underside_stud_socket' not in caps:
        return None
    info = mechanics.info(target)
    if not info.found or info.missing or info.shape.bounds is None:
        return None
    return {**evidence,'method':METHOD,'assembly_basis':method,'source_id':identifier,
            'component_colors':[{'part_id':p,'ldraw_color':c} for c,p in refs],
            'geometry_equivalence':'not_verified',**colour}
