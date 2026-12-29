"""A part placed on purpose without touching anything, such as a rack in a built frame."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import model_edits
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

import test_linkage

# The steering of test_linkage with the frame first, as it would be built. The
# seed cannot be turned, so everything is turned a quarter to lay the frame along Z.
ORDER = ('frame', 'pinL', 'pinR', 'hubL', 'hubR', 'aballL', 'aballR', 'rack', 'rballL', 'rballR', 'linkL', 'linkR')
TURN = ((0, 0, -1), (0, 1, 0), (1, 0, 0))
SLIDES = {'axis_ldraw': [0, 0, 1], 'min_ldu': -20, 'max_ldu': 20}


def turned(row):
    x, y, z = row['position_ldu']
    point = (x, y - 20, z)
    rotation = row.get('rotation_ldraw') or [1, 0, 0, 0, 1, 0, 0, 0, 1]
    return {**row, 'position_ldu': [sum(TURN[i][k] * point[k] for k in range(3)) for i in range(3)],
            'rotation_ldraw': [sum(TURN[i][k] * rotation[3 * k + j] for k in range(3))
                               for i in range(3) for j in range(3)]}


def parts(**rack):
    rows = {row['ref']: turned(row) for row in test_linkage.steering()}
    rows['rack'].update(rack)
    return [rows[ref] for ref in ORDER]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class LooseRack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        self.e.seed_part(self.m, 0, '32278', color=0)

    def build(self, **rack):
        return self.e.build_step(self.m, self.revision(), parts(**rack)[1:], dry_run=False)

    def revision(self):
        return self.e.inspect_model(self.m)['revision']

    def pieces(self):
        return dict(zip(ORDER, self.e.inspect_model(self.m)['pieces']))

    def test_a_loose_rack_goes_into_a_built_frame_and_steers(self):
        refused = self.build()
        self.assertEqual((refused['diagnostic']['ref'], refused['diagnostic']['reason']),
                         ('rack', 'no_free_contact'), refused)
        built = self.build(loose=True, slides=SLIDES)
        self.assertTrue(built['valid'], built)
        pieces = self.pieces()
        self.assertTrue(pieces['rack']['loose'])
        self.assertNotIn('loose', pieces['frame'])
        model = self.e._model(self.m)
        self.assertEqual([s.instance_id for s in model.sliders], [pieces['rack']['instance_id']])
        self.assertTrue(self.e._restore(None, 0, self.e._snapshot(model)).pieces[7].loose)

        self.e.set_mechanism(self.m, self.revision(), [pieces['frame']['instance_id']],
                             [{'instance_id': pieces['rack']['instance_id'], **SLIDES}])
        moved = self.e.swing_parts(self.m, self.revision(), pieces['rack']['instance_id'], slide_ldu=10)
        self.assertEqual((moved['applied'], len(moved['solved'])), (True, 2), moved)
        self.assertTrue(self.pieces()['rack']['loose'])

    def test_loose_still_refuses_collisions_and_needs_a_position(self):
        hit = self.build(loose=True, position_ldu=[0, 0, 0])
        self.assertEqual(hit['diagnostic']['reason'], 'collision', hit)
        for bad in ({'position_ldu': None}, {'anchor_ref': 'frame'}, {'slides': {**SLIDES, 'max_ldu': 0, 'min_ldu': 0}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.build(loose=True, **bad)

    def test_a_loose_part_does_not_follow_a_part_it_never_touched(self):
        self.build(loose=True)
        pin = self.pieces()['pinR']['instance_id']
        lifted = set(model_edits.carried_by(self.e._model(self.m), pin))
        spare = self.e.build_step(self.m, self.revision(), [
            {'ref': 'spare', 'part_id': '3005', 'color': 0, 'position_ldu': [200, 0, 0], 'loose': True}],
            dry_run=False)['parts'][0]['instance_id']
        self.assertEqual(set(model_edits.carried_by(self.e._model(self.m), pin)), lifted)
        self.assertNotIn(spare, lifted)


class LooseRackMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_build_step_takes_loose_and_slides(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='32278')
        built = await call('build_step', **ref, expected_revision=1, parts=parts(loose=True, slides=SLIDES)[1:],
                           dry_run=False)
        self.assertTrue(built['valid'], built)
        self.assertTrue(next(row for row in built['parts'] if row['ref'] == 'rack')['loose'])
        model = await call('inspect_model', **ref, compact=True)
        self.assertEqual(model['mechanism']['sliders'][0]['offset_ldu'], 0)


if __name__ == '__main__':
    unittest.main()
