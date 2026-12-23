"""Friends mini-dolls, and the saddle on the Friends horse."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import csv_part_candidates


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class FigureSeats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def candidates(self, engine, model, revision, part, anchor, position):
        return engine.find_placements(model, revision, part, anchor_id=anchor, limit=64,
                                      placement_filter=PlacementFilter(position_ldu=position))['candidates']

    def add(self, engine, model, revision, part, anchor, position, upright=False):
        found = self.candidates(engine, model, revision, part, anchor, position)
        chosen = next(c for c in found if not upright or list(c['rotation_ldraw']) == [1, 0, 0, 0, 1, 0, 0, 0, 1])
        return engine.add_part(model, revision, chosen['placement_id'])['instance_id'], chosen

    def test_a_doll_is_built_upright_on_two_studs(self):
        for legs in ('92818', '92819', '16925'):
            with self.subTest(legs=legs):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                plate = engine.seed_part(model, 0, '3023')['instance_id']
                lower, placed = self.add(engine, model, 1, legs, plate, (0, 0, 0), upright=True)
                self.assertEqual(placed['checks']['stud_contact'], 'verified')
                torso, _ = self.add(engine, model, 2, '92456p01', lower, (0, -64, 0))
                heads = self.candidates(engine, model, 3, '92198p01', torso, (0, -110, 3.9))
                self.assertTrue(heads)
                self.assertTrue(all(c['rotation_ldraw'][4] == 1 for c in heads), 'a head is never upside down')
                head, _ = self.add(engine, model, 3, '92198p01', torso, (0, -110, 3.9), upright=True)
                self.add(engine, model, 4, '92255', head, (0, -110, .9))
                for degrees in (-90, 45, 180):
                    self.assertTrue(engine.swing_parts(model, 5, head, torso, degrees, dry_run=True)['valid'])

    def test_the_saddle_sits_on_the_horse(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        horse = engine.seed_part(model, 0, '93085p02')['instance_id']
        _, placed = self.add(engine, model, 1, '93086', horse, (0, 0, 0))
        self.assertEqual(placed['checks']['stud_contact'], 'verified')

    def test_a_printed_reference_wins_over_its_plain_mould(self):
        raw, _, ambiguous = csv_part_candidates(self.mechanics, {'part_num': '92456c01pr0005', 'design_id': '92456'})
        self.assertFalse(ambiguous)
        self.assertEqual(len(raw), 1)

    def test_legs_still_collide_with_a_part_through_them(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '3023')
        result = engine.diagnose_placement(model, 1, '92818', position_ldu=(0, 8, 0))
        self.assertFalse(result['valid'])
        self.assertIn('collision', result['reasons'])


if __name__ == '__main__':
    unittest.main()
