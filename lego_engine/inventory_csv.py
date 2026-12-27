"""Rebrickable parts-list CSV (Part, Color, Quantity) as listed inventory rows."""
from collections import Counter
from contextlib import closing
import csv
from io import StringIO
import sqlite3

from .element_catalog import ldraw_color
from .part_references import MAX_SET_IMPORT_ROWS, InventoryReference
from .rebrickable_catalog import catalog_path, READABLE_SCHEMA_VERSIONS

MAX_CSV_CHARS = 200_000


def _colours(database):
    try:
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                raise ValueError('Unsupported Rebrickable catalog schema; reimport CSV files')
            return {str(i): {'color_id': i, 'color_name': name, 'is_trans': trans}
                    for i, name, trans in db.execute('SELECT id, name, is_trans FROM colors')}
    except (sqlite3.Error, OSError) as exc:
        raise ValueError('CSV colours need the local Rebrickable catalog, which is unavailable') from exc


def parse(mechanics, text, *, include_spares=False, database=None):
    """Rows to resolve, the colour behind each, and what was read."""
    reader = csv.DictReader(StringIO(text.lstrip('\ufeff').strip()))
    fields = {(name or '').strip().casefold(): name for name in reader.fieldnames or ()}
    if not {'part', 'color', 'quantity'} <= fields.keys():
        raise ValueError('CSV needs the header Part,Color,Quantity (Rebrickable colour numbers)')
    quantities, lines, spares = Counter(), 0, 0
    for number, line in enumerate(reader, 2):
        part, color, quantity = ((line.get(fields[k]) or '').strip() for k in ('part', 'color', 'quantity'))
        if not part or not color.lstrip('-').isdecimal() or not quantity.isdecimal():
            raise ValueError(f'CSV line {number} needs a part, a colour number and a quantity')
        spare = (line.get(fields.get('is spare')) or '').strip().casefold() in ('true', 't', '1', 'yes')
        if spare and not include_spares:
            spares += int(quantity)
            continue
        lines += 1
        quantities[part.casefold(), color] += int(quantity)
    if not 1 <= len(quantities) <= MAX_SET_IMPORT_ROWS:
        raise ValueError(f'CSV must hold 1 to {MAX_SET_IMPORT_ROWS} distinct part/color rows')
    colours = _colours(database)
    rows, sources = [], []
    for (part, color), quantity in quantities.items():
        entry = colours.get(color, {'color_id': int(color), 'color_name': None, 'is_trans': None})
        code, _ = ldraw_color(mechanics, entry)
        rows.append(InventoryReference(source='rebrickable', id=part, color=code, quantity=quantity))
        sources.append({'color_id': entry['color_id'], 'color_name': entry['color_name']})
    return rows, sources, {'lines': lines, 'quantity': sum(quantities.values()),
                           'spare_quantity_skipped': spares}
