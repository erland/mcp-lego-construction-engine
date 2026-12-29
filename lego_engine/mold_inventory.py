"""Opt-in model-scoped approximate references, independently resolved on the server."""
from contextlib import closing
import json
from re import fullmatch
import sqlite3

from .rebrickable_catalog import catalog_path, READABLE_SCHEMA_VERSIONS
from .set_inventory import add_part_relationships
from .coverage import analyze_coverage
from .part_references import references, MAX_SET_IMPORT_ROWS
from .design_variants import design_variant_reference
from .print_inventory import load_parent_evidence, print_reference
from .legacy_variants import legacy_variant_reference
from .assembly_inventory import add_assembly_evidence, assembly_reference

PREFIX = 'rebrickable:'
# An earlier mould of the same element, reviewed by hand where LDraw draws only that one.
# 57515 carries another name in LDraw, so the name rules cannot reach it from 64872.
# 65452 and 65453 are the reinforced moulds of the large ball joint and its receptacle.
PREVIOUS_MOLDS = {'49151': '18352', '64872': '57515', '65452': '92910', '65453': '92911',
                  '65746': '48496'}


class CatalogUnavailableError(ValueError):
    """Local optional approximation catalog cannot be read."""


def source_id(part_id):
    return part_id[len(PREFIX):] if fullmatch(r'rebrickable:[a-z0-9][a-z0-9_-]{0,79}', part_id) else None


def _previous_mold(mechanics, identifier):
    target = PREVIOUS_MOLDS.get(identifier)
    if target is None or not mechanics.capabilities(target):
        return None
    return {'method': 'reviewed_previous_mold', 'ldraw_id': target, 'source_id': identifier,
            'geometry_equivalence': 'not_verified'}


def resolve_mold_references(mechanics, identifiers, *, database=None):
    """Direct M/P candidates or a corroborated same-part design-family geometry.

    All known design IDs are considered (no inferred Rebrickable/LDraw color
    correspondence). The entire lookup uses one read-only CSV snapshot.
    """
    ids = sorted(set(identifiers))
    if not ids:
        return {}
    if len(ids) > MAX_SET_IMPORT_ROWS or any(source_id(PREFIX + i) is None for i in ids):
        raise ValueError('Invalid or too many Rebrickable mold IDs')
    placeholders = ','.join('?' for _ in ids)
    try:
        with closing(sqlite3.connect(catalog_path(database).resolve().as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                raise CatalogUnavailableError('Unsupported local Rebrickable catalog schema')
            snapshot = json.loads(db.execute('SELECT metadata FROM snapshot').fetchone()[0])
            metadata = {}
            for part, name, category, label in db.execute(
                f'SELECT p.part_num,p.name,p.part_cat_id,c.name FROM parts p '
                f'JOIN part_categories c ON c.id=p.part_cat_id WHERE p.part_num IN ({placeholders})', ids
            ):
                metadata[part.casefold()] = {'name': name, 'part_cat_id': category,
                    'category_name': label, 'ldraw_ids': [], 'design_ids': []}
            for identifier, design in db.execute(
                f'SELECT DISTINCT part_num,design_id FROM elements WHERE part_num IN ({placeholders}) '
                'AND design_id IS NOT NULL', ids
            ):
                if identifier.casefold() in metadata:
                    metadata[identifier.casefold()]['design_ids'].append(design)
                    metadata[identifier.casefold()]['ldraw_ids'].extend(references(mechanics, 'design', design))
            for details in metadata.values():
                details['ldraw_ids'] = sorted(set(details['ldraw_ids']))
            add_part_relationships(db, metadata)
            add_assembly_evidence(db, metadata, mechanics)
            parent_evidence = load_parent_evidence(db, metadata)
    except (sqlite3.Error, OSError, TypeError, json.JSONDecodeError) as exc:
        raise CatalogUnavailableError('Local Rebrickable catalog unavailable; import CSV files first') from exc
    rows = [dict(source='rebrickable', id=i, quantity=1) for i in metadata]
    report = analyze_coverage(mechanics, rows, rebrickable_metadata=metadata)
    result = {}
    for part in report['parts']:
        for row in part['inputs']:
            identifier = row['id']
            evidence = row.get('mechanical_reference', {})
            if part['status'] != 'approximate_mold':
                evidence = assembly_reference(mechanics,identifier,metadata[identifier],evidence)
                if evidence is None:
                    continue
            result[PREFIX + identifier] = {**evidence, 'source_name': metadata[identifier]['name'],
                'catalog_imported_at': snapshot['imported_at']}
    # Use the same rule for import and create_model, which independently
    # revalidates the physical source ID against the current catalog.
    for identifier, details in metadata.items():
        key = PREFIX + identifier
        if key in result:
            continue
        evidence = (_previous_mold(mechanics, identifier)
                    or print_reference(mechanics, identifier, details, parent_evidence)
                    or legacy_variant_reference(mechanics,identifier,details)
                    or design_variant_reference(mechanics,identifier,details['design_ids']))
        if evidence:
            result[key] = {**evidence,'source_name':details['name'],
                           'catalog_imported_at':snapshot['imported_at']}
    return result
