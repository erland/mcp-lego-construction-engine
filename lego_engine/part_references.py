"""How catalog identifiers map to LDraw part files.

The base of inventory matching: it depends on no matching method, so every
method and the coverage report can use it.
"""
from functools import lru_cache
import json
from pathlib import Path
import re
from re import fullmatch
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_IMPORT_ROWS = 256
MAX_SET_IMPORT_ROWS = 2048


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
# 32005a is the link without stoppers; its design ID 32005 names the other LDraw link.
# Parts of the same number and name are paired where related design IDs would
# otherwise leave them open. LDraw's 11153 is an alias of 61678.
REVIEWED_REBRICKABLE = {'3741': '3741a', '3742': '3742', '32123b': '32123b',
                        '11153': '61678', '4865b': '4865b', '15457': '15457', '24116': '24116',
                        '30395': '30395', '48729b': '48729b', '32005a': '2739a',
                        # The soft shock with the black piston rod its name states.
                        '89953c01': '89953p01',
                        # Likewise the hard shock with the black rod.
                        '89954c01': '89954p01',
                        # Rebrickable's 18L assembly; LDraw's 69633 is only its cylinder.
                        '69633': '67498-f1'}


def references(mechanics, source, identifier):
    if source == 'ldraw':
        identifier = identifier.removesuffix('.dat')
        return [identifier] if (fullmatch(r'[a-z0-9][a-z0-9_-]*', identifier)
                                and (mechanics.root / 'parts' / f'{identifier}.dat').is_file()) else []
    if source in ('rebrickable', 'design') and (part := REVIEWED_REBRICKABLE.get(identifier)):
        return [part] if (mechanics.root / 'parts' / f'{part}.dat').is_file() else []
    if source == 'design':
        return design_candidates(mechanics, identifier)
    return _extended(mechanics, sorted(mechanics.external_ids.get((source, identifier), ())))


def _extended(mechanics, found):
    """A shock drawn pushed together is the extended part in another state."""
    def state(part):
        match = fullmatch(r'(.+)-f[2-9]', part)
        return bool(match) and f'{match[1]}-f1' in found and mechanics.telescope(f'{match[1]}-f1') is not None
    return [part for part in found if not state(part)]


def _obsolete(mechanics, part):
    """A file LDraw keeps only for old models, such as "~Grille (Obsolete)"."""
    header = mechanics.catalog_headers.get(part)
    return header is not None and header.description.startswith('~') and header.description.endswith('(Obsolete)')


def csv_part_candidates(mechanics, entry):
    """Common exact evidence for element and set rows, without requiring build support."""
    explicit = references(mechanics, 'rebrickable', entry['part_num'])
    related = entry.get('related_design_ids', [])
    design_id = entry.get('design_id')
    design_ids = [design_id] if design_id else related
    by_design = {d:references(mechanics,'design',d) for d in design_ids if d}
    # An obsolete file of the same number is no rival to the part named explicitly.
    if explicit:
        by_design = {d:[p for p in refs if p in explicit or not _obsolete(mechanics, p)]
                     for d, refs in by_design.items()}
    design = sorted({p for refs in by_design.values() for p in refs})
    def canon(part):
        return mechanics.canonical_part_id(part) if mechanics.native_part(part) is not None else part
    ex, de = {canon(p) for p in explicit}, {canon(p) for p in design}
    evidence = {'rebrickable_ldraw_references':explicit,'design_ldraw_references':design}
    # A reviewed pairing settles it, also when the related design IDs name a sibling.
    if entry['part_num'] in REVIEWED_REBRICKABLE:
        return explicit, evidence, False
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
