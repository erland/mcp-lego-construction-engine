"""Stud contacts and placement proposals on tilted and upside-down parts."""
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


def about_x(degrees):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (1, 0, 0, 0, c, -s, 0, s, c)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ObliqueContacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def check(self, angle, part, local):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        base = engine.seed_part(model, 0, '3020')['instance_id']
        index = engine._model(model).index
        frame = Pose(about_x(angle), (13.0, -40.0, 7.0))
        index.put(self.mechanics.placed(base, 0, '3020', frame))
        contacts = set()
        result = self.mechanics.check(part, frame.compose(Pose(Pose().rotation, local)), index,
                                      matched_pairs=contacts)
        return len(contacts), result[1]

    def test_tilted_and_inverted_seats_count_every_stud(self):
        for angle in (22.5, 45, 135, 180):
            for part, local, studs in (('3020', (0, -8, 0), 8), ('3023', (0, -8, 10), 2),
                                       ('3023', (0, 8, 10), 2)):
                with self.subTest(angle=angle, part=part, local=local):
                    self.assertEqual(self.check(angle, part, local), (studs, 'verified'))

    def test_tilted_seats_off_the_grid_are_not_contacts(self):
        for angle in (22.5, 135):
            for local in ((3, -8, 10), (0, -11, 10)):
                with self.subTest(angle=angle, local=local):
                    self.assertEqual(self.check(angle, '3023', local)[0], 0)
            with self.subTest(angle=angle, local='between stud rows'):
                self.assertEqual(self.check(angle, '3023', (0, -8, 0))[1], 'rejected')

    def test_search_builds_on_a_tilted_click_hinge(self):
        for angle in (112.5, 157.5):
            with self.subTest(angle=angle):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                base = engine.seed_part(model, 0, '30364')['instance_id']
                top = next(c for c in engine.find_placements(model, 1, '30365', anchor_id=base, limit=64)['candidates']
                           if tuple(c.get('hinge_angles_deg', ())) == (angle,))
                top = engine.add_part(model, 1, top['placement_id'])['instance_id']

                def studs(c):
                    return len(engine.diagnose_placement(
                        model, 2, '3023', position_ldu=c['position_ldu'],
                        rotation_ldraw=c['rotation_ldraw'])['evidence']['matched_connections'])

                found = engine.find_placements(model, 2, '3023', anchor_id=top, limit=64)['candidates']
                both = next(c for c in found if c['quarter_turns'] is None and studs(c) == 2)
                rider = engine.add_part(model, 2, both['placement_id'])['instance_id']
                self.assertTrue(engine.find_placements(model, 3, '3023', anchor_id=rider)['candidates'])


if __name__ == '__main__':
    unittest.main()
