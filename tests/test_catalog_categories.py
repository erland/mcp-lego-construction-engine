"""Category admission reuses existing contacts and collision verification."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.coverage import analyze_coverage
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class CatalogCategoriesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_existing_contacts_enable_real_placements(self):
        # A reference-set part and another member of every category.
        cases = (
            ('59900', 'Cone', '3024', True),
            ('272', 'Cone', '3022', True),
            ('2654a', 'Dish', '3022', False),
            ('3960', 'Dish', '3024', True),
            ('15332', 'Fence', '3023', True),
            ('19121', 'Fence', '3023', True),
            ('30248', 'Plane', '3022', False),
            ('11295', 'Plane', '3022', True),
            ('70880', 'Rock', '3024', False),
            ('11127', 'Rock', '3024', True),
            ('6239p03', 'Tail', '3022', True),
            ('2340', 'Tail', '3023', True),
        )
        m = self.mechanics
        for part, category, plate, moving in cases:
            with self.subTest(part=part):
                self.assertEqual(m.catalog_part(part).category, category)
                self.assertIn('underside_stud_socket' if moving else 'top_stud',
                              m.capabilities(part))
                engine = Engine(m)
                model = engine.create_model(allowed_parts=[part, plate])['model_id']
                base, addition = (plate, part) if moving else (part, plate)
                anchor = engine.seed_part(model, 0, base)['instance_id']
                choices = engine.find_placements(model, 1, addition, anchor_id=anchor)
                self.assertTrue(choices['candidates'], choices['rejected'])
                choice = choices['candidates'][0]
                self.assertEqual(choice['checks']['stud_contact'], 'verified')
                self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
                self.assertFalse(engine.diagnose_placement(
                    model, 1, addition, position_ldu=(1000, 1000, 1000))['valid'])
                engine.add_part(model, 1, choice['placement_id'])
                self.assertFalse(engine.diagnose_placement(
                    model, 2, addition, position_ldu=choice['position_ldu'],
                    rotation_ldraw=choice['rotation_ldraw'])['valid'])
        report = analyze_coverage(m, [dict(source='ldraw', id=p, quantity=1)
                                     for p, _, _, _ in cases[::2]])
        self.assertEqual(report['summary']['support']['by_support']['likely_supported']['quantity'], 6)

    def test_admission_does_not_invent_contacts(self):
        m = self.mechanics
        self.assertEqual(m.catalog_part('10178').category, 'Rock')
        self.assertFalse(m.capabilities('10178'))
        report = analyze_coverage(m, [dict(source='ldraw', id='10178', quantity=1)])
        self.assertEqual(report['parts'][0]['status'], 'no_supported_connections')
        with self.assertRaisesRegex(ValueError, 'Unsupported parts'):
            Engine(m).create_model(allowed_parts=['10178'])
        # Unrelated unsupported categories remain outside the scope.
        self.assertIsNone(m.catalog_part('86210'))
        self.assertIsNone(m.catalog_part('2421'))
