"""Standard-height curved bricks and construction in either stud direction."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.brick_sockets import SOURCE
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, underside_stud_socket
from lego_engine.placement_intent import AnchorIntent
from lego_engine.placement_validation import PositionPreference
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RoundedBrickSockets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_round_bricks_stack_either_way(self):
        for part,count in [('3063a',2),('3063b',2),('2577',9),('48092',3),
                           ('5152',2),('47974',18),('3941',4),('6143',4),
                           ('6222',12),('18897',12),('92947',4)]:
            for height in (-24,24):
                with self.subTest(part=part,height=height):
                    e = Engine(self.mechanics)
                    model = e.create_model(inventory={part:2})['model_id']
                    anchor = e.seed_part(model,0,part)['instance_id']
                    pos = (0,height,0)
                    exact = e.diagnose_placement(model,1,part,position_ldu=pos)
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(len(exact['evidence']['matched_connections']),count)
                    found = e.find_placements(model,1,part,anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                    self.assertEqual(len(found['candidates']),1,found)
                    self.assertEqual(found['candidates'][0]['checks']['formblocks_overlap'],'verified')
                    e.add_part(model,1,found['candidates'][0]['placement_id'])
                    self.assertEqual(e.inspect_model(model)['pieces'][-1]['contacts'],(anchor,))

    def test_notched_skirt_grips_on_edges_and_centre_tube(self):
        sockets={c.position for c in self.mechanics.info('92947').connectors
                 if underside_stud_socket(c)}
        self.assertEqual(sockets,{(0,24,0),*((x,24,z) for x in (-10,10) for z in (-10,10))})

    def test_rounded_outline_parts_mate_in_either_order(self):
        for anchor,moving,y in [('92947','4032a',-8),('3003','4032b',-8),('3003','18674',-8),
                                ('4032a','92947',8),('3022','4150',-8)]:
            with self.subTest(anchor=anchor,moving=moving):
                e=Engine(self.mechanics);model=e.create_model()['model_id']
                e.seed_part(model,0,anchor)
                exact=e.diagnose_placement(model,1,moving,position_ldu=(0,y,0))
                self.assertTrue(exact['valid'],exact)
                self.assertTrue(exact['evidence']['matched_connections'])
                shifted=e.diagnose_placement(model,1,moving,position_ldu=(1,y,0))
                self.assertFalse(shifted['valid'],shifted)

    def test_native_roundoff_and_recovered_connections(self):
        m=self.mechanics
        for part,expected in [('3063b',{(0,24,-20),(20,24,0)}),
                              ('5152',{(10,24,-50),(50,24,-10)})]:
            self.assertEqual({c.position for c in m.info(part).connectors if c.source==SOURCE},expected)
            for x,y,z in expected:
                e=Engine(m);model=e.create_model()['model_id']
                e.seed_part(model,0,'3024')
                exact=e.diagnose_placement(model,1,part,position_ldu=(-x,-y,-z))
                self.assertTrue(exact['valid'],exact)
                self.assertEqual(len(exact['evidence']['matched_connections']),1)
        for part in ('3941','6143','6222'):
            raw=m.service.info(part+'.dat').connectors
            # 6143 also gets the axle hole LDraw draws through its centre tube.
            final=[c for c in m.info(part).connectors if c.source!='technic']
            self.assertEqual(len(raw),len(final))
            self.assertEqual({c for c in raw if c.source!='grid'},{c for c in final if c.source!='grid'})
            self.assertEqual({(x,y+24,z) for c in final if c.kind=='stud' and c.axis[1]<-.99
                              for x,y,z in (c.position,)},
                             {c.position for c in final if c.source=='grid' and underside_stud_socket(c)})
        for part in ('3001','3004','3063a','48092'):
            self.assertEqual(m.service.info(part+'.dat').connectors,m.info(part).connectors)

    def test_passive_tangencies_not_fake_contacts_and_collision_retained(self):
        m=self.mechanics
        for part,pos in [('2577',(30,24,-50)),('2577',(50,24,-30)),
                         ('47974',(-50,24,-30))]:
            self.assertNotIn(pos,{c.position for c in m.info(part).connectors if underside_stud_socket(c)})
            e=Engine(m); model=e.create_model()['model_id']
            e.seed_part(model,0,part)
            exact=e.diagnose_placement(model,1,'3024',position_ldu=pos)
            self.assertFalse(exact['valid'],exact)
            self.assertFalse(exact['evidence']['matched_connections'])
            again=e.diagnose_placement(model,1,part,position_ldu=(0,0,0))
            self.assertFalse(again['valid'],again)
            self.assertIn('collision',again['reasons'])

    def test_tube_and_half_stud_offsets_either_build_order(self):
        m=self.mechanics
        sockets={c.position for c in m.info('18980').connectors if c.source.startswith('tube:')}
        self.assertEqual(sockets,{(x,8,0) for x in (-40,-20,0,20,40)})
        for part,count,offset in [('3623',3,-20),('3623',3,0),('3623',3,20),
                                  ('78329',5,0),('3710',4,10),('3710',4,-10)]:
            for reverse in (False,True):
                with self.subTest(part=part,offset=offset,reverse=reverse):
                    anchor_part,moving,pos=('18980',part,(offset,8,0)) if reverse else (part,'18980',(-offset,-8,0))
                    e=Engine(m);model=e.create_model()['model_id']
                    anchor=e.seed_part(model,0,anchor_part)['instance_id']
                    exact=e.diagnose_placement(model,1,moving,position_ldu=pos)
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(len(exact['evidence']['matched_connections']),count)
                    found=e.find_placements(model,1,moving,anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                    self.assertEqual(len(found['candidates']),1,found)
                    e.add_part(model,1,found['candidates'][0]['placement_id'])
                    occupied=e.diagnose_placement(model,2,moving,position_ldu=pos)
                    self.assertFalse(occupied['valid'],occupied)

    def test_default_search_preserves_top_down_preference(self):
        e=Engine(self.mechanics);model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'3020')['instance_id']
        found=e.find_placements(model,1,'3023',anchor_id=anchor,
            placement_filter=PlacementFilter(quarter_turns=[0]),limit=64)
        self.assertLess(found['candidates'][0]['position_ldu'][1],0)
        self.assertTrue(any(c['position_ldu'][1]>0 for c in found['candidates']))
        preference=PositionPreference(raw=(-10,8,0))
        bottom=e.find_placements(model,1,'3023',anchor_id=anchor,
            placement_filter=PlacementFilter(quarter_turns=[0]),position_preference=preference)
        self.assertEqual(bottom['candidates'][0]['position_ldu'],(-10,8,0))

    def test_top_and_side_constraints_do_not_allow_bottom_placement(self):
        e=Engine(self.mechanics);model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'3020')['instance_id']
        pos=(0,8,0)
        for kw in ({'anchor_intent':AnchorIntent(top_region='center')},{'side_studs_only':True}):
            exact=e.diagnose_placement(model,1,'3020',position_ldu=pos,anchor_id=anchor,**kw)
            self.assertFalse(exact['valid'],exact)
            found=e.find_placements(model,1,'3020',anchor_id=anchor,
                placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]),**kw)
            self.assertFalse(found['candidates'],found)


class ReverseStudMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mount_under_existing_rounded_plate(self,call,session,ldraw):
        ref={'model_id':(await call('create_model',allowed_parts=['18980','3623']))['model_id']}
        anchor=(await seed_first(call, **ref,expected_revision=0,part_id='18980'))['instance_id']
        args={**ref,'expected_revision':1,'part_id':'3623','anchor_id':anchor}
        pos=[0,8,0]
        exact=await call('diagnose_placement',**args,position_ldu=pos)
        self.assertTrue(exact['valid'],exact)
        self.assertEqual(len(exact['evidence']['matched_connections']),3)
        self.assertTrue(all(c['moving_kind']=='stud' and c['existing_kind']=='anti_stud'
                            for c in exact['evidence']['matched_connections']))
        found=await call('find_placements',**args,position_ldu=pos,quarter_turns=[0])
        self.assertEqual(len(found['candidates']),1,found)
        await call('add_part',**ref,expected_revision=1,placement_id=found['candidates'][0]['placement_id'])
        state=await call('inspect_model',**ref,expected_revision=2)
        self.assertEqual(state['pieces'][-1]['contacts'],[anchor])
