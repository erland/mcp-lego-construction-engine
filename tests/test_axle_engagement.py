import os
import tempfile
import unittest
from pathlib import Path

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import FrameFilter, ModelFrame
from lego_engine.placement_validation import PlacementFilter, PositionPreference

# Joiner and axle stand upright: their own Z and X turned to the model's Y.
UPRIGHT_JOINER = (1, 0, 0, 0, 0, 1, 0, -1, 0)
STOP_UP = (0, -1, 0, -1, 0, 0, 0, 0, -1)


class AxleEngagementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = tempfile.TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.cache.name))

    @classmethod
    def tearDownClass(cls):
        cls.cache.cleanup()

    def setUp(self):
        self.engine = Engine(self.mechanics)

    def diagnose(self, model, revision, part, y, rotation):
        return self.engine.diagnose_placement(model, revision, part, 0, position_ldu=[0, y, 0],
                                              rotation_ldraw=rotation)

    def add(self, model, revision, part, color, y, rotation):
        pose = self.diagnose(model, revision, part, y, rotation)
        self.assertEqual(pose['reasons'], [])
        found = self.engine.find_placements(model, revision, part, color, limit=64,
                                            placement_filter=PlacementFilter(position_ldu=(0, y, 0)))
        choice = next(c for c in found['candidates'] if tuple(c['rotation_ldraw']) == rotation)
        return self.engine.add_part(model, revision, choice['placement_id'])['revision']

    def stop_axle_through_beam(self):
        """A 3L stop axle hanging 19 LDU below a beam, as in a saved Technic build."""
        model = self.engine.create_model()['model_id']
        revision = self.engine.seed_part(model, 0, '32316', 0)['revision']
        revision = self.add(model, revision, '24316', 0, -1, STOP_UP)
        return model, revision

    def test_joiner_sits_on_the_short_end_below_a_beam(self):
        model, revision = self.stop_axle_through_beam()
        found = self.engine.find_placements(model, revision, '59443', 0, limit=64)
        heights = {round(c['position_ldu'][1]) for c in found['candidates']}
        self.assertTrue(heights & {30, 31}, (heights, found.get('rejected')))
        flush = self.diagnose(model, revision, '59443', 30, UPRIGHT_JOINER)
        self.assertEqual(flush['reasons'], [])
        self.assertEqual(flush['checks']['axle_contact'], 'verified')
        # Too little of the axle in the joiner is still no seat.
        self.assertEqual(self.diagnose(model, revision, '59443', 40, UPRIGHT_JOINER)['reasons'],
                         ['no_free_contact'])

    def test_the_rule_holds_for_other_parts_with_an_axle_hole(self):
        model, revision = self.stop_axle_through_beam()
        for part in ('6590', '3647', '32184', '6538a', '32034'):
            with self.subTest(part=part):
                found = self.engine.find_placements(model, revision, part, 0, limit=64)
                # On the end below the beam, which is 1 LDU short of a module.
                self.assertTrue([c for c in found['candidates']
                                 if c['position_ldu'][1] > 10 and c['checks']['axle_contact'] == 'verified'],
                                found.get('rejected'))

    def test_joiner_takes_a_second_axle_but_not_in_the_same_place(self):
        model, revision = self.stop_axle_through_beam()
        revision = self.add(model, revision, '59443', 0, 30, UPRIGHT_JOINER)
        joiner = self.engine._registry.get(model, revision).pieces[-1].id
        found = self.engine.find_placements(model, revision, '32062', 4, anchor_id=joiner, limit=64)
        upright = [c for c in found['candidates'] if round(c['position_ldu'][0]) == 0
                   and round(c['position_ldu'][2]) == 0 and c['position_ldu'][1] > 30]
        self.assertTrue(upright, (found['candidates'][:6], found.get('rejected')))
        # Its 40 LDU then start where the first axle ends, not inside it.
        self.assertGreaterEqual(min(c['position_ldu'][1] for c in upright) - 20, 29 - 1e-6)

    def test_search_offers_the_places_between_the_ends_of_a_long_axle(self):
        model = self.engine.create_model()['model_id']
        revision = self.engine.seed_part(model, 0, '60485', 0)['revision']  # 9L axle along X

        def places(part, limit=20):
            found = self.engine.find_placements(model, revision, part, 0, limit=limit)
            return found, {c['position_ldu'][0] for c in found['candidates']
                           if abs(c['position_ldu'][1]) < .1 and abs(c['position_ldu'][2]) < .1}

        # Every stud along it, also in the default number of results.
        self.assertLessEqual({-80, -60, -40, -20, 0, 20, 40, 60, 80}, places('3713')[1])
        # And against whatever already sits on it, off the stud grid too.
        half = min(self.engine.find_placements(model, revision, '32123b', 0, limit=64)['candidates'],
                   key=lambda c: c['position_ldu'][0])
        revision = self.engine.add_part(model, revision, half['placement_id'])['revision']
        beside = half['position_ldu'][0] + 15  # Half its 10 and half the bush's 20.
        self.assertNotIn(beside, range(-80, 81, 20))
        self.assertIn(beside, places('3713', 64)[1])

    def test_search_offers_the_asked_position_along_an_axle(self):
        model = self.engine.create_model()['model_id']
        revision = self.engine.seed_part(model, 0, '60485', 0)['revision']
        self.engine.set_model_frame(model, revision, ModelFrame(forward='-z', up='-y', right='+x'))
        revision += 1

        def positions(**options):
            found = self.engine.find_placements(model, revision, '3713', 0, **options)
            return [tuple(round(v, 1) for v in c['position_ldu']) for c in found['candidates']]

        for x in (7, -47):  # Neither a stud place nor flush against anything.
            for asked in ([x, 0, 0], [x, None, None]):
                found = positions(placement_filter=PlacementFilter(position_ldu=asked))
                self.assertTrue(found, asked)
                self.assertEqual(set(found), {(x, 0, 0)})
        self.assertEqual(positions(frame_filter=FrameFilter(position=(33, None, None)))[0], (33, 0, 0))
        self.assertEqual(positions(position_preference=PositionPreference(raw=[33, None, None]))[0], (33, 0, 0))
        # Off the axle nothing is invented.
        self.assertEqual(positions(placement_filter=PlacementFilter(position_ldu=[7, 7, 0])), [])


if __name__ == '__main__':
    unittest.main()
