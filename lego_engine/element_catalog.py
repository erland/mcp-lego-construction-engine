"""Read-only, batch element lookup and conservative LDraw colour translation."""
from collections import defaultdict
from contextlib import closing
import json
import re
import sqlite3

from .rebrickable_catalog import catalog_path, READABLE_SCHEMA_VERSIONS


def lookup_elements(identifiers, database=None):
    """One bounded lookup against one immutable published SQLite snapshot."""
    identifiers = sorted(set(identifiers))
    if not identifiers:
        return {}, 'not_requested', None
    placeholders = ','.join('?' for _ in identifiers)
    try:
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                return {}, 'unsupported_schema', None
            snapshot = json.loads(db.execute('SELECT metadata FROM snapshot').fetchone()[0])
            rows = defaultdict(list)
            for element, part, design, color_id, name, rgb, trans in db.execute(
                f'SELECT DISTINCT e.element_id,e.part_num,e.design_id,e.color_id,c.name,c.rgb,c.is_trans '
                f'FROM elements e LEFT JOIN colors c ON c.id=e.color_id '
                f'WHERE e.element_id IN ({placeholders}) ORDER BY e.element_id,e.part_num,e.color_id,e.design_id',
                identifiers):
                rows[element].append({'element_id':element,'part_num':part.casefold(),'design_id':design,
                                      'color_id':color_id,'color_name':name,'rgb':rgb,'is_trans':trans})
            # A missing design ID is not a negative match. Other elements of
            # exactly the same part and colour may supply corroborating evidence.
            for entries in rows.values():
                for entry in entries:
                    if not entry['design_id']:
                        entry['related_design_ids'] = [r[0] for r in db.execute(
                            'SELECT DISTINCT design_id FROM elements WHERE part_num=? AND color_id=? '
                            "AND design_id IS NOT NULL AND design_id<>'' ORDER BY design_id LIMIT 33",
                            (entry['part_num'], entry['color_id']))]
            return dict(rows), 'available', snapshot.get('imported_at')
    except (sqlite3.Error,OSError,TypeError,ValueError,AttributeError):
        return {}, 'unavailable', None


def related_parts(identifiers, database=None):
    """Rebrickable's own mould (M) and alternate (A) neighbours of each number."""
    identifiers = sorted(set(identifiers))
    found = {identifier: {} for identifier in identifiers}
    if not identifiers:
        return found
    try:
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                return found
            for child, parent, kind in db.execute(
                    "SELECT child_part_num,parent_part_num,rel_type FROM part_relationships WHERE rel_type IN ('A','M')"):
                for one, other in ((child.casefold(), parent.casefold()), (parent.casefold(), child.casefold())):
                    if one in found and found[one].get(other) != 'M':
                        found[one][other] = kind
    except sqlite3.Error:
        pass  # No catalog: nothing is related.
    return found


def own_design_numbers(identifiers, database=None):
    """Which Rebrickable part numbers carry a LEGO design number of that same part.

    3005 has design 3005; 3062b is mould b of design 3062.
    """
    identifiers = sorted(set(identifiers))
    if not identifiers:
        return set()
    try:
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                return set()
            return {part.casefold() for start in range(0, len(identifiers), 500)
                    for part, in db.execute(
                        'SELECT DISTINCT part_num FROM elements WHERE (part_num=design_id '
                        "OR part_num GLOB design_id || '[a-z]') AND part_num IN "
                        f'({",".join("?" for _ in identifiers[start:start+500])})',
                        identifiers[start:start+500])}
    except (sqlite3.Error, OSError):
        return set()


# Exact catalog labels, not RGB proximity or equal numeric IDs. Gray/Grey and
# hyphen/underscore are spelling differences. The pinned LDConfig.ldr comment
# for LEGOID 368 explicitly names Vibrant Yellow above Neon_Yellow.
def normalized(name):
    return ' '.join(re.sub(r'[-_]+',' ',name.casefold()).replace('grey','gray').split())


# Pearl Titanium has exactly the value of LDraw 87, Metallic_Dark_Grey.
ALIASES = {'vibrant yellow':'neon yellow', 'pearl titanium':'metallic dark gray'}


def ldraw_color(mechanics, entry):
    name = entry.get('color_name')
    trans = str(entry.get('is_trans')).casefold()
    if not name or trans not in ('true','false'):
        return None, []
    key = normalized(name)
    target = ALIASES.get(key,key)
    palette = mechanics.library.colours().all()
    matches = [c.code for c in palette if c.code not in (16,24) and normalized(c.name)==target
               and (c.alpha is not None and c.alpha<255)==(trans=='true')]
    return (matches[0] if len(matches)==1 else None), sorted(matches)
