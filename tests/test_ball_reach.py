"""Turning a joint so that two towballs stand a link's length apart."""
from math import dist
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.swing import solve
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

UPRIGHT = [1, 0, 0, 0, 1, 0, 0, 0, 1]
TURNED = [-1, 0, 0, 0, 1, 0, 0, 0, -1]
# A towball two parts out from a tilt hinge, and one on a post in front of it.
PARTS = (('base', '41539', [0, 0, 0], UPRIGHT), ('hinge', '3937', [0, -24, 30], UPRIGHT),
         ('top', '3938', [0, -24, 30], UPRIGHT), ('arm', '3004', [0, -48, 30], UPRIGHT),
         ('ball', '14417', [0, -56, 30], UPRIGHT), ('foot', '3023', [40, -8, -70], UPRIGHT),
         *((f'post{k}', '3005', [30, -32 - 24 * k, -70], UPRIGHT) for k in range(4)),
         ('goal', '14417', [40, -112, -70], TURNED))
# The same towballs, with the arm held by two tilt hinges side by side.
TWO_HINGES = (PARTS[0],
              *((f'{ref}_{side}', part, [x, -24, 30], UPRIGHT) for side, x in (('l', -20), ('r', 20))
                for ref, part in (('hinge', '3937'), ('top', '3938'))),
              ('arm', '3010', [0, -48, 30], UPRIGHT), *PARTS[4:])


class Solve(unittest.TestCase):
    def test_two_one_or_no_angles(self):
        def angles(target, distance):
            return solve((10, 0, 0), target, (0, 0, 0), (0, 0, 1), distance)

        # The ball circles radius 10; the target sits 20 from the axis.
        found, (low, high) = angles((20, 0, 0), 500 ** .5)
        self.assertEqual(sorted(found), [-90.0, 90.0])
        self.assertEqual((low, high), (10.0, 30.0))
        self.assertEqual(angles((20, 0, 0), 30)[0], (180.0,))
        self.assertEqual(angles((20, 0, 0), 31)[0], ())
        # A target on the axis is equally far whatever the turn.
        self.assertEqual(angles((0, 0, 5), 20)[0], ())


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BallReach(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def build(self, parts=PARTS):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        ids = {}
        for revision, (ref, part, position, rotation) in enumerate(parts):
            engine.build_step(model, revision, [{'ref': ref, 'part_id': part, 'color': 0,
                                                 'position_ldu': position, 'rotation_ldraw': rotation}],
                              dry_run=False)
            ids[ref] = engine.inspect_model(model)['pieces'][-1]['instance_id']
        return engine, model, len(parts), ids

    def test_the_hinge_is_turned_until_the_link_fits(self):
        engine, model, revision, ids = self.build()

        def ball(ref):
            piece = next(p for p in engine.inspect_model(model)['pieces'] if p['instance_id'] == ids[ref])
            return Pose.from_ldraw(piece['position_ldu'], piece['rotation_ldraw']).point((0, 4, -20))

        reach = {'ball_instance_id': ids['ball'], 'target_instance_id': ids['goal'], 'distance_ldu': 100}
        found = engine.swing_parts(model, revision, ids['top'], ids['hinge'], None, reach=reach)
        self.assertEqual((found['valid'], found['applied'], found['revision']), (True, False, revision), found)
        accepted = [s['rotate_deg'] for s in found['solutions'] if s['accepted']]
        self.assertEqual(len(found['solutions']), 2, found)
        self.assertEqual(len(accepted), 1, found)

        engine.swing_parts(model, revision, ids['top'], ids['hinge'], accepted[0])
        self.assertAlmostEqual(dist(ball('ball'), ball('goal')), 100, places=3)
        links = engine.find_placements(model, revision + 1, '2739a', color=0)['candidates']
        self.assertEqual(len(links[0]['contacts']), 2, links[0])

    def test_two_joints_on_one_axis_are_solved_as_one(self):
        engine, model, revision, ids = self.build(TWO_HINGES)
        reach = {'ball_instance_id': ids['ball'], 'target_instance_id': ids['goal'], 'distance_ldu': 100}
        found = [engine.swing_parts(model, revision, ids[f'top_{side}'], ids[f'hinge_{side}'], None,
                                    reach=reach) for side in 'lr']
        angles = [[s['rotate_deg'] for s in f['solutions'] if s['accepted']] for f in found]
        self.assertEqual(angles[0], angles[1], found)
        self.assertEqual(len(angles[0]), 1, found)
        self.assertIn(ids['top_r'], found[0]['carried_instance_ids'])

        turned = engine.swing_parts(model, revision, ids['top_l'], ids['hinge_l'], angles[0][0])
        self.assertTrue(turned['applied'], turned)
        links = engine.find_placements(model, revision + 1, '2739a', color=0)['candidates']
        self.assertEqual(len(links[0]['contacts']), 2, links[0])

    def test_what_cannot_be_reached_is_named(self):
        engine, model, revision, ids = self.build()

        def ask(ball='ball', target='goal', distance=100):
            return engine.swing_parts(model, revision, ids['top'], ids['hinge'], None, reach={
                'ball_instance_id': ids[ball], 'target_instance_id': ids[target], 'distance_ldu': distance})

        far = ask(distance=300)
        self.assertEqual(far['solutions'], [])
        self.assertLess(far['reachable'][0]['max_ldu'], 300)
        self.assertEqual(ask(ball='goal')['diagnostic']['reason'], 'ball_not_carried')
        self.assertEqual(ask(target='ball')['diagnostic']['reason'], 'target_moves_too')
        self.assertEqual(ask(target='base')['diagnostic']['reason'], 'no_ball')
        with self.assertRaisesRegex(ValueError, 'not both'):
            engine.swing_parts(model, revision, ids['top'], ids['hinge'], 10, reach={
                'ball_instance_id': ids['ball'], 'target_instance_id': ids['goal'], 'distance_ldu': 100})


class BallReachMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_reach_is_part_of_swing_parts(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        base = (await seed_first(call, **ref, expected_revision=0, part_id='3024'))['instance_id']
        found = await call('find_placements', **ref, expected_revision=1, part_id='3024', anchor_id=base)
        top = (await call('add_part', **ref, expected_revision=1,
                          placement_id=found['candidates'][0]['placement_id']))['instance_id']
        answer = await call('swing_parts', **ref, expected_revision=2, instance_id=top, on_instance_id=base,
                            reach={'ball_instance_id': top, 'target_instance_id': base, 'distance_ldu': 100})
        self.assertEqual(answer['diagnostic']['reason'], 'no_ball', answer)


if __name__ == '__main__':
    unittest.main()
