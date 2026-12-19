"""Administrative import of Rebrickable bulk CSV snapshots into local SQLite."""
import argparse
import csv
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory

DOWNLOADS = 'https://rebrickable.com/downloads/'
CDN = 'https://cdn.rebrickable.com/media/downloads/'
DEFAULT_DB = '/data/rebrickable/catalog.sqlite3'
SCHEMA_VERSION = 1

# Only relevant catalog fields; no image URLs or images. Keep relationships and
# themes for later analysis, not as evidence of mechanical equivalence.
TABLES = {
    'themes': ('id INTEGER PRIMARY KEY', 'name TEXT NOT NULL', 'parent_id INTEGER'),
    'colors': ('id INTEGER PRIMARY KEY', 'name TEXT NOT NULL', 'rgb TEXT NOT NULL', 'is_trans TEXT NOT NULL'),
    'part_categories': ('id INTEGER PRIMARY KEY', 'name TEXT NOT NULL'),
    'parts': ('part_num TEXT PRIMARY KEY NOT NULL COLLATE NOCASE', 'name TEXT NOT NULL',
              'part_cat_id INTEGER NOT NULL', 'part_material TEXT NOT NULL'),
    'sets': ('set_num TEXT PRIMARY KEY NOT NULL', 'name TEXT NOT NULL', 'year INTEGER NOT NULL',
             'theme_id INTEGER NOT NULL', 'num_parts INTEGER NOT NULL'),
    'minifigs': ('fig_num TEXT PRIMARY KEY NOT NULL', 'name TEXT NOT NULL', 'num_parts INTEGER NOT NULL'),
    'inventories': ('id INTEGER PRIMARY KEY', 'version INTEGER NOT NULL', 'set_num TEXT NOT NULL',
                    'UNIQUE(set_num, version)'),
    'inventory_parts': ('inventory_id INTEGER NOT NULL', 'part_num TEXT NOT NULL COLLATE NOCASE',
                        'color_id INTEGER NOT NULL', 'quantity INTEGER NOT NULL CHECK(quantity > 0)',
                        'is_spare INTEGER NOT NULL CHECK(is_spare IN (0, 1))'),
    'inventory_minifigs': ('inventory_id INTEGER NOT NULL', 'fig_num TEXT NOT NULL',
                           'quantity INTEGER NOT NULL CHECK(quantity > 0)'),
    'inventory_sets': ('inventory_id INTEGER NOT NULL', 'set_num TEXT NOT NULL',
                       'quantity INTEGER NOT NULL CHECK(quantity > 0)'),
    'elements': ('element_id TEXT NOT NULL', 'part_num TEXT NOT NULL COLLATE NOCASE',
                 'color_id INTEGER NOT NULL', 'design_id TEXT'),
    'part_relationships': ('rel_type TEXT NOT NULL', 'child_part_num TEXT NOT NULL', 'parent_part_num TEXT NOT NULL'),
}
INDEXES = (
    'inventory_parts(inventory_id)', 'inventory_minifigs(inventory_id)',
    'inventory_sets(inventory_id)', 'elements(part_num)', 'parts(part_cat_id)', 'sets(theme_id)',
)


class CatalogError(ValueError):
    """Invalid or unavailable catalog snapshot."""


