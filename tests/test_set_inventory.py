"""CSV catalog and offline set coverage regression tests using synthetic data."""
import csv
import gzip
import os
import sqlite3
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from shutil import copyfile
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from lego_engine.rebrickable_catalog import (TABLES, CatalogError, CatalogRefresh,
                                             import_catalog, refresh_catalog, snapshot_metadata, cached_source)
from lego_engine.set_inventory import SetInventoryError, analyze_set_coverage, fetch_set_inventory, normalize_set_number


FIXTURE = {
    'themes': [(1, 'Test theme', '')],
    'colors': [(1, 'Test color', '123456', 'False'), (2, 'Other', '654321', 'False')],
    'part_categories': [(1, 'Test parts')],
    'parts': [('alpha', 'Alpha', 1, 'Plastic'), ('beta', 'Beta', 1, 'Plastic'),
              ('unknown', 'Unknown', 1, 'Plastic'), ('3004', 'No evidence', 1, 'Plastic')],
    'sets': [('42-1', 'Root', 2025, 1, 10), ('43-1', 'Child', 2025, 1, 1)],
    'minifigs': [('fig-1', 'Fig', 2)],
    'inventories': [(1, 1, '42-1'), (2, 2, '42-1'), (3, 1, '43-1'), (4, 1, 'fig-1')],
    'inventory_parts': [(1, 'alpha', 1, 99, 'False'), (2, 'alpha', 1, 2, 'False'),
                        (2, 'alpha', 1, 1, 'True'), (2, '3004', 1, 1, 'False'),
                        (2, 'unknown', 1, 1, 'False'), (3, 'alpha', 1, 1, 'False'),
                        (4, 'beta', 1, 2, 'False'), (4, 'beta', 1, 1, 'True')],
    'inventory_minifigs': [(2, 'fig-1', 2)],
    'inventory_sets': [(2, '43-1', 2)],
    'elements': [('100', 'alpha', 1, '3023'), ('101', 'alpha', 2, '3004'),
                 ('102', 'beta', 1, '3004'), ('103', 'unknown', 1, '')],
    'part_relationships': [('M', 'unknown', 'alpha')],
}


class FixtureMixin:
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / 'catalog.sqlite3'
        self.write_fixture()
        import_catalog(self.root, self.database)

    def write_fixture(self, **overrides):
        for table, definitions in TABLES.items():
            columns = [d.split()[0] for d in definitions if not d.startswith('UNIQUE(')]
            with gzip.open(self.root / f'{table}.csv.gz', 'wt', newline='', encoding='utf-8') as stream:
                writer = csv.writer(stream)
                writer.writerow(columns)
                writer.writerows(overrides.get(table, FIXTURE[table]))

