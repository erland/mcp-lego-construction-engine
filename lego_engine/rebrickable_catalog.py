"""Administrative import of Rebrickable bulk CSV snapshots into local SQLite."""
import argparse
from collections import Counter
import csv
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import shutil
from tempfile import NamedTemporaryFile, mkdtemp
from threading import Lock, Thread
from time import monotonic

DOWNLOADS = 'https://rebrickable.com/downloads/'
CDN = 'https://cdn.rebrickable.com/media/downloads/'
DEFAULT_DB = '/data/rebrickable/catalog.sqlite3'
SCHEMA_VERSION = 2
READABLE_SCHEMA_VERSIONS = (1, SCHEMA_VERSION)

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
    'inventory_sets(inventory_id)', 'elements(part_num)', 'elements(element_id)', 'parts(part_cat_id)', 'sets(theme_id)',
)


class CatalogError(ValueError):
    """Invalid or unavailable catalog snapshot."""


def catalog_path(path=None):
    return Path(path if path is not None else os.environ.get('REBRICKABLE_CATALOG_PATH', DEFAULT_DB))


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _affected(db, column, value):
    if value is not None and value != '':
        db.execute('INSERT OR IGNORE INTO import_affected VALUES (?,?)', (column, str(value)))


def _reject_row(db, table, row):
    if table in ('inventory_parts', 'inventory_minifigs', 'inventory_sets'):
        try:
            _affected(db, 'inventory_id', int(row.get('inventory_id')))
        except (ValueError, TypeError):
            pass
    elif table == 'inventories':
        _affected(db, 'set_num', row.get('set_num'))