def catalog_path(path=None):
    return Path(path if path is not None else os.environ.get('REBRICKABLE_CATALOG_PATH', DEFAULT_DB))


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _load_table(db, directory, table, definitions):
    path = directory / f'{table}.csv.gz'
    columns = [d.split()[:2] for d in definitions if not d.startswith('UNIQUE(')]
    names = [name for name, _ in columns]
    db.execute(f'CREATE TABLE {table} ({", ".join(definitions)})')
    with gzip.open(path, 'rt', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not set(names) <= set(reader.fieldnames):
            raise CatalogError(f'Missing columns in {table}')
        def rows():
            for row in reader:
                if None in row or any(row[n] is None for n in names):
                    raise CatalogError(f'Malformed row in {table}')
                result = []
                for name, kind in columns:
                    value = row[name]
                    if name == 'is_spare':
                        if value not in ('True', 'False'):
                            raise CatalogError('Invalid is_spare value')
                        value = int(value == 'True')
                    elif kind == 'INTEGER':
                        value = None if name == 'parent_id' and not value else int(value)
                    elif name == 'design_id' and not value:
                        value = None
                    result.append(value)
                yield result
        marks = ','.join('?' for _ in names)
        count = db.executemany(f'INSERT INTO {table} ({",".join(names)}) VALUES ({marks})', rows()).rowcount
    if not count:
        raise CatalogError(f'Empty CSV: {table}')
    return {'rows': count, 'sha256': _digest(path)}


def import_catalog(directory, destination=None):
    """Build/validate a new snapshot, then atomically replace the previous one."""
    directory, destination = Path(directory), catalog_path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, prefix='.catalog-', delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        try:
            with closing(sqlite3.connect(staged)) as db, db:
                db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
                manifest = {table: _load_table(db, directory, table, defs)
                            for table, defs in TABLES.items()}
                for i, index in enumerate(INDEXES):
                    db.execute(f'CREATE INDEX idx_{i} ON {index}')
                # Enforce the essential inventory references; lookup also rejects
                # missing constituent inventories and metadata rather than dropping rows.
                checks = (
                    ('inventory_parts', 'inventories', 'inventory_id', 'id'),
                    ('inventory_parts', 'parts', 'part_num', 'part_num'),
                    ('parts', 'part_categories', 'part_cat_id', 'id'),
                    ('inventory_minifigs', 'inventories', 'inventory_id', 'id'),
                    ('inventory_minifigs', 'minifigs', 'fig_num', 'fig_num'),
                    ('inventory_sets', 'inventories', 'inventory_id', 'id'),
                    ('inventory_sets', 'sets', 'set_num', 'set_num'),
                )
                for child, parent, fk, pk in checks:
                    if db.execute(f'SELECT 1 FROM {child} c LEFT JOIN {parent} p '
                                  f'ON c.{fk}=p.{pk} WHERE p.{pk} IS NULL LIMIT 1').fetchone():
                        raise CatalogError(f'Broken reference: {child}.{fk} -> {parent}.{pk}')
                metadata = {'source_url': DOWNLOADS, 'imported_at': datetime.now(timezone.utc).isoformat(),
                            'files': manifest}
                db.execute('CREATE TABLE snapshot (metadata TEXT NOT NULL)')
                db.execute('INSERT INTO snapshot VALUES (?)', (json.dumps(metadata, sort_keys=True),))
                if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
                    raise CatalogError('SQLite integrity check failed')
            os.replace(staged, destination)
            return metadata
        except (OSError, EOFError, UnicodeError, csv.Error, sqlite3.Error, ValueError) as exc:
            if isinstance(exc, CatalogError):
                raise
            raise CatalogError(f'Catalog import failed: {exc}') from exc
    finally:
        staged.unlink(missing_ok=True)


def download_catalog(directory):
    """Explicit admin action only; no API calls or application-startup traffic."""
    import httpx
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        for table in TABLES:
            name = f'{table}.csv.gz'
            try:
                with client.stream('GET', CDN + name, headers={'Accept-Encoding': 'identity'}) as response:
                    response.raise_for_status()
                    size = 0
                    with (Path(directory) / name).open('wb') as out:
                        for chunk in response.iter_raw():
                            size += len(chunk)
                            if size > 256 * 1024 * 1024:
                                raise CatalogError(f'Download too large: {name}')
                            out.write(chunk)
            except httpx.HTTPError as exc:
                raise CatalogError(f'Download failed: {name}') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--source-dir', type=Path, help='Directory with all twelve .csv.gz files')
    source.add_argument('--download', action='store_true', help='Download official bulk CSV files once')
    parser.add_argument('--database', type=Path)
    args = parser.parse_args()
    try:
        if args.download:
            with TemporaryDirectory() as directory:
                download_catalog(directory)
                result = import_catalog(directory, args.database)
        else:
            result = import_catalog(args.source_dir, args.database)
    except (CatalogError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
