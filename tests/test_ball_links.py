"""A link hung between two balls at an angle off the grid."""
from math import dist
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

UPRIGHT = [1, 0, 0, 0, 1, 0, 0, 0, 1]
TURNED = [-1, 0, 0, 0, 1, 0, 0, 0, -1]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BallLinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def two_balls(self, across):
        """Plates with a towball, raised on a base plate, balls facing each other."""
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        rows = (('41539', [0, 0, 0], UPRIGHT), ('3023', [-40, -8, -50], UPRIGHT),
                ('14417', [-40, -16, -50], TURNED), ('3023', [across, -8, 50], UPRIGHT),
                ('14417', [across, -16, 50], UPRIGHT))
        for revision, (part, position, rotation) in enumerate(rows):
            engine.build_step(model, revision, [{'ref': f'p{revision}', 'part_id': part, 'color': 0,
                                                 'position_ldu': position, 'rotation_ldraw': rotation}],
                              dry_run=False)
        return engine, model, [(-40, -12, -30), (across, -12, 30)]

    def through_both(self, candidates, balls):
        def ends(candidate):
            pose = Pose.from_ldraw(candidate['position_ldu'], candidate['rotation_ldraw'])
            return [pose.point((0, 0, 0)), pose.point((0, 0, 100))]
        return [c for c in candidates if all(min(dist(ball, end) for end in ends(c)) < .01 for ball in balls)]

    def test_a_link_is_found_between_balls_its_length_apart(self):
        # The balls are 80 and 60 LDU apart along the two grid axes: 100 in all.
        engine, model, balls = self.two_balls(40)
        for link in ('2739a', '32005'):
            with self.subTest(link=link):
                candidates = engine.find_placements(model, 5, link, color=0)['candidates']
                found = self.through_both(candidates, balls)
                self.assertTrue(found)
                # Two contacts rank above one.
                self.assertIn(candidates[0], found)
                self.assertEqual(len(found[0]['contacts']), 2)

    def test_balls_at_another_distance_take_one_end_only(self):
        engine, model, balls = self.two_balls(20)
        candidates = engine.find_placements(model, 5, '2739a', color=0, limit=64)['candidates']
        self.assertTrue(candidates)
        self.assertFalse(self.through_both(candidates, balls))


if __name__ == '__main__':
    unittest.main()
