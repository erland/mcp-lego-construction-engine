"""Read-only set inventory lookup from an imported Rebrickable CSV snapshot."""
from collections import Counter, defaultdict
from contextlib import closing
import json
from re import fullmatch
import sqlite3

from .rebrickable_catalog import catalog_path, READABLE_SCHEMA_VERSIONS
from .coverage_colour_variants import add_colour_variant_evidence

MAX_ROWS = 100000
MAX_QUANTITY = 1000000
MAX_DEPTH = 20


class SetInventoryError(ValueError):
    """Safe diagnostic for missing or incomplete inventory."""


def normalize_set_number(value):
    value = value.strip()
    if not fullmatch(r'[0-9]{1,10}(?:-[1-9][0-9]{0,2})?', value):
        raise SetInventoryError('Enter a numeric LEGO set number, optionally with its variant (e.g. 60383-1)')
    return value if '-' in value else f'{value}-1'


def fetch_set_inventory(set_number, *, database=None, include_spares=False):
    """Expand latest set, minifigure and nested-set inventories with multiplicities."""
    set_number = normalize_set_number(set_number)
    quantities, metadata, versions = defaultdict(int), {}, {}
    color_quantities, colors = defaultdict(int), {}
    seen_rows = excluded = total = 0
    try:
        # mode=ro prevents accidentally creating an empty database during lookup.
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                raise SetInventoryError('Unsupported Rebrickable catalog schema; reimport CSV files')
            snapshot = json.loads(db.execute('SELECT metadata FROM snapshot').fetchone()[0])
            set_info = db.execute('SELECT name, num_parts, theme_id FROM sets WHERE set_num=?', (set_number,)).fetchone()
            if set_info is None:
                raise SetInventoryError('Set not found in local Rebrickable catalog')

            def expand(number, multiplier, ancestors):
                nonlocal seen_rows, excluded, total
                if number in ancestors or len(ancestors) >= MAX_DEPTH or multiplier > MAX_QUANTITY:
                    raise SetInventoryError('Cyclic or oversized constituent inventory')
                if snapshot.get('tracks_affected_inventories') and db.execute(
                    "SELECT 1 FROM import_affected WHERE kind='set_num' AND key=?", (number,)
                ).fetchone():
                    raise SetInventoryError(f'Incomplete constituent inventory after CSV import: {number}')
                inventory = db.execute('SELECT id, version FROM inventories WHERE set_num=? '
                                       'ORDER BY version DESC LIMIT 1', (number,)).fetchone()
                if inventory is None:
                    raise SetInventoryError(f'Missing constituent inventory: {number}')
                inv_id, version = inventory
                if snapshot.get('tracks_affected_inventories') and db.execute(
                    "SELECT 1 FROM import_affected WHERE kind='inventory_id' AND key=?", (str(inv_id),)
                ).fetchone():
                    raise SetInventoryError(f'Incomplete constituent inventory after CSV import: {number}')
                versions[number] = {'inventory_id': inv_id, 'version': version}
                found = False
                for part, color, qty, spare, name, category, category_name, color_name, rgb, trans in db.execute(
                    'SELECT i.part_num,i.color_id,i.quantity,i.is_spare,p.name,p.part_cat_id,c.name,col.name,col.rgb,col.is_trans '
                    'FROM inventory_parts i LEFT JOIN parts p ON i.part_num=p.part_num '
                    'LEFT JOIN part_categories c ON p.part_cat_id=c.id LEFT JOIN colors col ON col.id=i.color_id WHERE i.inventory_id=?', (inv_id,)
                ):
                    found = True
                    seen_rows += 1
                    total += qty * multiplier
                    if seen_rows > MAX_ROWS or total > MAX_QUANTITY:
                        raise SetInventoryError('Set inventory exceeds size limit')
                    if name is None or category_name is None:
                        raise SetInventoryError(f'Missing part metadata: {part}')
                    if spare and not include_spares:
                        excluded += qty * multiplier
                        continue
                    number_key = part.casefold()
                    quantities[number_key] += qty * multiplier
                    color_quantities[number_key, color] += qty * multiplier
                    colors[color] = {'color_id':color, 'color_name':color_name, 'rgb':rgb, 'is_trans':trans}
                    details = metadata.setdefault(number_key, {
                        'name': name, 'part_cat_id': category, 'category_name': category_name,
                        'design_ids': [], 'design_ids_by_color': {}, 'ldraw_ids': []})
                    # Element records are specific to a part AND color. Avoid
                    # introducing unrelated mold candidates from other colors.
                    color_key = str(color)
                    if color_key not in details['design_ids_by_color']:
                        design_ids = [r[0] for r in db.execute(
                            'SELECT DISTINCT design_id FROM elements WHERE part_num=? AND color_id=? '
                            'AND design_id IS NOT NULL ORDER BY design_id', (part, color))]
                        details['design_ids_by_color'][color_key] = design_ids
                        details['design_ids'] = sorted(set(details['design_ids']) | set(design_ids))
                for table, column in (('inventory_minifigs', 'fig_num'), ('inventory_sets', 'set_num')):
                    for child, qty in db.execute(f'SELECT {column},quantity FROM {table} WHERE inventory_id=?', (inv_id,)):
                        found = True
                        seen_rows += 1
                        if seen_rows > MAX_ROWS:
                            raise SetInventoryError('Set inventory exceeds size limit')
                        expand(child, multiplier * qty, (*ancestors, number))
                if not found:
                    raise SetInventoryError(f'Empty constituent inventory: {number}')

            expand(set_number, 1, ())
            add_colour_variant_evidence(db, metadata)
            add_part_relationships(db, metadata)
    except (sqlite3.Error, OSError, TypeError, json.JSONDecodeError) as exc:
        raise SetInventoryError('Local Rebrickable catalog unavailable or invalid; import CSV files first') from exc
    return {'set_number': set_number, 'set_name': set_info[0], 'catalog_num_parts': set_info[1],
            'theme_id': set_info[2], 'source': 'rebrickable', 'source_url': snapshot['source_url'],
            'catalog_imported_at': snapshot['imported_at'], 'catalog_files': snapshot['files'],
            'catalog_skipped_rows': snapshot.get('skipped_rows', 0),
            'inventory_versions': versions, 'include_minifig_parts': True, 'include_spares': include_spares,
            'excluded_spare_quantity': excluded, 'source_rows': seen_rows,
            'rows': [{'source': 'rebrickable', 'id': p, 'quantity': quantities[p]} for p in sorted(quantities)],
            'part_metadata': {p: metadata[p] for p in sorted(metadata)},
            'color_rows': [{'part_num':p, 'quantity':q, **colors[c],
                            'related_design_ids':metadata[p]['design_ids_by_color'][str(c)]}
                           for (p,c),q in sorted(color_quantities.items())]}



