"""The gears inside a differential and the ones that drive it."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

# Rotations that turn a part's own +Z the named way.
PLUS_Z = [1, 0, 0, 0, 1, 0, 0, 0, 1]
MINUS_Z = [1, 0, 0, 0, -1, 0, 0, 0, -1]
PLUS_Y = [1, 0, 0, 0, 0, 1, 0, -1, 0]
MINUS_Y = [1, 0, 0, 0, 0, -1, 0, 1, 0]
# Case, then where the planet gear sits and which way it faces.
CASES = (('62821', -17, PLUS_Y), ('6573', 17, MINUS_Y))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DifferentialTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def model(self, part):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'a', 'part_id': part, 'color': 0}], dry_run=False)
        return engine, model

    def valid(self, engine, model, revision, part, position, rotation):
        return engine.diagnose_placement(model, revision, part, position_ldu=position,
                                         rotation_ldraw=rotation)['valid']

    def test_both_cases_take_their_three_gears_and_an_axle(self):
        for case, height, facing in CASES:
            with self.subTest(case=case):
                engine, model = self.model(case)
                for revision, (name, position, rotation) in enumerate((
                        ('planet', [0, height, 0], facing), ('left', [0, 0, 17], MINUS_Z),
                        ('right', [0, 0, -17], PLUS_Z)), 1):
                    engine.build_step(model, revision, [{'ref': name, 'part_id': '6589', 'color': 0,
                                                         'position_ldu': position, 'rotation_ldraw': rotation}],
                                      dry_run=False)
                axles = engine.find_placements(model, 4, '32062', color=0)['candidates']
                self.assertTrue([c for c in axles if c['position_ldu'][2] != 0])

    def test_a_gear_keeps_to_its_seat_with_its_teeth_inwards(self):
        for case, height, facing in CASES:
            engine, model = self.model(case)
            for position, rotation in (([0, -height, 0], facing), ([0, 0, 14], MINUS_Z), ([0, 0, 17], PLUS_Z)):
                with self.subTest(case=case, position=position):
                    self.assertFalse(self.valid(engine, model, 1, '6589', position, rotation))

    def test_gears_drive_the_ring_gears(self):
        from app.connect import Pose
        from lego_engine.mechanical_collision import bodies_overlap

        def clear(case, gear, position, rotation):
            return not bodies_overlap(self.mechanics, self.mechanics.info(case), Pose(tuple(PLUS_Z), (0, 0, 0)),
                                      self.mechanics.info(gear), Pose(tuple(rotation), position))

        # A parallel 8 tooth gear stands one pitch radius sum away.
        for case, ring, radius in (('62821', 26, 35), ('6573', -30, 20), ('6573', 30, 30)):
            with self.subTest(case=case, ring=ring):
                self.assertTrue(clear(case, '3647', (0, radius + 10, ring), PLUS_Z))
                self.assertFalse(clear(case, '3647', (0, radius + 4, ring), PLUS_Z))
        # A bevel pinion crosses the case's axis on the side its teeth face.
        self.assertTrue(clear('62821', '32270', (0, 35, 10), MINUS_Y))
        self.assertFalse(clear('62821', '32270', (0, 30, 10), MINUS_Y))


if __name__ == '__main__':
    unittest.main()
