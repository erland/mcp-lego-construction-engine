"""What the stock holds instead of a part it lacks.

The same part under another number or mould is used in its place and reported.
An alternate part or the parts of an assembly are only named.
"""
import re

from .assembly_inventory import direct_refs
from .element_catalog import related_parts

MAX_ALTERNATIVES = 6
RELATIONS = {'M': 'mould_variant', 'A': 'alternate_part'}
# In order of preference.
SAME_PART = ('same_number', 'mould_variant', 'approximated_by_this_geometry')


def _number(model, part_id):
    """The catalog number behind a stock row, also for an approximate one."""
    return part_id.partition(':')[2] if part_id in model.mold_references else part_id


def substitute(engine, model, part_id, color, required=1, used=None):
    """The stock part to build with and, when it is not the one asked for, why."""
    stock = engine._inventory_rules.stock(model)
    if stock is None or model.color_inventory is None:
        return part_id, None
    used = engine._inventory_rules.usage(model, model.pieces) if used is None else used
    wanted = engine._inventory_rules.stock_key(model, part_id, color)
    if stock.get(wanted, 0) - used[wanted] >= required:
        return part_id, None
    usable = [row for row in _candidates(engine, model, part_id, color, stock, used)
              if row['relation'] in SAME_PART and row['remaining'] >= required
              # A printed part approximated by its blank does not look like it.
              and not (row['relation'] == 'approximated_by_this_geometry'
                       and 'rendered_decoration' in model.mold_references[row['part_id']])]
    if not usable:
        return part_id, None
    best = min(usable, key=lambda row: SAME_PART.index(row['relation']))
    return best['part_id'], {'requested': part_id, 'used': best['part_id'], 'relation': best['relation']}


def alternatives(engine, model, part_id, color, used=None):
    """Stock rows the caller may choose in place of this part, each with why."""
    stock = engine._inventory_rules.stock(model)
    if stock is None or model.color_inventory is None:
        return []
    used = engine._inventory_rules.usage(model, model.pieces) if used is None else used
    return _candidates(engine, model, part_id, color, stock, used)[:MAX_ALTERNATIVES]


def _candidates(engine, model, part_id, color, stock, used):
    left = {key: quantity - used[key] for key, quantity in stock.items() if quantity > used[key]}
    wanted = engine.mechanics.canonical_part_id(part_id) if engine.mechanics.native_part(part_id) else part_id
    related = {}
    for neighbours in related_parts([part_id, wanted]).values():
        related.update(neighbours)
    found = []
    for (other, other_color), remaining in sorted(left.items()):
        if other_color != color or other == part_id:
            continue
        number = _number(model, other)
        reference = model.mold_references.get(other, {})
        if number in (part_id, wanted):
            relation = 'same_number'
        elif number in related:
            relation = RELATIONS[related[number]]
        elif wanted in (reference.get('ldraw_id'), *reference.get('legacy_ldraw_targets', ())):
            relation = 'approximated_by_this_geometry'
        else:
            continue
        found.append({'part_id': other, 'color': other_color, 'remaining': remaining, 'relation': relation})
    # A shortcut file such as a wheel with its tyre is several stock rows.
    components = direct_refs(engine.mechanics, wanted) if re.search(r'c[0-9]{2}$', wanted) else None
    for _, component in components or ():
        found += [{'part_id': other, 'color': other_color, 'remaining': remaining,
                   'relation': 'component_of_assembly'}
                  for (other, other_color), remaining in sorted(left.items())
                  if _number(model, other) == component]
    return found
