"""Coverage reports never confuse catalog presence with complete fit."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.coverage import analyze_coverage
from lego_engine.mechanics import Mechanics


def row(identifier, quantity=1, source='ldraw', **extra):
    return dict(id=identifier, quantity=quantity, source=source, **extra)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class CoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_inventory_identity_categories_and_quantities(self):
        report = analyze_coverage(self.mechanics, [
            row('3023', 2, color=4), row('3023b', 3, color=1),
            row('86210', 4), row('no-such-part', 2), row('64567', source='bricklink'),
            row('no-such-part', 3, source='rebrickable'), row('3004', 0)])
        summary = report['summary']
        self.assertEqual(summary['unique_parts'], 5)
        self.assertEqual(summary['quantity'], 15)
        self.assertEqual(summary['support']['likely_supported_quantity_pct'], 33.33)
        self.assertEqual(summary['support']['gap_quantity'], 10)
        self.assertEqual(sum(v['quantity'] for v in summary['support']['by_support'].values()),15)
        self.assertEqual(summary['quantity_by_status']['connections_detected'], 5)
        self.assertEqual(summary['quantity_by_status']['missing_ldraw_reference'], 2)
        self.assertEqual(summary['quantity_by_status']['ambiguous_identity'], 1)
        self.assertEqual(summary['quantity_by_status']['unknown_identity'], 3)
        parts = {p['part_id']: p for p in report['parts'] if p['part_id']}
        self.assertEqual(parts['3023b']['quantity'], 5)
        self.assertIn('top_stud', parts['3023b']['connections'])
        self.assertEqual(parts['3023b']['completeness'], 'expected_families_detected')
        self.assertNotEqual(parts['86210']['category'], 'Unknown')
        self.assertIn(parts['86210']['status'], ('unsupported_category', 'no_supported_connections'))
        self.assertEqual(sum(c['quantity'] for c in report['categories'].values()), 15)

    def test_independent_expectations_are_not_completeness_claim(self):
        known = ['top_stud', 'underside_stud_socket']
        expected = {'3004': {'connections': known + ['wheel_pin_bore'], 'source': 'test expectation'}}
        report = analyze_coverage(self.mechanics, [row('3004')], expectations=expected)
        part = report['parts'][0]
        self.assertEqual(part['status'], 'partial')
        self.assertEqual(part['support_status'], 'partial')
        self.assertEqual(part['missing_expected_connections'], ['wheel_pin_bore'])
        self.assertEqual(part['expectation_source'], 'test expectation')
        expected['3004']['connections'] = known
        part = analyze_coverage(self.mechanics, [row('3004')], expectations=expected)['parts'][0]
        self.assertEqual(part['completeness'], 'expected_families_detected')
        self.assertEqual(part['status'], 'connections_detected')
        with self.assertRaises(ValueError):
            analyze_coverage(self.mechanics, [row('3004')],
                             expectations={'3004': {'connections': known, 'source': ''}})

    def test_automatic_expected_families_and_actual_hinge_gap(self):
        report = analyze_coverage(self.mechanics, [row('3937'), row('6134'), row('3004')])
        parts = {p['part_id']: p for p in report['parts']}
        for identifier in ('3937', '6134'):
            self.assertEqual(parts[identifier]['status'], 'partial')
            self.assertIn('hinge_pivot', parts[identifier]['missing_expected_connections'])
            self.assertEqual(parts[identifier]['automatic_expectations']['hinge_pivot']['kind'],
                             'part_description')
        self.assertIn('top_stud', parts['3004']['expected_connections'])
        with patch.object(self.mechanics, 'capabilities', return_value=('top_stud',)):
            part = analyze_coverage(self.mechanics, [row('3004')],
                                    expectations={'3004': {'connections': ['top_stud'], 'source': 'manual'}})['parts'][0]
        self.assertEqual(part['status'], 'partial')
        self.assertIn('underside_stud_socket', part['missing_expected_connections'])
        self.assertEqual(part['manual_expected_connections'], ['top_stud'])

    def test_catalog_mode_includes_unsupported_categories_excludes_aliases(self):
        headers = self.mechanics.catalog_headers
        subset = {p: headers[p] for p in ('3023', '3023b', '86210', '3004')}
        # Real headers and capabilities; deliberately bounded catalog for CI.
        with patch.object(self.mechanics, 'catalog_headers', subset):
            report = analyze_coverage(self.mechanics)
        self.assertEqual(report['scope'], 'canonical_ldraw_parts')
        self.assertEqual({p['part_id'] for p in report['parts']}, {'3023b', '86210', '3004'})
        self.assertEqual(report['summary']['quantity'], 3)

    def test_invalid_rows_and_empty_inventory(self):
        with self.assertRaises(ValueError):
            analyze_coverage(self.mechanics, [row('3004', -1)])
        empty = analyze_coverage(self.mechanics, [])['summary']
        self.assertEqual(empty['quantity'], 0)
        self.assertIsNone(empty['support']['likely_supported_quantity_pct'])
