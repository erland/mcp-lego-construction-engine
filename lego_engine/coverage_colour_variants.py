"""Read-only evidence for plain minifigure lower-body colour variants."""
from re import fullmatch


def _colour_name(name, colours):
    match = fullmatch(r'hips and (.+) legs', name.casefold())
    return match[1] if match and match[1] in colours else None


def add_colour_variant_evidence(db, metadata):
    """Use only canonical colour names, equal category and shared design ID.

    The name must differ solely in the colour of the standard legs. Printed,
    short, medium, dual-moulded and other named geometries do not qualify.
    """
    relevant = {p: m for p,m in metadata.items()
                if m.get('category_name') == 'Minifig Lower Body' and m.get('design_ids')}
    if not relevant:
        return
    colours = {name.casefold() for name, in db.execute('SELECT name FROM colors')}
    for part, details in relevant.items():
        colour = _colour_name(details['name'], colours)
        if colour is None:
            continue
        evidence = []
        for sibling,name in db.execute("SELECT part_num,name FROM parts WHERE part_cat_id=? "
                                       "AND name LIKE 'Hips and % Legs' ORDER BY part_num",
                                       (details['part_cat_id'],)):
            sibling_colour = _colour_name(name,colours)
            if sibling.casefold() == part or sibling_colour is None or sibling_colour == colour:
                continue
            ids = {d for d, in db.execute('SELECT DISTINCT design_id FROM elements WHERE part_num=? '
                                          'AND design_id IS NOT NULL',(sibling,))}
            shared = sorted(set(details['design_ids']) & ids)
            if shared:
                evidence.append({'id':sibling.casefold(),'name':name,'shared_design_ids':shared,
                                 'source_colour':colour,'reference_colour':sibling_colour})
        if evidence:
            details['colour_siblings'] = evidence
