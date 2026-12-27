"""Posable swivel hinges and turntables, and building on their turned halves."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import joints
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class Joints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def hinge(self):
        """A 1x4 swivel hinge whose first half is held by a 1x4 plate."""
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        base = engine.seed_part(model, 0, '3710')['instance_id']
        hinge = self.add(engine, model, 1, '73983', base, position_ldu=(40, -8, -10), quarter_turns=[0])
        return engine, model, hinge

    def add(self, engine, model, revision, part, anchor, predicate=lambda c: True, **filters):
        found = engine.find_placements(model, revision, part, anchor_id=anchor, limit=64,
                                       placement_filter=PlacementFilter(**filters))
        chosen = next(c for c in found['candidates'] if predicate(c))
        return engine.add_part(model, revision, chosen['placement_id'])['instance_id']

    def pieces(self, engine, model):
        return {p['instance_id']: p for p in engine.inspect_model(model)['pieces']}

    def test_carried_parts_follow_and_return_exactly(self):
        engine, model, hinge = self.hinge()
        rider = self.add(engine, model, 2, '3024', hinge, position_ldu=(50, -16, 0), quarter_turns=[0])
        before = self.pieces(engine, model)
        dry = engine.set_joint_angle(model, 3, hinge, 90, dry_run=True)
        self.assertTrue(dry['valid'], dry)
        self.assertEqual(self.pieces(engine, model), before)
        turned = engine.set_joint_angle(model, 3, hinge, 90)
        self.assertEqual((turned['applied'], turned['fixed_side'], turned['carried_instance_ids']),
                         (True, 'first', [rider]))
        # (+10 X, +10 Z) from the pivot turns to (+10 X, -10 Z).
        self.assertEqual(self.pieces(engine, model)[rider]['position_ldu'], (50, -16, -20))
        self.assertEqual(self.pieces(engine, model)[hinge]['joint_angle_deg'], 90)
        engine.undo(model, 4)
        self.assertEqual(self.pieces(engine, model), before)
        engine.set_joint_angle(model, 5, hinge, 37)
        engine.set_joint_angle(model, 6, hinge, 0)
        self.assertEqual(self.pieces(engine, model), before)

    def test_attach_on_turned_half_with_both_studs(self):
        for angle in (30, 45, 137):
            with self.subTest(angle=angle):
                engine, model, hinge = self.hinge()
                engine.set_joint_angle(model, 2, hinge, angle)

                def both_studs(c):
                    if c['quarter_turns'] is not None or c['position_ldu'][1] != -16:
                        return False
                    exact = engine.diagnose_placement(model, 3, '3023', position_ldu=c['position_ldu'],
                                                      rotation_ldraw=c['rotation_ldraw'])
                    return len(exact['evidence']['matched_connections']) == 2

                rider = self.add(engine, model, 3, '3023', hinge, both_studs)
                stacked = engine.find_placements(model, 4, '3023', anchor_id=rider)
                self.assertTrue(stacked['candidates'], stacked)
                self.assertTrue(engine.set_joint_angle(model, 4, hinge, 0)['applied'])
                # No rounding drift: it lands on the stud grid again.
                for value in self.pieces(engine, model)[rider]['position_ldu']:
                    self.assertEqual(value, round(value))

    def test_blocked_bridged_and_unposable(self):
        engine, model, hinge = self.hinge()
        blocked = engine.set_joint_angle(model, 2, hinge, -60)
        self.assertEqual(blocked['diagnostic']['reason'], 'joint_angle_blocked')
        # A 1x2 plate across the seam between the halves locks the joint.
        self.add(engine, model, 2, '3023', hinge, position_ldu=(40, -16, 0), quarter_turns=[0])
        bridged = engine.set_joint_angle(model, 3, hinge, 30)
        self.assertEqual(bridged['diagnostic']['reason'], 'joint_bridged')
        self.assertFalse(bridged['applied'])
        for part, reason in (('3710', 'not_a_jointed_assembly'), ('3937c01', 'tilting_joint_unsupported')):
            with self.subTest(part=part):
                self.assertEqual(joints.joint(self.mechanics, part), (None, reason))

    def stacked(self, offset):
        """Two 73983 hinges joined by bricks; offset shifts the upper axis in X."""
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        low = engine.seed_part(model, 0, '73983')['instance_id']
        def at(revision, part, anchor, position):
            return self.add(engine, model, revision, part, anchor,
                            position_ldu=position, quarter_turns=[0])
        left = at(1, '3004', low, (-20, -24, 10))
        at(2, '3004', low, (20, -24, 10))
        high = at(3, '73983', left, (offset, -32, 0))
        return engine, model, low, high

    def angles(self, engine, model, *keys):
        pieces = self.pieces(engine, model)
        return [pieces[key].get('joint_angle_deg') for key in keys]

    def test_hinges_on_one_axis_follow_each_other(self):
        engine, model, low, high = self.stacked(0)
        before = self.pieces(engine, model)
        self.assertEqual(engine.set_joint_angle(model, 4, low, -60)['diagnostic']['reason'],
                         'joint_angle_blocked')
        self.assertTrue(engine.set_joint_angle(model, 4, low, 30)['applied'])
        self.assertEqual(self.angles(engine, model, low, high), [30, 30])
        self.assertTrue(engine.set_joint_angle(model, 5, high, 75, fixed_side='second')['applied'])
        self.assertEqual(self.angles(engine, model, low, high), [75, 75])
        self.assertTrue(engine.set_joint_angle(model, 6, high, 30, fixed_side='second')['applied'])
        self.assertTrue(engine.set_joint_angle(model, 7, low, 0)['applied'])
        self.assertEqual(self.pieces(engine, model), before)

    def test_hinges_on_different_axes_stay_locked(self):
        engine, model, low, _ = self.stacked(20)
        refused = engine.set_joint_angle(model, 4, low, 30)
        self.assertEqual(refused['diagnostic']['reason'], 'joint_bridged')

    def test_complete_turntable_turns(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        table = engine.seed_part(model, 0, '3680c01')['instance_id']
        for revision, angle in enumerate((-100, -10, 10, 100), 1):
            self.assertTrue(engine.set_joint_angle(model, revision, table, angle)['applied'], angle)

    def test_second_half_can_be_the_fixed_one(self):
        engine, model, hinge = self.hinge()
        result = engine.set_joint_angle(model, 2, hinge, 45, fixed_side='second')
        # The plate sits under the first half, which now swings and carries nothing below it.
        self.assertFalse(result['valid'] and result['applied'] and not result['changes'], result)
        self.assertEqual(result['fixed_side'], 'second')

    def test_persisted_exported_and_previewed(self):
        engine, model, hinge = self.hinge()
        engine.set_joint_angle(model, 2, hinge, 30)
        stored = engine._model(model)
        restored = engine._restore(stored.owner, stored.revision, engine._registry.snapshot(stored))
        self.assertEqual(restored.pieces, stored.pieces)
        exported = engine.export_model(model, 3)
        self.assertIn('0 !LEGO_ENGINE JOINT 73983 30', exported['mpd'])
        for child in ('2429.dat', '2430.dat'):
            self.assertIn(child, exported['mpd'])
        self.assertEqual({(r['part_id'], r['quantity']) for r in exported['bom']},
                         {('3710', 1), ('73983', 1)})


class JointsMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_turn_hinge(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model', allowed_parts=['73983']))['model_id']}
        hinge = (await seed_first(call, **ref, expected_revision=0, part_id='73983'))['instance_id']
        turned = await call('set_joint_angle', **ref, expected_revision=1, instance_id=hinge, angle_deg=45)
        self.assertTrue(turned['applied'], turned)
        state = await call('inspect_model', **ref, expected_revision=2)
        self.assertEqual(state['pieces'][0]['joint_angle_deg'], 45)


if __name__ == '__main__':
    unittest.main()