class SetInventoryTest(FixtureMixin, unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize_set_number(' 42 '), '42-1')
        self.assertEqual(normalize_set_number('42-2'), '42-2')
        for bad in ('', '../sets', '42-0', '42?x=x', '４２'):
            with self.assertRaises(SetInventoryError):
                normalize_set_number(bad)

    def test_versions_nested_quantities_spares_and_color_specific_design(self):
        inventory = fetch_set_inventory('42', database=self.database)
        self.assertEqual(inventory['inventory_versions']['42-1']['version'], 2)
        self.assertEqual(inventory['rows'], [
            {'source': 'rebrickable', 'id': p, 'quantity': q}
            for p, q in [('3004', 1), ('alpha', 4), ('beta', 4), ('unknown', 1)]])
        self.assertEqual(inventory['excluded_spare_quantity'], 3)
        self.assertEqual(inventory['part_metadata']['alpha']['design_ids'], ['3023'])
        self.assertEqual(len(inventory['catalog_files']), 12)
        with_spares = fetch_set_inventory('42', database=self.database, include_spares=True)
        self.assertEqual(sum(r['quantity'] for r in with_spares['rows']), 13)
        self.assertEqual(with_spares['excluded_spare_quantity'], 0)

    def test_missing_database_and_set(self):
        missing = self.root / 'none.sqlite3'
        with self.assertRaises(SetInventoryError):
            fetch_set_inventory('42', database=missing)
        self.assertFalse(missing.exists())
        with self.assertRaises(SetInventoryError):
            fetch_set_inventory('99', database=self.database)

    def test_failed_import_preserves_snapshot(self):
        original = self.database.read_bytes()
        (self.root / 'parts.csv.gz').unlink()
        with self.assertRaises(CatalogError):
            import_catalog(self.root, self.database)
        self.assertEqual(original, self.database.read_bytes())
        self.write_fixture(inventory_parts=[(2, 'absent', 1, 1, 'False')])
        with self.assertRaises(CatalogError):
            import_catalog(self.root, self.database)
        self.assertEqual(original, self.database.read_bytes())

    def test_partial_import_orphan_and_affected_set(self):
        self.write_fixture(inventory_minifigs=FIXTURE['inventory_minifigs'] + [(9999, 'fig-1', 1)],
                           inventory_parts=FIXTURE['inventory_parts'] + [(2, 'absent', 1, 1, 'False'),
                                                                       (3, 'alpha', 1, 'bad', 'False')])
        report = import_catalog(self.root, self.database)
        self.assertEqual(report['skipped_rows'], 3)
        self.assertEqual(report['files']['inventory_minifigs']['issues'], {'missing_inventories': 1})
        self.assertEqual(report['files']['inventory_parts']['issues'], {'malformed':1, 'missing_parts':1})
        with self.assertRaisesRegex(SetInventoryError, 'Incomplete constituent'):
            fetch_set_inventory('42', database=self.database)
        with self.assertRaisesRegex(SetInventoryError, 'Incomplete constituent'):
            fetch_set_inventory('43', database=self.database)
        # An orphan parent alone does not make an unrelated valid set unusable.
        self.write_fixture(inventory_minifigs=FIXTURE['inventory_minifigs'] + [(9999, 'fig-1', 1)])
        report = import_catalog(self.root, self.database)
        self.assertEqual(report['skipped_rows'], 1)
        result = fetch_set_inventory('42', database=self.database)
        self.assertEqual(sum(r['quantity'] for r in result['rows']), 10)
        self.assertEqual(result['catalog_skipped_rows'], 1)

    def test_constraint_replay_and_legacy_snapshot(self):
        self.write_fixture(inventory_parts=FIXTURE['inventory_parts'] + [(2, 'alpha', 1, 0, 'False')])
        report = import_catalog(self.root, self.database)
        self.assertEqual(report['files']['inventory_parts']['issues'], {'constraint':1})
        self.assertEqual(report['files']['inventory_parts']['imported_rows'], len(FIXTURE['inventory_parts']))
        with self.assertRaisesRegex(SetInventoryError, 'Incomplete constituent'):
            fetch_set_inventory('42', database=self.database)
        self.assertEqual(sum(r['quantity'] for r in fetch_set_inventory('43', database=self.database)['rows']),1)
        self.write_fixture()
        import_catalog(self.root, self.database)
        with sqlite3.connect(self.database) as db:
            db.execute('PRAGMA user_version=1')
            db.execute('DROP TABLE import_affected')
            manifest = json.loads(db.execute('SELECT metadata FROM snapshot').fetchone()[0])
            del manifest['tracks_affected_inventories']
            del manifest['skipped_rows']
            db.execute('UPDATE snapshot SET metadata=?',(json.dumps(manifest),))
        self.assertIsNotNone(snapshot_metadata(self.database))
        self.assertEqual(fetch_set_inventory('42', database=self.database)['catalog_skipped_rows'],0)

    def test_cached_batch_survives_import_failure_and_reuses_without_network(self):
        def download(directory):
            for table in TABLES:
                name = table + '.csv.gz'
                copyfile(self.root / name, Path(directory) / name)
        original = self.database.read_bytes()
        # A corrupt file is not tolerable; raw download is still retained.
        (self.root / 'parts.csv.gz').write_bytes(b'bad gzip')
        with patch('lego_engine.rebrickable_catalog.download_catalog', side_effect=download) as mock:
            with self.assertRaises(CatalogError):
                refresh_catalog(self.database)
            self.assertEqual(self.database.read_bytes(), original)
            cache = cached_source(self.database)
            self.assertIsNotNone(cache)
            self.assertEqual((cache / 'parts.csv.gz').read_bytes(), b'bad gzip')
            self.write_fixture()
            copyfile(self.root / 'parts.csv.gz', cache / 'parts.csv.gz')
            result = refresh_catalog(self.database, cached_only=True)
            self.assertEqual(result['skipped_rows'], 0)
            self.database.unlink()
            result = refresh_catalog(self.database, only_if_missing=True)
            self.assertEqual(result['skipped_rows'], 0)
            mock.assert_called_once()
        with patch('lego_engine.rebrickable_catalog.download_catalog', side_effect=CatalogError('offline')):
            with self.assertRaises(CatalogError):
                refresh_catalog(self.database)
        self.assertEqual(cached_source(self.database).resolve(), cache.resolve())
        self.assertEqual(fetch_set_inventory('42', database=self.database)['set_name'], 'Root')

    def test_deploy_reuses_existing_snapshot(self):
        controller = CatalogRefresh(self.database)
        with patch('lego_engine.rebrickable_catalog.download_catalog') as download:
            self.assertFalse(controller.start(only_if_missing=True))
            self.assertEqual(refresh_catalog(self.database, only_if_missing=True),
                             snapshot_metadata(self.database))
            download.assert_not_called()
        self.assertTrue(controller.status()['can_refresh'])

    def test_missing_snapshot_background_and_manual_refresh(self):
        destination = self.root / 'new.sqlite3'
        controller = CatalogRefresh(destination)
        started, release = Event(), Event()

        def mock_download(directory):
            started.set()
            if not release.wait(5):
                raise RuntimeError('Test timed out')
            for table in TABLES:
                name = table + '.csv.gz'
                copyfile(self.root / name, Path(directory) / name)

        with patch('lego_engine.rebrickable_catalog.download_catalog', side_effect=mock_download) as download:
            try:
                self.assertTrue(controller.start(only_if_missing=True))
                self.assertTrue(started.wait(5))
                self.assertTrue(controller.status()['running'])
                self.assertFalse(controller.start())
                self.assertIsNone(snapshot_metadata(destination))
                with self.assertRaisesRegex(CatalogError, 'already running'):
                    refresh_catalog(destination)
            finally:
                release.set()
            deadline = monotonic() + 5
            while controller.status()['running'] and monotonic() < deadline:
                sleep(.01)
            self.assertFalse(controller.status()['running'])
            self.assertFalse(controller.status()['failed'])
            self.assertFalse(controller.start())  # cooldown
            self.assertFalse(controller.start(only_if_missing=True))
            download.assert_called_once()
        self.assertEqual(snapshot_metadata(destination)['files']['sets']['rows'], 2)

    def test_manual_refresh_replaces_existing_snapshot(self):
        original = self.database.read_bytes()
        self.write_fixture(sets=[('42-1', 'Updated root', 2025, 1, 10), FIXTURE['sets'][1]])

        def mock_download(directory):
            self.assertEqual(self.database.read_bytes(), original)
            for table in TABLES:
                name = table + '.csv.gz'
                copyfile(self.root / name, Path(directory) / name)

        with patch('lego_engine.rebrickable_catalog.download_catalog', side_effect=mock_download):
            result = refresh_catalog(self.database)
        self.assertEqual(result, snapshot_metadata(self.database))
        self.assertEqual(fetch_set_inventory('42', database=self.database)['set_name'], 'Updated root')

    def test_refresh_failure_retains_previous_snapshot(self):
        original = self.database.read_bytes()
        controller = CatalogRefresh(self.database)
        with patch('lego_engine.rebrickable_catalog.download_catalog', side_effect=CatalogError('offline')):
            with self.assertLogs('lego_engine.rebrickable_catalog', level='ERROR'):
                self.assertTrue(controller.start())
                deadline = monotonic() + 5
                while controller.status()['running'] and monotonic() < deadline:
                    sleep(.01)
        self.assertFalse(controller.status()['running'])
        self.assertTrue(controller.status()['failed'])
        self.assertFalse(controller.start())
        self.assertEqual(self.database.read_bytes(), original)

    def test_cycle_and_missing_nested_inventory(self):
        self.write_fixture(inventory_sets=[(2, '42-1', 1)])
        import_catalog(self.root, self.database)
        with self.assertRaisesRegex(SetInventoryError, 'Cyclic'):
            fetch_set_inventory('42', database=self.database)
        self.write_fixture(inventories=[(1, 1, '42-1'), (2, 2, '42-1'), (3, 1, '43-1')],
                           inventory_parts=FIXTURE['inventory_parts'][:-2])
        import_catalog(self.root, self.database)
        with self.assertRaisesRegex(SetInventoryError, 'Missing constituent'):
            fetch_set_inventory('42', database=self.database)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SetCoverageTest(FixtureMixin, unittest.TestCase):
    def test_coverage_uses_design_evidence_and_preserves_unknowns(self):
        from lego_engine.mechanics import Mechanics
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        report = analyze_set_coverage(mechanics, '42', database=self.database)
        self.assertEqual(report['summary']['quantity'], 10)
        self.assertEqual(report['rebrickable_categories']['Test parts']['quantity'], 10)
        parts = {r['id']: p for p in report['parts'] for r in p['inputs']}
        self.assertEqual(parts['alpha']['part_id'], '3023b')
        self.assertEqual(parts['beta']['part_id'], '3004')
        self.assertEqual(parts['unknown']['status'], 'unknown_identity')
        if not mechanics.external_ids.get(('rebrickable', '3004')):
            self.assertEqual(parts['3004']['status'], 'unknown_identity')
        self.write_fixture(elements=FIXTURE['elements'] + [('104', 'alpha', 1, '3004')])
        import_catalog(self.root, self.database)
        report = analyze_set_coverage(mechanics, '42', database=self.database)
        parts = {r['id']: p for p in report['parts'] for r in p['inputs']}
        self.assertEqual(parts['alpha']['status'], 'ambiguous_identity')

    def test_geometry_fallbacks_preserve_source_and_reject_ambiguity(self):
        from lego_engine.mechanics import Mechanics
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        parts = [
            ('25269', 'Tile Round 1 x 1 Quarter', 1, 'Plastic'),
            ('15068', 'Brick Curved 2 x 2 x 2/3', 1, 'Plastic'),
            ('print-a', 'Printed curved brick', 1, 'Plastic'),
            ('print-b', 'Printed curved brick', 1, 'Plastic'),
            ('print-conflict', 'Printed curved brick', 1, 'Plastic'),
            ('mold', 'Mold variant', 1, 'Plastic'),
            ('steering', 'Steering assembly', 1, 'Plastic'),
            ('3665', 'Brick Sloped Inverted 45 2 x 1', 1, 'Plastic'),
        ]
        self.write_fixture(parts=parts, inventory_parts=[(2,p,1,1,'False') for p, *_ in parts
                           if p != '15068'], inventory_minifigs=[], inventory_sets=[],
                           elements=[('100','steering',1,'73081'),('101','3665',1,'3665'),
                                     ('102','3665',1,'3665b')],
                           part_relationships=[('P','print-a','15068'),('P','print-b','15068'),
                                               ('P','print-conflict','15068'),('P','print-conflict','25269'),
                                               ('M','mold','15068')])
        import_catalog(self.root, self.database)
        report = analyze_set_coverage(mechanics, '42', database=self.database)
        by_id = {r['id']: (p,r) for p in report['parts'] for r in p['inputs']}
        for identifier, target, method in [('25269','25269','same_number_corroborated'),
                                           ('print-a','15068','rebrickable_print_parent'),
                                           ('print-b','15068','rebrickable_print_parent'),
                                           ('steering','3829c01','physical_colour_shortcut')]:
            p, row = by_id[identifier]
            self.assertEqual(p['part_id'], target)
            self.assertEqual(p['status'], 'connections_detected')
            self.assertEqual(row['mechanical_reference']['method'], method)
            self.assertEqual(len(p['inputs']), 1)
        self.assertEqual(by_id['3665'][0]['status'], 'connections_detected')
        self.assertIsNone(by_id['3665'][0]['part_id'])
        self.assertEqual(by_id['3665'][1]['mechanical_reference']['method'],'mechanical_variant_consensus')
        from lego_engine.coverage_views import render_result
        from lego_engine.coverage_mcp import _parts
        from lego_engine.coverage_portal import filter_parts, csv_export
        ui = render_result(report,'test',support='all')
        self.assertIn('Gemensam verifierad kopplingsprofil',ui)
        self.assertIn('3665a, 3665b',ui)
        row = next(r for r in _parts(report,None,None) if r['id']=='3665')
        self.assertIsNone(row['part_id'])
        self.assertEqual(row['original_identity_status'],'ambiguous_identity')
        self.assertEqual(row['mechanical_reference']['ldraw_ids'],['3665a','3665b'])
        self.assertNotIn(by_id['3665'][0],filter_parts(report,support='gaps'))
        self.assertIn('mechanical_variant_consensus',csv_export([by_id['3665'][0]]))
        self.assertEqual(by_id['mold'][0]['status'], 'approximate_mold')
        self.assertEqual(by_id['mold'][1]['mechanical_reference']['relation'], 'M')
        self.assertEqual(by_id['print-conflict'][0]['status'], 'unknown_identity')
        self.assertEqual(report['summary']['quantity'], 7)
        self.assertEqual(report['summary']['geometry_proxy_quantity'], 6)

    def test_direct_mold_references_are_approximate_and_keep_inventory_identity(self):
        from lego_engine.mechanics import Mechanics
        from lego_engine.part_identity import references
        from lego_engine.coverage_views import render_result
        from lego_engine.coverage_portal import filter_parts, csv_export
        from lego_engine.coverage_mcp import _parts
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        parts = [
            ('67688','Plate Special 2 x 2 with Wheel Holder with Widened Center Pin',1,'Plastic'),
            ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('66897','Plate Special 1 x 2 with Wheel Holder Reinforced Underside',1,'Plastic'),
            ('21445','Plate Special 1 x 2 with Wheel Holder, Single Slit',1,'Plastic'),
            ('35336','Windscreen 2 x 6 x 2, Thin Top',1,'Plastic'),
            ('4176','Windscreen 2 x 6 x 2, Wide Top',1,'Plastic'),
            ('mold-conflict','Plate 2 x 2',1,'Plastic'),
            ('mold-chain','Plate 2 x 2',1,'Plastic'),
            ('mold-cross','Plate 2 x 2',2,'Plastic'),
            ('mold-explicit','Plate 2 x 2',1,'Plastic'),
            ('3023b','Plate 1 x 2',1,'Plastic'),
        ]
        ids = ['67688','66897','35336','mold-conflict','mold-chain','mold-cross','mold-explicit','3023b']
        self.write_fixture(part_categories=[(1,'Test parts'),(2,'Other parts')],parts=parts,
            inventory_parts=[(2,p,1,4 if p=='67688' else 1,'False') for p in ids],
            inventory_minifigs=[], inventory_sets=[],
            elements=[('100','mold-explicit',1,'3004'),('101','mold-explicit',1,'3023')],
            part_relationships=[('M','67688','4488'),('M','21445','66897'),
                ('M','35336','4176'),('M','mold-conflict','4488'),('M','mold-conflict','21445'),
                ('M','mold-chain','67688'),('M','mold-cross','4488'),('M','mold-explicit','4488'),
                ('M','3023b','4488')])
        import_catalog(self.root,self.database)
        report = analyze_set_coverage(mechanics,'42',database=self.database)
        by_id = {r['id']:(part,r) for part in report['parts'] for r in part['inputs']}
        for source,target,direction in [('67688','4488','child_to_parent'),
                                       ('66897','21445','parent_to_child'),
                                       ('35336','4176','child_to_parent')]:
            part,row = by_id[source]
            self.assertEqual(part['status'],'approximate_mold')
            self.assertEqual(part['support_status'],'approximate')
            self.assertEqual(part['part_id'],target)
            self.assertEqual(part['completeness'],'not_verified')
            self.assertEqual(row['mechanical_reference']['related_parts'][0]['direction'],direction)
            self.assertEqual(row['ldraw_candidates'],[])
            self.assertFalse(references(mechanics,'rebrickable',source))
        for source in ('mold-conflict','mold-chain','mold-cross'):
            self.assertEqual(by_id[source][0]['status'],'unknown_identity')
        self.assertEqual(by_id['mold-explicit'][0]['status'],'ambiguous_identity')
        self.assertNotEqual(by_id['3023b'][0]['status'],'approximate_mold')
        metrics = report['summary']['support']
        self.assertEqual(metrics['by_support']['approximate']['quantity'],6)
        self.assertEqual(len(filter_parts(report,support='approximate')),3)
        self.assertIn('67688',render_result(report,'test',support='approximate'))
        self.assertIn('Approximativ gjutvariant',render_result(report,'test',support='approximate'))
        self.assertIn('rebrickable_mold_reference',csv_export(filter_parts(report,support='approximate')))
        row = next(r for r in _parts(report,None,None,'approximate') if r['id']=='67688')
        self.assertEqual(row['quantity'],4)
        self.assertEqual(row['part_id'],'4488')
        self.assertEqual(row['original_identity_status'],'unknown_identity')

    def test_named_family_and_print_parent_references_preserve_exact_identity(self):
        from lego_engine.mechanics import Mechanics
        from lego_engine.part_identity import references
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        parts = [
            ('4865b','Panel 1 x 2 x 1 [Rounded Corners]',1,'Plastic'),
            ('93095','Panel 1 x 2 x 1 with Rounded Corners and Central Divider',1,'Plastic'),
            ('60596','Door Frame 1 x 4 x 6 Type 2',1,'Plastic'),
            ('92926','Trash Can with 4 Cover Holders',1,'Plastic'),
            ('3626c','Minifig Head [Plain] [Hollow Stud]',1,'Plastic'),
            ('print-a','Printed head',1,'Plastic'),
            ('print-b','Printed head',1,'Plastic'),
            ('print-conflict','Printed head',1,'Plastic'),
        ]
        self.write_fixture(parts=parts, inventory_parts=[(2,p,1,1,'False')
                           for p, *_ in parts if p != '3626c'],
                           inventory_minifigs=[], inventory_sets=[], elements=[],
                           part_relationships=[('P','print-a','3626c'),('P','print-b','3626c'),
                                               ('P','print-conflict','3626c'),('P','print-conflict','4865b')])
        import_catalog(self.root,self.database)
        report = analyze_set_coverage(mechanics,'42',database=self.database)
        by_id = {r['id']:(part,r) for part in report['parts'] for r in part['inputs']}
        # 4865b is a reviewed pairing, so it is the part itself and no proxy.
        self.assertEqual(by_id['4865b'][0]['part_id'],'4865b')
        self.assertNotIn('mechanical_reference',by_id['4865b'][1])
        for identifier, target in [('93095','93095'),('60596','60596'),
                                   ('92926','92926'),('print-a','3626c'),('print-b','3626c')]:
            with self.subTest(identifier=identifier):
                part,row = by_id[identifier]
                self.assertEqual(part['part_id'],target)
                self.assertEqual(part['status'],'connections_detected')
                self.assertEqual(row['mechanical_reference']['original_identity_status'],'unknown_identity')
                self.assertEqual(row['ldraw_candidates'],[])
                self.assertEqual(len(part['inputs']),1)
                self.assertFalse(references(mechanics,'rebrickable',identifier))
        self.assertEqual(by_id['print-conflict'][0]['status'],'unknown_identity')
        self.assertEqual(report['summary']['geometry_proxy_quantity'],5)
        self.assertEqual(report['summary']['quantity'],7)

    def test_wheel_native_variant_corroborates_legacy_moved_design_only(self):
        from lego_engine.mechanics import Mechanics
        from lego_engine.part_identity import references
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        self.write_fixture(part_categories=[(1,'Wheels and Tyres')],
            parts=[('6014b','Wheel 11 x 12 with Hole Notched for Wheels Holder Pin',1,'Plastic')],
            inventory_parts=[(2,'6014b',1,4,'False')],inventory_minifigs=[],inventory_sets=[],
            elements=[('100','6014b',1,'6014')],part_relationships=[])
        import_catalog(self.root,self.database)
        report = analyze_set_coverage(mechanics,'42',database=self.database)
        part = report['parts'][0]
        self.assertEqual(part['part_id'],'6014b')
        self.assertEqual(part['status'],'connections_detected')
        self.assertEqual(part['connections'],['tyre_seat','wheel_pin_bore'])
        self.assertEqual(part['inputs'][0]['ldraw_candidates'],['6014'])
        self.assertEqual(part['mechanical_reference']['method'],'wheel_variant_native_corroboration')
        self.assertEqual(part['mechanical_reference']['legacy_ldraw_id'],'6014a')
        self.assertFalse(references(mechanics,'rebrickable','6014b'))
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE parts SET name='Wheel 11 x 12 with Hole Round for Wheels Holder Pin' WHERE part_num='6014b'")
        report = analyze_set_coverage(mechanics,'42',database=self.database)
        self.assertEqual(report['parts'][0]['part_id'],'6014a')
        self.assertEqual(report['parts'][0]['status'],'partial')
        self.assertNotIn('mechanical_reference',report['parts'][0])
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE parts SET name='Wheel 11 x 12 with Hole Notched for Wheels Holder Pin' WHERE part_num='6014b'")
            db.execute("INSERT INTO elements VALUES ('101','6014b',1,'93595')")
        report = analyze_set_coverage(mechanics,'42',database=self.database)
        self.assertEqual(report['parts'][0]['status'],'ambiguous_identity')
        self.assertNotIn('mechanical_reference',report['parts'][0])

    def test_plain_lower_body_colour_reference_preserves_exact_source(self):
        from lego_engine.mechanics import Mechanics
        mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), self.root / 'cache')
        self.write_fixture(colors=[(0,'Black','000000','False'),(272,'Dark Blue','000080','False')],
            part_categories=[(1,'Minifig Lower Body')],
            parts=[('970c05','Hips and Dark Blue Legs',1,'Plastic'),
                   ('970c03','Hips and Black Legs',1,'Plastic'),
                   ('printed','Hips and Black Legs with Pattern',1,'Plastic'),
                   ('short','Hips and Black Medium Legs',1,'Plastic')],
            inventory_parts=[(2,'970c05',272,1,'False')],inventory_minifigs=[],inventory_sets=[],
            elements=[('100','970c05',272,'73200'),('101','970c03',0,'73200'),
                      ('102','printed',0,'73200'),('103','short',0,'73200')],part_relationships=[])
        import_catalog(self.root,self.database)
        report=analyze_set_coverage(mechanics,'42',database=self.database)
        part=report['parts'][0]; ref=part['mechanical_reference']
        self.assertEqual(part['part_id'],'73200b-f1')
        self.assertEqual(part['status'],'connections_detected')
        self.assertEqual(ref['method'],'plain_colour_variant_design')
        self.assertEqual(ref['obsolete_ldraw_id'],'3815c01')
        self.assertEqual([x['id'] for x in ref['colour_siblings']],['970c03'])
        self.assertEqual(ref['colour_siblings'][0]['pose_candidates'],['73200b-f1','73200b-f2'])
        self.assertEqual(part['inputs'][0]['id'],'970c05')
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE elements SET design_id='12345' WHERE part_num='970c03'")
        report=analyze_set_coverage(mechanics,'42',database=self.database)
        self.assertEqual(report['parts'][0]['part_id'],'3815c01')
        self.assertEqual(report['parts'][0]['status'],'unsupported_category')
