"""Parts declared to stand still are never carried by a joint."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import manual_build
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class FixedParts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        """A hinge top on its base: turning either one carries the other side."""
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        self.e.seed_part(self.m, 0, '3937')
        step = self.e.build_step(self.m, 1, [{'ref': 'top', 'part_id': '3938', 'color': 0,
                                              'position_ldu': [0, 0, 0]}], dry_run=False)
        self.assertTrue(step['valid'], step)
        self.base, self.top = (p['instance_id'] for p in self.e.inspect_model(self.m)['pieces'])

    def revision(self):
        return self.e.inspect_model(self.m)['revision']

    def swing(self, moving, on, degrees=None):
        # The hinge opens one way: the top turns forward, or the base back.
        degrees = degrees or (30 if moving == self.top else -30)
        return self.e.swing_parts(self.m, self.revision(), moving, on, degrees, dry_run=True)

    def test_a_fixed_part_is_never_moved_and_the_other_side_still_turns(self):
        self.assertTrue(self.swing(self.base, self.top)['valid'])
        self.e.set_mechanism(self.m, self.revision(), [self.base])
        refused = self.swing(self.base, self.top)
        self.assertEqual((refused['valid'], refused['diagnostic']['reason'],
                          refused['diagnostic']['fixed_instance_ids']),
                         (False, 'fixed_part_would_move', [self.base]))
        self.assertTrue(self.swing(self.top, self.base)['valid'])
        sampled = self.e.swing_parts(self.m, self.revision(), self.base, self.top, None)
        self.assertEqual(sampled['diagnostic']['reason'], 'fixed_part_would_move')
        partners = manual_build.joint_partners(self.e, self.m, self.base, owner=None)
        self.assertEqual(partners['joints'], [])
        self.e.set_mechanism(self.m, self.revision(), [])
        self.assertTrue(self.swing(self.base, self.top)['valid'])

    def test_the_list_is_saved_copied_and_survives_undo_of_the_part(self):
        before = self.revision()
        self.assertEqual(self.e.set_mechanism(self.m, before, [self.top])['revision'], before + 1)
        self.assertEqual(self.e.set_mechanism(self.m, before + 1, [self.top])['revision'], before + 1)
        model = self.e._model(self.m)
        self.assertEqual(self.e._restore(None, 0, self.e._snapshot(model)).fixed, (self.top,))
        copy = self.e.duplicate_model(self.m, self.revision())['model_id']
        rows = self.e.inspect_model(copy)
        self.assertEqual(rows['mechanism']['fixed'], [rows['pieces'][1]['instance_id']])
        self.e.undo(self.m, self.revision())
        self.assertNotIn('mechanism', self.e.inspect_model(self.m))

    def test_unknown_and_repeated_ids_are_refused(self):
        for ids in (['missing'], [self.top, self.top]):
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, 'instance IDs'):
                self.e.set_mechanism(self.m, self.revision(), ids)


class FixedPartsMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_set_mechanism_shows_in_inspection(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='3937')
        base = (await call('inspect_model', **ref))['pieces'][0]['instance_id']
        set_ = await call('set_mechanism', **ref, expected_revision=1, fixed=[base])
        self.assertEqual((set_['revision'], set_['mechanism']), (2, {'fixed': [base]}))
        self.assertEqual((await call('inspect_model', **ref, compact=True))['mechanism'], {'fixed': [base]})


if __name__ == '__main__':
    unittest.main()
