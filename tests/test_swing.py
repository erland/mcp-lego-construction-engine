"""Swinging separate parts about hinges, clips, turntables and single studs."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class Swing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def add(self, engine, model, revision, part, anchor, accept):
        """Add the first proposal whose exact contacts satisfy accept(candidate, matches)."""
        for c in engine.find_placements(model, revision, part, anchor_id=anchor, limit=64)['candidates']:
            exact = engine.diagnose_placement(model, revision, part, position_ldu=c['position_ldu'],
                                              rotation_ldraw=c['rotation_ldraw'])
            if accept(c, exact['evidence']['matched_connections']):
                return engine.add_part(model, revision, c['placement_id'])['instance_id']
        self.fail(f'No matching placement for {part}')

    def pair(self, base, top, kind):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        first = engine.seed_part(model, 0, base)['instance_id']
        second = self.add(engine, model, 1, top, first, lambda c, m: kind in {x['kind'] for x in m})
        return engine, model, first, second

    def poses(self, engine, model):
        return {p['instance_id']: (p['position_ldu'], p['rotation_ldraw'])
                for p in engine.inspect_model(model)['pieces']}

    def valid(self, engine, model, revision, moving, fixed, angle):
        return engine.swing_parts(model, revision, moving, fixed, angle, dry_run=True)['valid']

    def test_free_angles_without_turning(self):
        for base, top, kind, inside, outside in (
                ('3937', '3938', 'hinge', 45, -45),
                ('30364', '30365', 'hinge', 45, 30)):
            with self.subTest(base=base):
                engine, model, first, second = self.pair(base, top, kind)
                before = self.poses(engine, model)
                found = engine.swing_parts(model, 2, second, first, None)
                self.assertEqual((found['valid'], found['applied'], found['revision']), (True, False, 2), found)
                free = lambda a: any(low <= a <= high or low <= a + 360 <= high
                                     for low, high in found['free_ranges_deg'])
                self.assertEqual((free(0), free(inside), free(outside)), (True, True, False), found)
                self.assertEqual(self.poses(engine, model), before)

    def test_each_joint_type_turns_and_returns_exactly(self):
        for base, top, kind, angle, blocked in (
                ('2429', '2430', 'hinge', 30, 135),      # swivel plate
                ('3937', '3938', 'hinge', 45, -45),      # tilt hinge
                ('3680', '3679', 'hinge', 37, None),     # turntable
                ('2540', '61252', 'clip', 30, -22.5),    # clip on a bar
                ('30364', '30365', 'hinge', 45, 30)):    # click hinge: tooth steps only
            with self.subTest(base=base, top=top):
                engine, model, first, second = self.pair(base, top, kind)
                before = self.poses(engine, model)
                if blocked is not None:
                    self.assertFalse(self.valid(engine, model, 2, second, first, blocked))
                self.assertEqual(self.poses(engine, model), before)
                turned = engine.swing_parts(model, 2, second, first, angle)
                self.assertTrue(turned['applied'], turned)
                self.assertNotEqual(self.poses(engine, model), before)
                self.assertTrue(engine.swing_parts(model, 3, second, first, -angle)['applied'])
                for key, (position, rotation) in self.poses(engine, model).items():
                    self.assertEqual(tuple(position), tuple(before[key][0]))
                    for value, old in zip(rotation, before[key][1]):
                        self.assertAlmostEqual(value, old, places=8)

    def test_brick_swivel_and_arm_socket_fasteners(self):
        for base, top, angle in (('3831', '3830', 30), ('30383', '30553', 22.5), ('30553', '30383', 22.5)):
            with self.subTest(base=base, top=top):
                engine, model, first, second = self.pair(base, top, 'hinge')
                self.assertTrue(self.valid(engine, model, 2, second, first, angle))
        # The brick pivot does not fit the thinner swivel plates.
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        plate = engine.seed_part(model, 0, '2429')['instance_id']
        for c in engine.find_placements(model, 1, '3830', anchor_id=plate, limit=64)['candidates']:
            exact = engine.diagnose_placement(model, 1, '3830', position_ldu=c['position_ldu'],
                                              rotation_ldraw=c['rotation_ldraw'])
            self.assertNotIn('hinge', {x['kind'] for x in exact['evidence']['matched_connections']})

    def test_turntables_turn_at_every_angle(self):
        for base, top in (('3680', '3679'), ('3403', '3404')):
            with self.subTest(base=base):
                engine, model, first, second = self.pair(base, top, 'hinge')
                for angle in range(-170, 180, 20):
                    self.assertTrue(self.valid(engine, model, 2, second, first, angle), angle)

    def test_two_hinges_on_one_axis_turn_together_and_bridges_lock(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        base = engine.seed_part(model, 0, '3034')['instance_id']
        flat = lambda c: c['quarter_turns'] == 0
        near = self.add(engine, model, 1, '3937', base, lambda c, m: flat(c) and c['position_ldu'][0] == -60)
        far = self.add(engine, model, 2, '3937', base, lambda c, m: flat(c) and c['position_ldu'][0] == 20)
        hinged = lambda c, m: flat(c) and 'hinge' in {x['kind'] for x in m}
        top = self.add(engine, model, 3, '3938', near, hinged)
        other = self.add(engine, model, 4, '3938', far, hinged)
        lid = self.add(engine, model, 5, '3710', top,
                       lambda c, m: {top, other} <= {x['instance_id'] for x in m})
        turned = engine.swing_parts(model, 6, top, near, 30, dry_run=True)
        self.assertTrue(turned['valid'], turned)
        self.assertEqual(set(turned['carried_instance_ids']), {other, lid})
        self.assertEqual(engine.swing_parts(model, 6, lid, top, 30)['diagnostic']['reason'], 'joint_bridged')
        self.assertEqual(engine.swing_parts(model, 6, lid, near, 30)['diagnostic']['reason'], 'not_connected')

    def test_ball_joint_turns_about_any_axis_and_carries_parts(self):
        engine, model, socket, ball = self.pair('3730', '3731', 'ball')
        rider = self.add(engine, model, 2, '3024', ball,
                         lambda c, m: {x['instance_id'] for x in m} == {ball})
        before = self.poses(engine, model)
        missing = engine.swing_parts(model, 3, ball, socket, 30)
        self.assertEqual(missing['diagnostic']['reason'], 'ball_joint_needs_axis')
        for axis in ([1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]):
            with self.subTest(axis=axis):
                turned = engine.swing_parts(model, 3, ball, socket, 20, axis_ldraw=axis, dry_run=True)
                self.assertTrue(turned['valid'], turned)
                self.assertEqual(turned['carried_instance_ids'], [rider])
        self.assertTrue(engine.swing_parts(model, 3, ball, socket, 25, axis_ldraw=[1, 1, 1])['applied'])
        # More parts can be mounted on the askew half.
        self.assertTrue(engine.find_placements(model, 4, '3024', anchor_id=rider)['candidates'])
        self.assertTrue(engine.swing_parts(model, 4, ball, socket, -25, axis_ldraw=[1, 1, 1])['applied'])
        for key, (position, rotation) in self.poses(engine, model).items():
            for value, old in zip((*position, *rotation), (*before[key][0], *before[key][1])):
                self.assertAlmostEqual(value, old, places=6)

    def test_friction_slot_limits_the_lean_and_axis_is_only_for_balls(self):
        engine, model, socket, ball = self.pair('14418', '14417', 'ball')
        self.assertTrue(engine.swing_parts(model, 2, ball, socket, 30, axis_ldraw=[0, 1, 0],
                                           dry_run=True)['valid'])
        self.assertFalse(engine.swing_parts(model, 2, ball, socket, 30, axis_ldraw=[1, 0, 0],
                                            dry_run=True)['valid'])
        engine, model, base, top = self.pair('3680', '3679', 'hinge')
        refused = engine.swing_parts(model, 2, top, base, 30, axis_ldraw=[1, 0, 0])
        self.assertEqual(refused['diagnostic']['reason'], 'axis_only_for_ball_joints')

    def test_two_studs_lock_and_one_stud_turns(self):
        for part, studs, reason in (('3023', 2, 'joint_locked'), ('3024', 1, None)):
            with self.subTest(part=part):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                base = engine.seed_part(model, 0, '3020')['instance_id']
                top = self.add(engine, model, 1, part, base, lambda c, m: len(m) == studs)
                result = engine.swing_parts(model, 2, top, base, 30, dry_run=True)
                self.assertEqual((result['diagnostic'] or {}).get('reason'), reason, result)


class SwingMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_swing_single_stud(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        base = (await seed_first(call, **ref, expected_revision=0, part_id='3024'))['instance_id']
        found = await call('find_placements', **ref, expected_revision=1, part_id='3024', anchor_id=base)
        top = (await call('add_part', **ref, expected_revision=1,
                          placement_id=found['candidates'][0]['placement_id']))['instance_id']
        turned = await call('swing_parts', **ref, expected_revision=2, instance_id=top,
                            on_instance_id=base, rotate_deg=30)
        self.assertTrue(turned['applied'], turned)


if __name__ == '__main__':
    unittest.main()