def add_part_relationships(db, metadata):
    # Read decoration relationships in the same immutable snapshot.
    # One scan also works with already deployed unindexed catalogs.
    for child, parent, name in db.execute(
        "SELECT r.child_part_num,r.parent_part_num,p.name FROM part_relationships r "
        "LEFT JOIN parts p ON p.part_num=r.parent_part_num WHERE r.rel_type='P' "
        "ORDER BY r.child_part_num,r.parent_part_num"
    ):
        details = metadata.get(child.casefold())
        if details is not None:
            parents = details.setdefault('print_parents', [])
            entry = {'id': parent.casefold(), 'name': name}
            if entry not in parents:
                parents.append(entry)
    # M is a direct mould relation, not an exact alias. Preserve the
    # original direction, and attach both directions to source rows.
    for child, parent, child_name, child_cat, parent_name, parent_cat in db.execute(
        "SELECT r.child_part_num,r.parent_part_num,c.name,c.part_cat_id,p.name,p.part_cat_id "
        "FROM part_relationships r LEFT JOIN parts c ON c.part_num=r.child_part_num "
        "LEFT JOIN parts p ON p.part_num=r.parent_part_num WHERE r.rel_type='M' "
        "ORDER BY r.child_part_num,r.parent_part_num"
    ):
        for source, other, name, category, direction in (
            (child,parent,parent_name,parent_cat,'child_to_parent'),
            (parent,child,child_name,child_cat,'parent_to_child'),
        ):
            details = metadata.get(source.casefold())
            if details is not None and name and category == details['part_cat_id']:
                relations = details.setdefault('mold_relations', [])
                entry = {'id': other.casefold(), 'name': name, 'part_cat_id': category,
                         'direction': direction}
                if entry not in relations:
                    relations.append(entry)

def analyze_set_coverage(mechanics, set_number, *, database=None, include_spares=False, expectations=None):
    """Use exact identity evidence first, then conservative coverage-only geometry fallbacks."""
    from .coverage import analyze_coverage
    from .coverage_support import support_summary
    from .part_references import references

    inventory = fetch_set_inventory(set_number, database=database, include_spares=include_spares)
    for metadata in inventory['part_metadata'].values():
        evidence = {d: references(mechanics, 'design', d) for d in metadata['design_ids']}
        metadata['design_ldraw_candidates'] = evidence
        metadata['ldraw_ids'] = sorted({p for candidates in evidence.values() for p in candidates})
    report = analyze_coverage(mechanics, inventory['rows'], expectations=expectations,
                             rebrickable_metadata=inventory['part_metadata'])
    # Source categories remain useful even for parts without LDraw identity.
    by_category = defaultdict(lambda: {'quantity_by_status': Counter(), 'unique_by_status': Counter()})
    for part in report['parts']:
        for row in part['inputs']:
            category = row['rebrickable_metadata']['category_name']
            counts = by_category[category]
            counts['quantity_by_status'][part['status']] += row['quantity']
            counts['unique_by_status'][part['status']] += 1
    report['rebrickable_categories'] = {
        category: {'quantity': sum(c['quantity_by_status'].values()),
                   'unique_parts': sum(c['unique_by_status'].values()),
                   **{k: dict(sorted(v.items())) for k, v in c.items()}}
        for category, c in sorted(by_category.items())}
    for counts in report['rebrickable_categories'].values():
        counts['support'] = support_summary(counts)
    report['scope'] = 'set_inventory'
    report['set_inventory'] = {k: v for k, v in inventory.items() if k not in ('rows', 'part_metadata', 'color_rows')}
    return report