def _load_table(db, directory, table, definitions):
    path = directory / f'{table}.csv.gz'
    columns = [d.split()[:2] for d in definitions if not d.startswith('UNIQUE(')]
    names = [name for name, _ in columns]
    db.execute(f'CREATE TABLE {table} ({", ".join(definitions)})')
    issues = Counter()
    count = 0
    marks = ','.join('?' for _ in names)
    insert = f'INSERT INTO {table} ({",".join(names)}) VALUES ({marks})'

    def insert_batch(batch):
        # Fast normal path; only replay a batch if a row violates a constraint.
        db.execute('SAVEPOINT import_batch')
        try:
            db.executemany(insert, batch)
        except sqlite3.IntegrityError:
            db.execute('ROLLBACK TO import_batch')
            for values in batch:
                try:
                    db.execute(insert, values)
                except sqlite3.IntegrityError:
                    issues['constraint'] += 1
                    _reject_row(db, table, dict(zip(names, values)))
        finally:
            db.execute('RELEASE import_batch')

    with gzip.open(path, 'rt', encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or not set(names) <= set(reader.fieldnames):
            raise CatalogError(f'Missing columns in {table}')
        batch = []
        for row in reader:
            count += 1
            try:
                if None in row or any(row[n] is None for n in names):
                    raise ValueError('Malformed row')
                result = []
                for name, kind in columns:
                    value = row[name]
                    if name == 'is_spare':
                        if value not in ('True', 'False'):
                            raise ValueError('Invalid is_spare')
                        value = int(value == 'True')
                    elif kind == 'INTEGER':
                        value = None if name == 'parent_id' and not value else int(value)
                        if value is not None and not -(2**63) <= value < 2**63:
                            raise ValueError('Integer out of range')
                    elif name == 'design_id' and not value:
                        value = None
                    result.append(value)
            except (ValueError, TypeError):
                issues['malformed'] += 1
                _reject_row(db, table, row)
                continue
            batch.append(result)
            if len(batch) >= 4096:
                insert_batch(batch)
                batch.clear()
        if batch:
            insert_batch(batch)
    return {'rows': count, 'imported_rows': count - sum(issues.values()),
            'skipped_rows': sum(issues.values()), 'issues': dict(issues), 'sha256': _digest(path)}


def _prune_references(db, manifest, child, parent, fk, pk):
    predicate = f'NOT EXISTS (SELECT 1 FROM {parent} p WHERE p.{pk}={child}.{fk})'
    if child in ('inventory_parts', 'inventory_minifigs', 'inventory_sets'):
        db.execute(f"INSERT OR IGNORE INTO import_affected SELECT 'inventory_id', CAST(inventory_id AS TEXT) "
                   f"FROM {child} WHERE {predicate}")
    deleted = db.execute(f'DELETE FROM {child} WHERE {predicate}').rowcount
    if deleted:
        info = manifest[child]
        info['imported_rows'] -= deleted
        info['skipped_rows'] += deleted
        info['issues'][f'missing_{parent}'] = deleted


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
                db.execute('CREATE TABLE import_affected (kind TEXT, key TEXT, PRIMARY KEY(kind,key))')
                manifest = {table: _load_table(db, directory, table, defs)
                            for table, defs in TABLES.items()}
                for i, index in enumerate(INDEXES):
                    db.execute(f'CREATE INDEX idx_{i} ON {index}')
                # Remove orphan references in dependency order. Only affected
                # inventories are marked; unrelated sets remain usable.
                checks = (
                    ('parts', 'part_categories', 'part_cat_id', 'id'),
                    ('inventory_parts', 'inventories', 'inventory_id', 'id'),
                    ('inventory_parts', 'parts', 'part_num', 'part_num'),
                    ('inventory_parts', 'colors', 'color_id', 'id'),
                    ('inventory_minifigs', 'inventories', 'inventory_id', 'id'),
                    ('inventory_minifigs', 'minifigs', 'fig_num', 'fig_num'),
                    ('inventory_sets', 'inventories', 'inventory_id', 'id'),
                    ('inventory_sets', 'sets', 'set_num', 'set_num'),
                    ('elements', 'parts', 'part_num', 'part_num'),
                    ('elements', 'colors', 'color_id', 'id'),
                )
                for child, parent, fk, pk in checks:
                    _prune_references(db, manifest, child, parent, fk, pk)
                # A completely unusable core table is not a usable catalog.
                for table in ('parts', 'sets', 'inventories', 'inventory_parts'):
                    if not manifest[table]['imported_rows']:
                        raise CatalogError(f'No usable rows in {table}')
                skipped = sum(info['skipped_rows'] for info in manifest.values())
                metadata = {'source_url': DOWNLOADS, 'imported_at': datetime.now(timezone.utc).isoformat(),
                            'files': manifest, 'skipped_rows': skipped, 'tracks_affected_inventories': True}
                if skipped:
                    logging.getLogger(__name__).warning('Rebrickable import skipped %d rows: %s', skipped,
                        {name: info['issues'] for name, info in manifest.items() if info['skipped_rows']})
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
    """Download only official bulk files; never use the Rebrickable API."""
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



def snapshot_metadata(database=None):
    """Read only the small snapshot manifest; never create a database."""
    path = catalog_path(database)
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in READABLE_SCHEMA_VERSIONS:
                raise CatalogError('Unsupported catalog schema')
            metadata = json.loads(db.execute('SELECT metadata FROM snapshot').fetchone()[0])
            if not isinstance(metadata.get('imported_at'), str) or set(metadata.get('files', {})) != set(TABLES):
                raise CatalogError('Invalid catalog manifest')
            return metadata
    except (sqlite3.Error, OSError, TypeError, ValueError, AttributeError) as exc:
        raise CatalogError('Local catalog unavailable or invalid') from exc


def cached_source(database=None):
    """The latest completely downloaded batch, independent of import success."""
    path = catalog_path(database).parent / 'csv-current'
    return path if path.is_dir() and all((path / f'{table}.csv.gz').is_file() for table in TABLES) else None


def _download_cached(destination):
    root = destination.parent
    pointer = root / 'csv-current'
    previous = pointer.resolve() if pointer.is_symlink() else None
    directory = Path(mkdtemp(prefix='csv-batch-', dir=root))
    try:
        download_catalog(directory)
        # Publish one complete batch atomically, before validating/importing.
        link = directory.with_name(directory.name + '.link')
        link.symlink_to(directory.name, target_is_directory=True)
        try:
            os.replace(link, pointer)
        finally:
            link.unlink(missing_ok=True)
    except BaseException:
        if not pointer.is_symlink() or pointer.resolve() != directory.resolve():
            shutil.rmtree(directory, ignore_errors=True)
        raise
    if previous and previous.parent == root.resolve() and previous.name.startswith('csv-batch-'):
        shutil.rmtree(previous, ignore_errors=True)
    return pointer


def refresh_catalog(database=None, *, only_if_missing=False, cached_only=False):
    """Download and atomically import one snapshot; serialize across processes."""
    import fcntl  # Managed downloads run in the Linux container (also macOS).
    destination = catalog_path(database)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (destination.parent / 'csv.refresh.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CatalogError('Catalog refresh already running') from exc
        if only_if_missing and destination.is_file():
            return snapshot_metadata(destination)
        directory = cached_source(destination) if only_if_missing or cached_only else None
        if directory is None:
            if cached_only:
                raise CatalogError('No complete cached CSV batch; download first')
            directory = _download_cached(destination)
        return import_catalog(directory, destination)


class CatalogRefresh:
    """One bounded background refresh per server, shared by deploy and portal."""

    COOLDOWN_SECONDS = 300

    def __init__(self, database=None):
        self.database = catalog_path(database)
        self._lock = Lock()
        self._running = False
        self._error = False
        self._retry_after = 0.0

    def start(self, *, only_if_missing=False, cached_only=False):
        with self._lock:
            if only_if_missing and self.database.is_file():
                return False
            if self._running or (not cached_only and monotonic() < self._retry_after):
                return False
            self._running = True
            self._error = False
            try:
                Thread(target=self._run, args=(only_if_missing, cached_only), daemon=True,
                       name='rebrickable-refresh').start()
            except RuntimeError:
                self._running = False
                self._error = True
                self._retry_after = monotonic() + self.COOLDOWN_SECONDS
                return False
            return True

    def _run(self, only_if_missing, cached_only):
        failed = False
        try:
            refresh_catalog(self.database, only_if_missing=only_if_missing, cached_only=cached_only)
        except Exception:
            failed = True
            logging.getLogger(__name__).exception('Rebrickable catalog refresh failed')
        finally:
            with self._lock:
                self._running = False
                self._error = failed
                self._retry_after = monotonic() + self.COOLDOWN_SECONDS

    def status(self):
        with self._lock:
            return {'running': self._running, 'failed': self._error,
                    'can_refresh': not self._running and monotonic() >= self._retry_after,
                    'cached_files': cached_source(self.database) is not None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--source-dir', type=Path, help='Directory with all twelve .csv.gz files')
    source.add_argument('--cached', action='store_true', help='Reimport cached CSV files without downloading')
    source.add_argument('--download', action='store_true', help='Download official bulk CSV files once')
    parser.add_argument('--database', type=Path)
    args = parser.parse_args()
    try:
        if args.download or args.cached:
            result = refresh_catalog(args.database, cached_only=args.cached)
        else:
            result = import_catalog(args.source_dir, args.database)
    except (CatalogError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
