"""Mounting origin search without guessed height, with bounded advisory recovery."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import FrameFilter, ModelFrame
from lego_engine.placement_validation import PositionPreference
from mcp_test_support import MCPScenarioTestCase, mcp_scenario


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class FlexiblePlacementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model(color_inventory=[
            dict(part_id='65202',color=0,quantity=1),
            dict(part_id='71752',color=19,quantity=1),
            dict(part_id='2412b',color=36,quantity=1),
            dict(part_id='3710',color=368,quantity=2)])['model_id']
        self.a = self.e.seed_part(self.m,0,'65202',0)['instance_id']

    def search(self, **kwargs):
        return self.e.find_placements(self.m,1,'71752',19,anchor_id=self.a,**kwargs)

    def test_wrong_height_advice_and_free_axis(self):
        original = self.e.inspect_model(self.m)
        r = self.search(placement_filter=PlacementFilter((0,16,-80),quarter_turns=[0]))
        self.assertFalse(r['candidates'])
        self.assertTrue(r['complete'])
        self.assertEqual(r['relaxed_filter'],'position_ldu')
        suggestion = r['suggestions'][0]
        self.assertEqual(suggestion['position_ldu'],(0,0,-80))
        self.assertEqual(suggestion['distance_ldu'],16)
        self.assertEqual(suggestion['quarter_turns'],0)
        self.assertNotIn('placement_id',suggestion)
        self.assertFalse(self.e._model(self.m,1).candidates)
        self.assertLessEqual(r['suggestion_search']['search']['checked'],256)
        self.assertEqual(self.e.inspect_model(self.m),original)
        strict = self.search(placement_filter=PlacementFilter((0,16,-80),quarter_turns=[0]),
                             suggestion_radius_ldu=0)
        self.assertNotIn('suggestions',strict)
        bounded = self.search(placement_filter=PlacementFilter((0,16,-80),
            bounds_ldu=((-1,15,-81),(1,17,-79)),quarter_turns=[0]))
        self.assertFalse(bounded['suggestions'])
        resolved = self.search(placement_filter=PlacementFilter((0,None,-80),quarter_turns=[0]))
        self.assertEqual([x['position_ldu'] for x in resolved['candidates']],[(0,0,-80)])
        self.assertEqual(self.e.add_part(self.m,1,resolved['candidates'][0]['placement_id'])['revision'],2)

    def test_soft_position_and_semantic_axes(self):
        r = self.search(placement_filter=PlacementFilter(quarter_turns=[0]),
                        position_preference=PositionPreference(raw=(0,16,-80)),limit=2)
        self.assertEqual(r['candidates'][0]['position_ldu'],(0,0,-80))
        self.assertEqual(r['candidates'][0]['position_distance_ldu'],16)
        self.e.set_model_frame(self.m,1,ModelFrame('-z','-y','+x'))
        r = self.e.find_placements(self.m,2,'71752',19,anchor_id=self.a,
            frame_filter=FrameFilter(position=(0,None,80),turns=[0]))
        self.assertEqual(r['candidates'][0]['position_frame_ldu'],(0,0,80))
        r = self.e.find_placements(self.m,2,'71752',19,anchor_id=self.a,
            frame_filter=FrameFilter(position=(0,-16,80),turns=[0]))
        self.assertEqual(r['suggestions'][0]['position_frame_ldu'],(0,0,80))
        r = self.e.find_construction_options(self.m,2,{'part_id':'71752','color':19},
            {'anchor_id':self.a,'quarter_turns_frame':[0],
             'preferred_position_frame_ldu':[0,None,80]},limit=1)
        self.assertEqual(r['candidates'][0]['position_ldu'],(0,0,-80))
        self.assertEqual(r['candidates'][0]['position_distance_ldu'],0)

    def test_four_parts_without_exact_heights(self):
        rows = [dict(ref=str(i),part={'part_id':p,'color':c},placement={
            'anchor_id':self.a,'position_ldu':[x,None,z],'quarter_turns':[turn]})
            for i,(p,c,x,z,turn) in enumerate([
                ('71752',19,0,-80,0),('2412b',36,0,-50,0),
                ('3710',368,-50,0,1),('3710',368,50,0,1)])]
        r = self.e.find_build_steps(self.m,1,rows,limit=1)
        self.assertTrue(r['alternatives'],r)
        parts = r['alternatives'][0]['parts']
        self.assertEqual([x['position_ldu'] for x in parts],
                         [(0,0,-80),(0,8,-50),(-50,8,0),(50,8,0)])
        self.assertTrue(self.e.build_step(self.m,1,parts,dry_run=False)['valid'])

    def test_invalid_positions(self):
        for value in ((None,None,None),(0,None),(0,float('nan'),0)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                PlacementFilter(value)
        with self.assertRaises(ValueError):
            PositionPreference(raw=(0,None,0),semantic=(0,None,0))
        with self.assertRaises(ValueError):
            self.search(position_preference=PositionPreference(semantic=(0,None,0)))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class FlexiblePlacementMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mcp_null_and_soft_positions(self,call,session,ldraw):
        m=(await call('create_model',inventory={'65202':1,'71752':1}))['model_id']
        a=(await call('seed_part',model_id=m,expected_revision=0,part_id='65202'))['instance_id']
        args=dict(model_id=m,expected_revision=1,part_id='71752',anchor_id=a,quarter_turns=[0])
        r=await call('find_placements',**args,position_ldu=[0,16,-80])
        self.assertEqual(r['suggestions'][0]['position_ldu'],[0,0,-80])
        r=await call('find_placements',**args,position_ldu=[0,None,-80])
        self.assertEqual(r['candidates'][0]['position_ldu'],[0,0,-80])
        r=await call('find_construction_options',model_id=m,expected_revision=1,
            part={'part_id':'71752'},placement={'anchor_id':a,'quarter_turns':[0],
                'preferred_position_ldu':[0,16,-80]},limit=1)
        self.assertEqual(r['candidates'][0]['position_ldu'],[0,0,-80])
        r=await call('find_build_steps',model_id=m,expected_revision=1,parts=[
            {'ref':'seat','part':{'part_id':'71752'},'placement':{'anchor_id':a,
             'position_ldu':[0,None,-80],'quarter_turns':[0]}}])
        self.assertEqual(r['alternatives'][0]['parts'][0]['position_ldu'],[0,0,-80])
        await call('build_step',model_id=m,expected_revision=1,parts=[
            {'ref':'invalid','part_id':'71752','position_ldu':[0,None,-80]}],
            expect_error='validation error')
