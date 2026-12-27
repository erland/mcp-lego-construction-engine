"""Name what the stock holds instead of a part it lacks. Nothing is substituted."""
import re

from .assembly_inventory import direct_refs
from .element_catalog import related_parts

MAX_ALTERNATIVES = 6
RELATIONS = {'M': 'mould_variant', 'A': 'alternate_part'}


def _number(model, part_id):
    """The catalog number behind a stock row, also for an approximate one."""
    return part_id.partition(':')[2] if part_id in model.mold_references else part_id


def alternatives(engine, model, part_id, color):
    """Stock rows the caller may choose in place of this part, each with why."""
    stock = engine._inventory_rules.stock(model)
    if stock is None or model.color_inventory is None:
        return []
    used = engine._inventory_rules.usage(model, model.pieces)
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
    return found[:MAX_ALTERNATIVES]
