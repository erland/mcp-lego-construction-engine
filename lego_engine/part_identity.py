"""Conservative source-specific identity lookup and non-mutating inventory import."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
from re import fullmatch
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_IMPORT_ROWS = 256


class InventoryReference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: Literal['ldraw', 'design', 'element', 'bricklink', 'rebrickable']
    id: Annotated[str, Field(min_length=1, max_length=80)]
    color: Annotated[int, Field(strict=True, ge=0)] | None = None
    quantity: Annotated[int, Field(strict=True, ge=0)]


@lru_cache(maxsize=1)
def element_mapping():
    return json.loads(Path(__file__).with_name('element_ids.json').read_text(encoding='utf-8'))


def design_candidates(mechanics, identifier):
    if not identifier.isascii() or not identifier.isdecimal():
        return []
    # Numeric native references follow the LDraw naming convention, but explicit
    # LEGO keywords can expose alternatives. Never strip suffixes or guess molds.
    candidates = set(mechanics.design_ids.get(identifier, ()))
    if (mechanics.root / 'parts' / f'{identifier}.dat').is_file():
        candidates.add(identifier)
    return sorted(candidates)


# Reviewed links that the LDraw headers lack. Rebrickable gives no LDraw number
# for the flower, and LDraw's plain 3741 is the obsolete file that 3741a replaced.
REVIEWED_REBRICKABLE = {'3741': '3741a', '3742': '3742'}


def references(mechanics, source, identifier):
    if source == 'ldraw':
        identifier = identifier.removesuffix('.dat')
        return [identifier] if (fullmatch(r'[a-z0-9][a-z0-9_-]*', identifier)
                                and (mechanics.root / 'parts' / f'{identifier}.dat').is_file()) else []
    if source in ('rebrickable', 'design') and (part := REVIEWED_REBRICKABLE.get(identifier)):
        return [part] if (mechanics.root / 'parts' / f'{part}.dat').is_file() else []
    if source == 'design':
        return design_candidates(mechanics, identifier)
    return sorted(mechanics.external_ids.get((source, identifier), ()))


def csv_part_candidates(mechanics, entry):
    """Common exact evidence for element and set rows, without requiring build support."""
    explicit = references(mechanics, 'rebrickable', entry['part_num'])
    related = entry.get('related_design_ids', [])
    design_id = entry.get('design_id')
    design_ids = [design_id] if design_id else related
    by_design = {d:references(mechanics,'design',d) for d in design_ids if d}
    design = sorted({p for refs in by_design.values() for p in refs})
    def canon(part):
        return mechanics.canonical_part_id(part) if mechanics.native_part(part) is not None else part
    ex, de = {canon(p) for p in explicit}, {canon(p) for p in design}
    evidence = {'rebrickable_ldraw_references':explicit,'design_ldraw_references':design}
    # Multiple physical design IDs with no explicit cross-catalog evidence
    # cannot be disambiguated solely because one happens to exist in LDraw.
    if not explicit and not design_id and len(related)>1:
        if len(de)!=1 or not all(by_design.get(d) for d in related):
            return sorted(ex|de), evidence, True
    # A printed version named explicitly is the same mould as the plain design
    # it is printed on (LDraw's <mould>p<code>), and is the more exact answer.
    if ex and de and all(any(fullmatch(re.escape(d) + 'p[0-9a-z]+', e) for d in de) for e in ex):
        return sorted(ex), evidence, False
    if ex and de and (not ex.intersection(de) or any(
            refs and not ex.intersection(canon(p) for p in refs) for refs in by_design.values())):
        return sorted(ex|de), evidence, True
    return sorted(ex.intersection(de) if ex and de else ex or de), evidence, False


def resolve_row(engine, row, *, element_rows=None, set_entry=None, catalog_status=None, imported_at=None):
    mechanics = engine.mechanics
    identifier = row.id.strip().casefold()
    out = {'input': row.model_dump(), 'status': 'unknown_id'}
    mapping = element_mapping()
    lookup_source = row.source
    color = row.color
    if set_entry is not None or (row.source == 'element' and element_rows):
        from .element_catalog import ldraw_color
        if set_entry is None and len(element_rows) != 1:
            return {**out,'status':'ambiguous_id','element_candidates':element_rows}
        entry = set_entry if set_entry is not None else element_rows[0]
        field = 'set_evidence' if set_entry is not None else 'element_evidence'
        color_code, color_candidates = ldraw_color(mechanics,entry)
        out[field] = {**entry,'source':'rebrickable_csv','catalog_imported_at':imported_at,
                      'ldraw_color':color_code,'color_candidates':color_candidates}
        if color_code is None:
            return {**out,'status':'unmapped_set_color' if set_entry is not None else 'unmapped_element_color'}
        if color is not None and color != color_code:
            return {**out,'status':'color_conflict'}
        color = color_code
        identifier = entry['part_num']
        lookup_source = 'rebrickable'
        raw, evidence, ambiguous = csv_part_candidates(mechanics, entry)
        out[field].update(evidence)
        if ambiguous:
            return {**out,'status':'ambiguous_id','candidates':raw}
    elif row.source == 'element':
        out['element_catalog_status'] = catalog_status or 'not_requested'
        entries = [item for item in mapping['entries'] if item['element_id'] == identifier]
        if not entries:
            return out
        if len(entries) != 1:
            return {**out, 'status': 'ambiguous_id', 'element_candidates': entries}
        entry = entries[0]
        identifier = entry['design_id']
        lookup_source = 'design'
        out['element_evidence'] = {'design_id':identifier, 'color':entry['ldraw_color'],
                                  'source':mapping['sources'][entry['source']],
                                  'mapping_version':mapping['version']}
        if color is not None and color != entry['ldraw_color']:
            return {**out, 'status':'color_conflict'}
        color = entry['ldraw_color']
    if set_entry is None and not (row.source == 'element' and element_rows):
        raw = references(mechanics, lookup_source, identifier)
    if not raw:
        if set_entry is not None:
            out['status'] = 'unresolved_set_part'
        elif row.source == 'element' and element_rows:
            out['status'] = 'unresolved_element_part'
        return out
    out['catalog_evidence'] = {'source':lookup_source, 'id':identifier, 'ldraw_references':raw}
    # Keep unsupported candidates in ambiguity decisions. Only collapse aliases
    # whose canonical identity is known, without silently choosing a supported mold.
    candidates = {}
    for part in raw:
        metadata = mechanics.native_part(part)
        canonical = mechanics.canonical_part_id(part) if metadata is not None else part
        candidates.setdefault(canonical, []).append(part)
    if len(candidates) != 1:
        return {**out, 'status':'ambiguous_id', 'candidates':sorted(candidates)}
    canonical = next(iter(candidates))
    if not mechanics.capabilities(canonical):
        return {**out, 'status':'unsupported_part', 'part_id':canonical}
    out['part_id'] = canonical
    if color is None:
        return {**out, 'status':'missing_color'}
    try:
        engine._validate_color(color, physical=True)
    except ValueError:
        return {**out, 'status':'invalid_color'}
    return {**out, 'status':'resolved', 'color':color, 'quantity':row.quantity}


MAX_SET_IMPORT_ROWS = 2048


def resolve_inventory(engine, rows=None, *, set_number=None, include_spares=False,
                      allow_mold_references=True, allow_partial_inventory=True, database=None):
    """Resolve inventory; return finite accepted stock and explicit exclusions."""
    if (rows is None) == (set_number is None):
        raise ValueError('Provide exactly one of rows or set_number')
    if include_spares and set_number is None:
        raise ValueError('include_spares requires set_number')
    set_info = None
    if set_number is not None:
        from .set_inventory import fetch_set_inventory
        inventory = fetch_set_inventory(set_number,database=database,include_spares=include_spares)
        entries = inventory['color_rows']
        if not 1 <= len(entries) <= MAX_SET_IMPORT_ROWS:
            raise ValueError(f'Set must contain 1 to {MAX_SET_IMPORT_ROWS} distinct part/color rows')
        imported_at = inventory['catalog_imported_at']
        catalog_status = 'not_requested'
        set_info = {k: v for k,v in inventory.items() if k not in ('rows','part_metadata','color_rows')}
        results = [resolve_row(engine,InventoryReference(source='rebrickable',id=e['part_num'],quantity=e['quantity']),
                               set_entry=e,imported_at=imported_at) for e in entries]
    else:
        if not 1 <= len(rows) <= MAX_IMPORT_ROWS:
            raise ValueError(f'Provide one to {MAX_IMPORT_ROWS} inventory rows')
        from .element_catalog import lookup_elements
        inputs = [InventoryReference.model_validate(row) for row in rows]
        catalog, catalog_status, imported_at = lookup_elements(
            [r.id.strip().casefold() for r in inputs if r.source=='element'], database)
        results = [resolve_row(engine,row,element_rows=catalog.get(row.id.strip().casefold()) if row.source=='element' else None,
                               catalog_status=catalog_status,imported_at=imported_at) for row in inputs]
    approximation_catalog_status = None
    if allow_mold_references:
        from .mold_inventory import PREFIX, resolve_mold_references, source_id, CatalogUnavailableError
        from .design_variants import METHOD as DESIGN_METHOD
        from .print_inventory import METHOD as PRINT_METHOD
        from .legacy_variants import METHOD as LEGACY_METHOD
        from .assembly_inventory import METHOD as ASSEMBLY_METHOD
        from app.library.index import KIND_PHYSICAL_COLOUR, kind_of
        def mold_source(row):
            if row.get('set_evidence'):
                info = row['set_evidence']
                return info['part_num'],info['ldraw_color']
            if row['input']['source']=='rebrickable':
                return row['input']['id'].strip().casefold(),row['input']['color']
            info=row.get('element_evidence',{})
            if row['input']['source']=='element' and info.get('source')=='rebrickable_csv':
                return info['part_num'],info['ldraw_color']
            return None,None
        def eligible_row(r):
            if r['status'] in ('unknown_id','unresolved_element_part','unresolved_set_part'):
                return True
            if r['status']=='unsupported_part' and (r.get('set_evidence') or
                    r.get('element_evidence',{}).get('source')=='rebrickable_csv'):
                header = engine.mechanics.catalog_headers.get(r.get('part_id'))
                return header is not None and kind_of(header)==KIND_PHYSICAL_COLOUR
            return (r['status']=='ambiguous_id' and len(r.get('candidates',[]))<=1
                    and bool(r.get('set_evidence') or r.get('element_evidence')))
        eligible = [(r,*mold_source(r)) for r in results if eligible_row(r)]
        eligible = [(r,i,c) for r,i,c in eligible if i and source_id(PREFIX+i) is not None]
        try:
            evidence = resolve_mold_references(engine.mechanics,[i for _,i,_ in eligible],database=database)
        except CatalogUnavailableError:
            # Offline exact lookup still works. Never silently treat a missing
            # catalog as evidence of equivalence or mix a changed snapshot.
            evidence = {}
            approximation_catalog_status = 'unavailable'
            for row,_,_ in eligible:
                info = row.get('set_evidence') or row.get('element_evidence',{})
                if info.get('source')=='rebrickable_csv':
                    row['status'] = 'catalog_changed'
        for row, identifier, color in eligible:
            part_id = PREFIX + identifier
            if part_id not in evidence:
                continue
            reference = evidence[part_id]
            if row['status']=='unsupported_part' and (
                    reference.get('method')!=ASSEMBLY_METHOD
                    or reference['source_ldraw_id']!=row.get('part_id')):
                continue
            if row['status']=='ambiguous_id':
                candidates = row.get('candidates', [])
                if not ((reference.get('method') == DESIGN_METHOD
                         and all(p == reference['ldraw_id'] for p in candidates))
                        or (reference.get('method') == PRINT_METHOD and not candidates)
                        or (reference.get('method') == LEGACY_METHOD
                            and all(p == reference['ldraw_id'] or p in reference['legacy_ldraw_targets']
                                    for p in candidates))):
                    continue
            source_evidence = row.get('set_evidence') or row.get('element_evidence',{})
            if (source_evidence.get('source')=='rebrickable_csv'
                    and source_evidence.get('catalog_imported_at') != evidence[part_id]['catalog_imported_at']):
                row['status'] = 'catalog_changed'
                continue
            row.update(part_id=part_id, mechanical_reference=evidence[part_id])
            if color is None:
                row['status'] = 'missing_color'
                continue
            if 'required_ldraw_color' in reference and color!=reference['required_ldraw_color']:
                row['status'] = 'assembly_color_conflict'
                continue
            try:
                engine._validate_color(color, physical=True)
            except ValueError:
                row['status'] = 'invalid_color'
                continue
            row.update(status='resolved_approximate', color=color, quantity=row['input']['quantity'])
    resolved = ('resolved', 'resolved_approximate')
    counts = Counter((r['part_id'],r['color']) for r in results if r['status'] in resolved)
    for row in results:
        if set_info is None and row['status'] in resolved and counts[(row['part_id'],row['color'])] > 1:
            row['status'] = 'duplicate_combination'
    complete = all(r['status'] in resolved for r in results)
    # Set rows are independent physical catalog records, not user-entered
    # duplicates. Sum proven canonical aliases per physical color. All manual
    # duplicates have already been rejected; never choose one or double count.
    accepted = [r for r in results if r['status'] in resolved]
    omitted = [r for r in results if r['status'] not in resolved]
    stock = Counter()
    for r in accepted:
        stock[r['part_id'],r['color']] += r['quantity']
    accepted_quantity = sum(stock.values())
    omitted_quantity = sum(r['input']['quantity'] for r in omitted)
    catalog_changed = any(r['status']=='catalog_changed' for r in omitted)
    # A partial result is safe only when it contains usable stock and no
    # mixed catalog snapshot. Complete retains its original literal meaning.
    partial = not complete and allow_partial_inventory and accepted_quantity > 0 and not catalog_changed
    ready = complete or partial

    def omission(r):
        source = r.get('set_evidence') or r.get('element_evidence',{})
        return {'input':r['input'], 'status':r['status'],
                **{k:source[k] for k in ('color_id','color_name','ldraw_color') if k in source},
                **({'part_id':r['part_id']} if 'part_id' in r else {})}

    return {'mapping_version':element_mapping()['version'], 'complete':complete,
            'ready_to_create':ready, 'partial_inventory':partial,
            'allow_partial_inventory':allow_partial_inventory,
            'inventory_summary':{'requested_rows':len(results), 'accepted_rows':len(accepted),
                'omitted_rows':len(omitted), 'requested_quantity':accepted_quantity+omitted_quantity,
                'accepted_quantity':accepted_quantity,'omitted_quantity':omitted_quantity},
            'omitted_rows':[omission(r) for r in omitted],
            **({'approximation_catalog_status':approximation_catalog_status} if approximation_catalog_status else {}),
            **({'set_inventory':set_info} if set_info is not None else {}),
            **({'element_catalog_status':catalog_status,'element_catalog_imported_at':imported_at} if catalog_status!='not_requested' else {}), 'rows':results,
            'allow_mold_references': any(r['status']=='resolved_approximate' for r in accepted),
            'color_inventory':([{'part_id':p,'color':c,'quantity':q} for (p,c),q in stock.items()]
                               if ready else None)}
