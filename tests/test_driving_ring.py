"""The driving ring on its axle joiner, and the clutch gears beside it."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanical_collision import bodies_overlap
from lego_engine.mechanics import Mechanics

UPRIGHT = (1, 0, 0, 0, 1, 0, 0, 0, 1)
FLIPPED = (1, 0, 0, 0, -1, 0, 0, 0, -1)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DrivingRingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_the_ring_slides_on_the_joiner_either_end_first(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'a', 'part_id': '18948', 'color': 0}], dry_run=False)

        def valid(position, rotation=UPRIGHT):
            return engine.diagnose_placement(model, 1, '18947', position_ldu=position,
                                             rotation_ldraw=list(rotation))['valid']

        for height in (-10, 0, 10):
            for rotation in (UPRIGHT, FLIPPED):
                with self.subTest(height=height, rotation=rotation):
                    self.assertTrue(valid([0, 0, height], rotation))
        for position in ([0, 0, 12], [0, 0, -12], [3, 0, 0]):
            with self.subTest(position=position):
                self.assertFalse(valid(position))

    def test_the_ring_engages_a_clutch_beside_it(self):
        ring = self.mechanics.info('18947')

        def overlap(gear, height, apart, aside=0):
            return bodies_overlap(self.mechanics, ring, Pose(UPRIGHT, (0, 0, height)),
                                  self.mechanics.info(gear), Pose(UPRIGHT, (aside, 0, height + apart)))

        for gear in ('18946', '35185', '35186'):
            for apart in (30, -30, 36):
                with self.subTest(gear=gear, apart=apart):
                    self.assertFalse(overlap(gear, 0, apart))
        # Further in than the recess is deep, and off the axis, is a collision.
        self.assertTrue(overlap('18946', 0, 24))
        self.assertTrue(overlap('18946', 0, 30, aside=6))


if __name__ == '__main__':
    unittest.main()
