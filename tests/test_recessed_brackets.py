"""Recessed plate-height sockets beside a lower bracket mounting plane."""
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
    '73562': {(-10,8,20),(10,8,20)},
    '18671': {(-10,8,20),(10,8,20)},
    '5712': {(0,8,20),(0,8,40)},
    '11215': {(x,8,z) for x in (-10,10) for z in (20,40)},
    '28964': {(x,8,z) for x in (-10,10) for z in (20,40)},
    '4732': {(x,8,z) for x in (-10,10) for z in (-70,50,70)},
    '6087': {(x,8,z) for x in (-10,10) for z in (20,40)},
    '76766': {(x,8,z) for x in (-10,10) for z in (20,40)},
    '7891': {(0,8,20)},
    '79180': {(x,8,z) for x in (-10,10) for z in (20,40)},
}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RecessedBracketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def test_existing_native_sockets_retained_and_no_invented_planes(self):
        m = self.mechanics
        for part, expected in EXPECTED.items():
            with self.subTest(part=part):
                native = m.service.info(part+'.dat').connectors
                self.assertTrue(any(underside_stud_socket(c) for c in native))
                self.assertFalse(any(c.position in expected and underside_stud_socket(c) for c in native))
                final = m.info(part).connectors
                self.assertTrue(set(native).issubset(final))
                self.assertEqual({c.position for c in final if c.source==RECESSED_PLATE_SOURCE},expected)
                self.assertEqual(len([c for c in final if underside_stud_socket(c)]),
                                 len([c for c in native if underside_stud_socket(c)])+len(expected))

    def test_each_detected_socket_accepts_independent_stud(self):
        for part, positions in EXPECTED.items():
            for x,y,z in positions:
                with self.subTest(part=part,socket=(x,y,z)):
                    e = Engine(self.mechanics)
                    model = e.create_model()['model_id']
                    anchor = e.seed_part(model,0,'3024')['instance_id']
                    exact = e.diagnose_placement(model,1,part,position_ldu=(-x,-y,-z),anchor_id=anchor)
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(len(exact['evidence']['matched_connections']),1)

    def test_simultaneous_lower_and_upper_seats(self):
        for part,base,z,high,x in [('18671','3031',10,'3004',0),('5712','3034',-10,'3005',-10)]:
            with self.subTest(part=part):
                e = Engine(self.mechanics)
                model = e.create_model()['model_id']
                lower = e.seed_part(model,0,base)['instance_id']
                options = e.find_placements(model,1,high,
                    placement_filter=PlacementFilter(position_ldu=(x,-24,z+20),quarter_turns=[0]))
                upper = e.add_part(model,1,options['candidates'][0]['placement_id'])['instance_id']
                pos = (x,-32,z)
                exact = e.diagnose_placement(model,2,part,position_ldu=pos)
                self.assertTrue(exact['valid'],exact)
                self.assertEqual({c['instance_id'] for c in exact['evidence']['matched_connections']},{lower,upper})
                found = e.find_placements(model,2,part,placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                self.assertEqual(len(found['candidates']),1,found)
                e.add_part(model,2,found['candidates'][0]['placement_id'])
                self.assertEqual(set(e.inspect_model(model)['pieces'][-1]['contacts']),{lower,upper})

    def test_bottom_holder_collision_is_not_waived(self):
        # The 73562 holder's lower ribs differ from 18671. A full base
        # supporting both rows of the lower section is still rejected.
        e = Engine(self.mechanics)
        model = e.create_model()['model_id']
        e.seed_part(model,0,'3031')
        options = e.find_placements(model,1,'3004',
            placement_filter=PlacementFilter(position_ldu=(0,-24,30),quarter_turns=[0]))
        e.add_part(model,1,options['candidates'][0]['placement_id'])
        result = e.diagnose_placement(model,2,'73562',position_ldu=(0,-32,10))
        self.assertFalse(result['valid'],result)
        self.assertIn('collision',result['reasons'])


class RecessedBracketMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_preview_and_mount_on_recessed_plane(self, call, session, ldraw):
        for part,base,z,turn in [('73562','3023',20,0),('73562','3023',20,2),
                                ('18671','3023',20,0),('5712','3024',20,0),('5712','3024',40,0)]:
            preview = await session.call_tool('preview_part',{'part_id':part,'views':['bottom'],
                                                               'quarter_turns':[turn],'show_connectors':True})
            self.assertFalse(preview.isError,preview.content)
            meta = json.loads(preview.content[0].text)
            self.assertEqual(meta['image_count'],1)
            sockets = {tuple(c['position_ldu']) for c in meta['connectors_local_ldu']
                       if c['kind']=='anti_stud' and c['position_ldu'][1]==8}
            self.assertEqual(sockets,EXPECTED[part])
            ref = {'model_id':(await call('create_model',allowed_parts=[base,part]))['model_id']}
            anchor = (await seed_first(call, **ref,expected_revision=0,part_id=base))['instance_id']
            args = {**ref,'expected_revision':1,'part_id':part}
            pos = [0,-8,z if turn==2 else -z]
            rotation = [-1,0,0,0,1,0,0,0,-1] if turn==2 else [1,0,0,0,1,0,0,0,1]
            exact = await call('diagnose_placement',**args,position_ldu=pos,rotation_ldraw=rotation)
            self.assertTrue(exact['valid'],exact)
            self.assertEqual(len(exact['evidence']['matched_connections']),2 if base=='3023' else 1)
            for wrong in ([0,-8,0],[0,-9,pos[2]]):
                bad = await call('diagnose_placement',**args,position_ldu=wrong,rotation_ldraw=rotation)
                self.assertFalse(bad['valid'],bad)
            found = await call('find_placements',**args,anchor_id=anchor,position_ldu=pos,quarter_turns=[turn])
            self.assertEqual(len(found['candidates']),1,found)
            self.assertEqual(found['candidates'][0]['checks']['formblocks_overlap'],'verified')
            await call('add_part',**ref,expected_revision=1,placement_id=found['candidates'][0]['placement_id'])
            state = await call('inspect_model',**ref,expected_revision=2)
            self.assertEqual(state['pieces'][-1]['contacts'],[anchor])
