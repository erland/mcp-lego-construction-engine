"""A universal joint is bent so that a drive shaft can leave at an angle."""
from math import acos, cos, degrees, radians
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

# The joint's shaft along the input axle, its first fork towards it.
ALONG_AXLE = [0, 0, -1, 0, 1, 0, 1, 0, 0]


def joint(bend=None, part_id='61903'):
    return {'ref': 'joint', 'part_id': part_id, 'color': 0, 'position_ldu': [50, 0, 0],
            'rotation_ldraw': ALONG_AXLE, **({'bend_deg': bend} if bend else {})}


def leaving(candidate):
    """The angle between a proposed output axle and the input axle along X."""
    return degrees(acos(min(1.0, abs(candidate['rotation_ldraw'][0]))))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class UniversalJoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        self.e.seed_part(self.m, 0, '3705', color=0)

    def output_axle(self, part_id):
        revision = self.e.inspect_model(self.m)['revision']
        found = self.e.find_placements(self.m, revision, '3705', color=0, limit=64)['candidates']
        return revision, next(c for c in found if c['position_ldu'][0] > 60)

    def test_an_angled_shaft_is_built(self):
        for part_id, bend in (('61903', [0, 30]), ('61903', [30, 0]), ('61903', [20, 25]),
                              ('3712c01', [0, 30])):
            with self.subTest((part_id, bend)):
                self.setUp()
                row = joint(bend, part_id)
                if part_id == '3712c01':
                    row['position_ldu'] = [60, 0, 0]
                step = self.e.build_step(self.m, 1, [row], dry_run=False)
                self.assertTrue(step['valid'], step)
                revision, axle = self.output_axle(part_id)
                between = degrees(acos(cos(radians(bend[0])) * cos(radians(bend[1]))))
                self.assertAlmostEqual(leaving(axle), between, delta=.5)
                built = self.e.build_step(self.m, revision, [
                    {'ref': 'out', 'part_id': '3705', 'color': 0, 'position_ldu': axle['position_ldu'],
                     'rotation_ldraw': axle['rotation_ldraw']}], dry_run=False)
                self.assertTrue(built['valid'], built)
        piece = self.e.inspect_model(self.m)['pieces'][1]
        self.assertEqual(piece['bend_deg'], [0, 30])
        state = self.e._model(self.m)
        self.assertEqual(self.e._restore(None, 0, self.e._snapshot(state)).pieces[1].bend, (0, 30))
        self.assertIn('BENT 3712c01 0 30', str(self.e.export_model(self.m, state.revision)))

    def test_a_mounted_joint_is_bent_and_its_shaft_follows(self):
        for part_id, x in (('61903', 50), ('3712c01', 60)):
            with self.subTest(part_id):
                self.setUp()
                row = joint(part_id=part_id)
                row['position_ldu'] = [x, 0, 0]
                self.assertTrue(self.e.build_step(self.m, 1, [row], dry_run=False)['valid'])
                revision, axle = self.output_axle(part_id)
                self.assertTrue(self.e.build_step(self.m, revision, [
                    {'ref': 'out', 'part_id': '3705', 'color': 0, 'position_ldu': axle['position_ldu'],
                     'rotation_ldraw': axle['rotation_ldraw']}], dry_run=False)['valid'])
                before = self.e.inspect_model(self.m)['pieces']
                for bend in ([0, 30], [20, -25], [0, 0]):
                    revision = self.e.inspect_model(self.m)['revision']
                    bent = self.e.set_joint_angle(self.m, revision, before[1]['instance_id'], bend_deg=bend)
                    self.assertTrue(bent['applied'], bent)
                    pieces = self.e.inspect_model(self.m)['pieces']
                    between = degrees(acos(cos(radians(bend[0])) * cos(radians(bend[1]))))
                    self.assertAlmostEqual(leaving(pieces[2]), between, delta=.5)
                    self.assertEqual(pieces[0]['position_ldu'], before[0]['position_ldu'])
                    self.assertIn(before[1]['instance_id'], pieces[2]['contacts'])
                self.assertEqual([round(v, 2) for v in pieces[2]['position_ldu']],
                                 [round(v, 2) for v in before[2]['position_ldu']])

        revision, joint_id = self.e.inspect_model(self.m)['revision'], before[1]['instance_id']
        sharp = self.e.set_joint_angle(self.m, revision, joint_id, bend_deg=[0, 60])
        self.assertEqual(sharp['diagnostic']['reason'], 'joint_bend_too_large')
        self.e.set_mechanism(self.m, revision, [before[2]['instance_id']])
        revision = self.e.inspect_model(self.m)['revision']
        # The fixed shaft stays, so the other end of the model turns instead.
        bent = self.e.set_joint_angle(self.m, revision, joint_id, bend_deg=[0, 20])
        self.assertTrue(bent['applied'], bent)
        self.assertEqual(bent['fixed_side'], 'second')
        both = self.e.set_mechanism(self.m, bent['revision'],
                                    [before[0]['instance_id'], before[2]['instance_id']])
        held = self.e.set_joint_angle(self.m, both['revision'], joint_id, bend_deg=[0, 0])
        self.assertEqual(held['diagnostic']['reason'], 'fixed_part_would_move')

    def test_too_sharp_a_bend_and_other_parts_are_refused(self):
        for row, reason in ((joint([40, 40]), 'joint_bend_too_large'),
                            (joint([0, 60]), 'joint_bend_too_large'),
                            (joint([0, 10], '3005'), 'not_a_universal_joint')):
            refused = self.e.build_step(self.m, 1, [row])
            self.assertEqual(refused['diagnostic']['reason'], reason, refused)


class UniversalJointMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mount_a_bent_joint(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='3705')
        built = await call('build_step', **ref, expected_revision=1, parts=[joint([0, 30])],
                           dry_run=False)
        self.assertTrue(built['valid'], built)
        piece = (await call('inspect_model', **ref, compact=True))['pieces'][1]
        self.assertEqual(piece['bend_deg'], [0, 30])
        straight = await call('set_joint_angle', **ref, expected_revision=built['revision'],
                              instance_id=piece['instance_id'], bend_deg=[0, 0])
        self.assertTrue(straight['applied'], straight)


if __name__ == '__main__':
    unittest.main()
