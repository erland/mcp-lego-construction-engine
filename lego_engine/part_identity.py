"""Conservative source-specific identity lookup and non-mutating inventory import."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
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


def references(mechanics, source, identifier):
    if source == 'ldraw':
        identifier = identifier.removesuffix('.dat')
        return [identifier] if (fullmatch(r'[a-z0-9][a-z0-9_-]*', identifier)
                                and (mechanics.root / 'parts' / f'{identifier}.dat').is_file()) else []
    if source == 'design':
        return design_candidates(mechanics, identifier)
    return sorted(mechanics.external_ids.get((source, identifier), ()))


def resolve_row(engine, row, *, element_rows=None, catalog_status=None, imported_at=None):
    mechanics = engine.mechanics
    identifier = row.id.strip().casefold()
    out = {'input': row.model_dump(), 'status': 'unknown_id'}
    mapping = element_mapping()
    lookup_source = row.source
    color = row.color
    if row.source == 'element' and element_rows:
        from .element_catalog import ldraw_color
        # Identical duplicate rows are collapsed in SQL. Different physical
        # part/color/design records must be reported, not guessed.
        if len(element_rows) != 1:
            return {**out,'status':'ambiguous_id','element_candidates':element_rows}
        entry = element_rows[0]
        color_code, color_candidates = ldraw_color(mechanics,entry)
        out['element_evidence'] = {**entry,'source':'rebrickable_csv','catalog_imported_at':imported_at,
                                   'ldraw_color':color_code,'color_candidates':color_candidates}
        if color_code is None:
            return {**out,'status':'unmapped_element_color'}
        if color is not None and color != color_code:
            return {**out,'status':'color_conflict'}
        color = color_code
        identifier = entry['part_num']
        lookup_source = 'rebrickable'
        # Prefer exact source-specific keywords, because a design can also
        # name an undecorated or alternate mould. Where both sources speak,
        # intersect canonical identities; contradictory sources stay ambiguous.
        explicit = references(mechanics,'rebrickable',identifier)
        related = entry.get('related_design_ids', [])
        design_id = entry['design_id'] or (related[0] if len(related)==1 else None)
        design = references(mechanics,'design',design_id) if design_id else []
        if not explicit and not design_id and len(related)>1:
            return {**out,'status':'ambiguous_id'}
        def canon(part):
            return mechanics.canonical_part_id(part) if mechanics.native_part(part) is not None else part
        ex, de = {canon(p) for p in explicit}, {canon(p) for p in design}
        out['element_evidence'].update(rebrickable_ldraw_references=explicit,design_ldraw_references=design)
        if ex and de and not ex.intersection(de):
            return {**out,'status':'ambiguous_id','candidates':sorted(ex|de)}
        raw = sorted(ex.intersection(de) if ex and de else ex or de)
        # No guessing based on same-number Rebrickable IDs; a design ID is
        # explicit catalog evidence. Eligible missing references may opt in
        # to direct mould relations in the normal import flow below.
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
    if not (row.source == 'element' and element_rows):
        raw = references(mechanics, lookup_source, identifier)
    if not raw:
        if row.source == 'element' and element_rows:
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


def resolve_inventory(engine, rows, *, allow_mold_references=False, database=None):
    """Emit a create_model-ready payload only if all rows resolve unambiguously."""
    if not 1 <= len(rows) <= MAX_IMPORT_ROWS:
        raise ValueError(f'Provide one to {MAX_IMPORT_ROWS} inventory rows')
    from .element_catalog import lookup_elements
    inputs = [InventoryReference.model_validate(row) for row in rows]
    catalog, catalog_status, imported_at = lookup_elements(
        [r.id.strip().casefold() for r in inputs if r.source=='element'], database)
    results = [resolve_row(engine,row,element_rows=catalog.get(row.id.strip().casefold()) if row.source=='element' else None,
                           catalog_status=catalog_status,imported_at=imported_at) for row in inputs]
    if allow_mold_references:
        from .mold_inventory import PREFIX, resolve_mold_references, source_id
        def mold_source(row):
            if row['input']['source']=='rebrickable':
                return row['input']['id'].strip().casefold(),row['input']['color']
            info=row.get('element_evidence',{})
            if row['input']['source']=='element' and info.get('source')=='rebrickable_csv':
                return info['part_num'],info['ldraw_color']
            return None,None
        eligible = [(r,*mold_source(r)) for r in results if r['status'] in ('unknown_id','unresolved_element_part')]
        eligible = [(r,i,c) for r,i,c in eligible if i and source_id(PREFIX+i) is not None]
        evidence = resolve_mold_references(engine.mechanics,[i for _,i,_ in eligible],database=database)
        for row, identifier, color in eligible:
            part_id = PREFIX + identifier
            if part_id not in evidence:
                continue
            row.update(part_id=part_id, mechanical_reference=evidence[part_id])
            if color is None:
                row['status'] = 'missing_color'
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
        if row['status'] in resolved and counts[(row['part_id'],row['color'])] > 1:
            row['status'] = 'duplicate_combination'
    complete = all(r['status'] in resolved for r in results)
    return {'mapping_version':element_mapping()['version'], 'complete':complete,
            **({'element_catalog_status':catalog_status,'element_catalog_imported_at':imported_at} if catalog_status!='not_requested' else {}), 'rows':results,
            'allow_mold_references': any(r['status']=='resolved_approximate' for r in results),
            'color_inventory':([{k:r[k] for k in ('part_id','color','quantity')} for r in results]
                               if complete else None)}
