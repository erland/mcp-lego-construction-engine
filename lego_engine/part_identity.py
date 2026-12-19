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


def resolve_row(engine, row):
    mechanics = engine.mechanics
    identifier = row.id.strip().casefold()
    out = {'input': row.model_dump(), 'status': 'unknown_id'}
    mapping = element_mapping()
    lookup_source = row.source
    color = row.color
    if row.source == 'element':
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
    raw = references(mechanics, lookup_source, identifier)
    if not raw:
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
    results = [resolve_row(engine, InventoryReference.model_validate(row)) for row in rows]
    if allow_mold_references:
        from .mold_inventory import PREFIX, resolve_mold_references, source_id
        eligible = [r for r in results if r['status']=='unknown_id'
                    and r['input']['source']=='rebrickable'
                    and source_id(PREFIX + r['input']['id'].strip().casefold()) is not None]
        evidence = resolve_mold_references(engine.mechanics,
                    [r['input']['id'].strip().casefold() for r in eligible], database=database)
        for row in eligible:
            part_id = PREFIX + row['input']['id'].strip().casefold()
            if part_id not in evidence:
                continue
            color = row['input']['color']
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
    return {'mapping_version':element_mapping()['version'], 'complete':complete, 'rows':results,
            'allow_mold_references': any(r['status']=='resolved_approximate' for r in results),
            'color_inventory':([{k:r[k] for k in ('part_id','color','quantity')} for r in results]
                               if complete else None)}
