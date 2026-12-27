"""Recover real plate-height sockets above the deepest plate geometry."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.curved_sockets import RECESSED_PLATE_SOURCE
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, underside_stud_socket
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

EXPECTED = {
    '4488': {(-10,8,-10),(-10,8,10)},
    '18677': {(-10,8,0)},
    '3172': {(-20,8,0),(0,8,0)},
    '7797': {(x,0,z) for x in (-10,10) for z in (10,30)},
    '7808': {(x,0,z) for x in (-10,10) for z in (-90,-70,70,90)},
}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MultilevelPlateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_native_sockets_preserved_and_added_seats_mount(self):
        for part, expected in EXPECTED.items():
            with self.subTest(part=part):
                native = self.mechanics.service.info(part+'.dat').connectors
                final = self.mechanics.info(part).connectors
                self.assertTrue(set(native).issubset(final))
                self.assertFalse(any(c.position in expected and underside_stud_socket(c) for c in native))
                self.assertEqual({c.position for c in final if c.source==RECESSED_PLATE_SOURCE},expected)
                for x,y,z in expected:
                    e = Engine(self.mechanics)
                    model = e.create_model()['model_id']
                    anchor = e.seed_part(model,0,'3024')['instance_id']
                    exact = e.diagnose_placement(model,1,part,position_ldu=(-x,-y,-z),anchor_id=anchor)
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(len(exact['evidence']['matched_connections']),1)

    def test_no_phantom_socket_or_waived_collision(self):
        for part in ('3020','3024','4600','21445','4304','99206'):
            with self.subTest(part=part):
                self.assertFalse(any(c.source==RECESSED_PLATE_SOURCE for c in self.mechanics.info(part).connectors))
        e = Engine(self.mechanics)
        model = e.create_model()['model_id']
        e.seed_part(model,0,'3024')
        for pose,reason in [((10,-16,10),'no_free_contact'),((-10,-8,10),'collision'),
                            ((10,-7,10),'no_free_contact')]:
            exact = e.diagnose_placement(model,1,'4488',position_ldu=pose)
            self.assertFalse(exact['valid'],exact)
            self.assertIn(reason,exact['reasons'])
        self.assertEqual({c.position for c in self.mechanics.info('4488').connectors
                          if underside_stud_socket(c)},EXPECTED['4488'] | {(10,16,-10),(10,16,10)})

    def test_simultaneous_mounting_at_two_levels(self):
        e = Engine(self.mechanics)
        model = e.create_model()['model_id']
        lower = e.seed_part(model,0,'3031')['instance_id']
        support = e.find_placements(model,1,'3024',
            placement_filter=PlacementFilter(position_ldu=(-10,-8,-10),quarter_turns=[0]))
        upper = e.add_part(model,1,support['candidates'][0]['placement_id'])['instance_id']
        pos = (0,-16,0)
        exact = e.diagnose_placement(model,2,'4488',position_ldu=pos)
        self.assertTrue(exact['valid'],exact)
        self.assertEqual({r['instance_id'] for r in exact['evidence']['matched_connections']},{lower,upper})
        self.assertEqual(len(exact['evidence']['matched_connections']),3)
        found = e.find_placements(model,2,'4488',
            placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
        self.assertEqual(len(found['candidates']),1,found)
        e.add_part(model,2,found['candidates'][0]['placement_id'])
        self.assertEqual(set(e.inspect_model(model)['pieces'][-1]['contacts']),{lower,upper})

    def test_reverse_build_order_on_upper_seat(self):
        e = Engine(self.mechanics)
        model = e.create_model()['model_id']
        anchor = e.seed_part(model,0,'4488')['instance_id']
        pos = (-10,8,-10)
        exact = e.diagnose_placement(model,1,'3024',position_ldu=pos,anchor_id=anchor)
        self.assertTrue(exact['valid'],exact)
        found = e.find_placements(model,1,'3024',anchor_id=anchor,
            placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
        self.assertEqual(len(found['candidates']),1,found)
        e.add_part(model,1,found['candidates'][0]['placement_id'])
        self.assertEqual(e.inspect_model(model)['pieces'][-1]['contacts'],(anchor,))


class MultilevelPlateMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_preview_search_and_commit_upper_seat(self, call, session, ldraw):
        preview = await session.call_tool('preview_part',{'part_id':'4488','views':['bottom'],
                                                          'show_connectors':True})
        self.assertFalse(preview.isError,preview.content)
        meta = json.loads(preview.content[0].text)
        self.assertEqual(meta['image_count'],1)
        self.assertEqual({tuple(c['position_ldu']) for c in meta['connectors_local_ldu']
                          if c['kind']=='anti_stud'},EXPECTED['4488'] | {(10,16,-10),(10,16,10)})
        for turn, pos in [(0,[10,-8,10]),(2,[-10,-8,-10])]:
            ref = {'model_id':(await call('create_model',allowed_parts=['3024','4488']))['model_id']}
            anchor = (await seed_first(call, **ref,expected_revision=0,part_id='3024'))['instance_id']
            args = {**ref,'expected_revision':1,'part_id':'4488'}
            found = await call('find_placements',**args,anchor_id=anchor,position_ldu=pos,quarter_turns=[turn])
            self.assertEqual(len(found['candidates']),1,found)
            self.assertEqual(found['candidates'][0]['checks']['formblocks_overlap'],'verified')
            await call('add_part',**ref,expected_revision=1,placement_id=found['candidates'][0]['placement_id'])
            state = await call('inspect_model',**ref,expected_revision=2)
            self.assertEqual(state['pieces'][-1]['contacts'],[anchor])
