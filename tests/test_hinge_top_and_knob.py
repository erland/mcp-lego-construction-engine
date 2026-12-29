"""The 2 x 2 hinge brick top, and knob wheels in mesh."""
from math import cos, radians, sin
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanical_collision import bodies_overlap
from lego_engine.mechanics import Mechanics

UPRIGHT = (1, 0, 0, 0, 1, 0, 0, 0, 1)
# Turns a part's own +Z along +X.
ALONG_X = (0, 0, 1, 0, 1, 0, -1, 0, 0)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class HingeTopAndKnobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_the_wide_top_turns_on_the_hinge_base(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'a', 'part_id': '3937', 'color': 0}], dry_run=False)

        def valid(degrees, lift=0):
            angle = radians(degrees)
            return engine.diagnose_placement(
                model, 1, '6134', position_ldu=[0, 10 - 10 * cos(angle) - lift, -10 * sin(angle)],
                rotation_ldraw=[1, 0, 0, 0, cos(angle), -sin(angle), 0, sin(angle), cos(angle)])['valid']

        for degrees in (0, 30, 90):
            with self.subTest(degrees=degrees):
                self.assertTrue(valid(degrees))
        self.assertFalse(valid(0, lift=4))

    def test_knob_wheels_turn_each_other_two_studs_apart(self):
        def overlap(other, position, rotation=UPRIGHT):
            return bodies_overlap(self.mechanics, self.mechanics.info('32072'), Pose(UPRIGHT, (0, 0, 0)),
                                  self.mechanics.info(other), Pose(rotation, position))

        self.assertFalse(overlap('32072', (40, 0, 0)))
        # Each stands one pitch radius off the point where their axles cross.
        half = 2 ** -.5
        turned = (0, 0, 1, half, half, 0, -half, half, 0)  # ALONG_X, rolled 45 degrees
        self.assertFalse(overlap('32072', (20, 0, 20), turned))
        # In step the knobs meet head on.
        self.assertTrue(overlap('32072', (20, 0, 20), ALONG_X))
        self.assertTrue(overlap('32072', (30, 0, 0)))
        # An ordinary gear does not run against the knobs.
        self.assertTrue(overlap('3647', (30, 0, 0)))


if __name__ == '__main__':
    unittest.main()
