"""Bounded backtracking, detached previews and atomic commit of mixed steps."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from mcp_test_support import MCPScenarioTestCase, mcp_scenario


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'),'Requires LDraw')
class StepSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache=TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics=Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def model(self):
        e=Engine(self.mechanics)
        m=e.create_model(color_inventory=[{'part_id':'3020','color':7,'quantity':1},
            {'part_id':'3024','color':4,'quantity':1},{'part_id':'3023b','color':4,'quantity':1}],
            owner='alice')['model_id']
        a=e.seed_part(m,0,'3020',7,owner='alice')['instance_id']
        return e,m,a

    def rows(self,a):
        return [{'ref':'first','part':{'category':'Plate','color':4},
                 'placement':{'anchor_id':a,'quarter_turns':[0]}},
                {'ref':'later','part_id':'3024','color':4,'position_ldu':[-10,-8,-10],
                 'quarter_turns':0,'anchor_id':a}]

    def test_backtracks_when_first_choice_blocks_next_and_is_atomic(self):
        e,m,a=self.model()
        rows=self.rows(a)
        before=e.inspect_model(m,owner='alice')
        first=e.find_construction_options(m,1,rows[0]['part'],rows[0]['placement'],owner='alice')['candidates'][0]
        self.assertEqual(first['position_ldu'],(0,-8,-10))
        state=e._model(m,1,owner='alice')
        cached=dict(state.candidates)
        result=e.find_build_steps(m,1,rows,limit=1,owner='alice')
        self.assertEqual(len(result['alternatives']),1,result)
        selected=result['alternatives'][0]['parts']
        self.assertNotEqual(selected[0]['position_ldu'],first['position_ldu'])
        self.assertGreater(result['rejected']['collision'],0)
        self.assertEqual(e.find_build_steps(m,1,rows,limit=1,owner='alice'),result)
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        self.assertEqual(state.candidates,cached)
        base,preview=e.build_step_preview_snapshot(m,1,[selected],owner='alice')
        self.assertEqual(base,before)
        self.assertEqual(len(preview[0]['pieces']),2)
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        real_check=self.mechanics.check
        def uncertain(part_id,pose,index,**kwargs):
            if pose.translation==tuple(selected[1]['position_ldu']):
                return (), 'unknown', (), ()
            return real_check(part_id,pose,index,**kwargs)
        with patch.object(self.mechanics,'check',side_effect=uncertain):
            fail=e.build_step(m,1,selected,dry_run=False,owner='alice')
        self.assertEqual(fail['diagnostic']['reason'],'collision_unknown')
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        applied=e.build_step(m,1,selected,dry_run=False,owner='alice')
        self.assertTrue(applied['valid'],applied)
        self.assertEqual(applied['revision'],2)
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            e.find_build_steps(m,1,rows,owner='alice')
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.find_build_steps(m,2,rows,owner='bob')

    def test_local_anchor_and_relative_reference(self):
        e,m,a=self.model()
        e.set_model_frame(m,1,ModelFrame('-z','-y','+x'),owner='alice')
        rows=[{'ref':'base','part_id':'3023b','color':4,'position_ldu':[0,-8,10],
               'anchor_id':a},
              {'ref':'top','part':{'part_id':'3024','color':4},'anchor_ref':'base',
               'placement':{'position_ldu':[10,-16,10],'quarter_turns':[0],
                  'constraints':{'relations':[{'reference_id':'ref:base','axis':'right',
                                                'offset_ldu':10}]}}}]
        result=e.find_build_steps(m,2,rows,owner='alice')
        self.assertTrue(result['alternatives'],result)
        selected=result['alternatives'][0]['parts']
        self.assertEqual(selected[1]['anchor_ref'],'base')
        validated=e.build_step(m,2,selected,owner='alice')
        self.assertTrue(validated['valid'],validated)
        self.assertIn({'ref':'base'},validated['parts'][1]['contacts'])
        rows[1]['anchor_ref']='future'
        with self.assertRaisesRegex(ValueError,'earlier part'):
            e.find_build_steps(m,2,rows,owner='alice')

    def test_global_budgets_and_no_verified_step(self):
        e,m,a=self.model()
        before=e.inspect_model(m,owner='alice')
        with patch.object(self.mechanics,'check',wraps=self.mechanics.check) as checked:
            result=e.find_build_steps(m,1,self.rows(a),
                budget={'max_checks':3,'max_proposals':8,'max_catalog_rows':3,'max_nodes':2,'max_part_rows':2},
                owner='alice')
        self.assertLessEqual(checked.call_count,3)
        self.assertLessEqual(result['search']['checked'],3)
        self.assertLessEqual(result['search']['proposals'],8)
        self.assertLessEqual(result['search']['catalog_rows'],3)
        self.assertLessEqual(result['search']['nodes'],2)
        self.assertLessEqual(result['search']['part_rows'],2)
        self.assertEqual(result['diagnostic']['reason'],'search_incomplete')
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        rows=[{'ref':'one','part_id':'3024','color':4,'position_ldu':[10,-8,10]},
              {'ref':'two','part_id':'3024','color':4,'position_ldu':[-10,-8,-10]}]
        result=e.find_build_steps(m,1,rows,owner='alice')
        self.assertTrue(result['complete'])
        self.assertEqual(result['diagnostic']['reason'],'no_verified_step')
        self.assertEqual(result['rejected']['insufficient_inventory'],1)
        with patch.object(self.mechanics,'check',return_value=((), 'unknown', (), ())):
            result=e.find_build_steps(m,1,rows[:1],owner='alice')
        self.assertEqual(result['rejected']['collision_unknown'],1)
        self.assertFalse(result['alternatives'])
        self.assertEqual(e.inspect_model(m,owner='alice'),before)

    def test_empty_seed_and_exact_step(self):
        e=Engine(self.mechanics)
        m=e.create_model(inventory={'3020':1,'3024':1})['model_id']
        rows=[{'ref':'base','part_id':'3020','position_ldu':[0,0,0]},
              {'ref':'top','part':{'part_id':'3024'},'anchor_ref':'base',
               'placement':{'position_ldu':[10,-8,10],'quarter_turns':[0]}}]
        result=e.find_build_steps(m,0,rows)
        self.assertTrue(result['alternatives'],result)
        self.assertEqual(e.inspect_model(m)['pieces'],[])
        self.assertTrue(e.build_step(m,0,result['alternatives'][0]['parts'],dry_run=False)['valid'])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'),'Requires LDraw')
class StepSearchMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mcp_search_preview_commit(self,call,session,ldraw):
        m=(await call('create_model',inventory={'3020':1,'3024':2}))['model_id']
        anchor=(await call('seed_part',model_id=m,expected_revision=0,part_id='3020'))['instance_id']
        r=await call('find_build_steps',model_id=m,expected_revision=1,parts=[
            {'ref':'one','part':{'part_id':'3024','color':4},
             'placement':{'anchor_id':anchor,'position_ldu':[10,-8,10],'quarter_turns':[0]}},
            {'ref':'two','part_id':'3024','color':4,'position_ldu':[10,-16,10],'anchor_ref':'one'}])
        self.assertTrue(r['alternatives'],r)
        parts=r['alternatives'][0]['parts']
        preview=await session.call_tool('preview_build_steps',arguments={
            'model_id':m,'expected_revision':1,'alternatives':[parts]})
        self.assertFalse(preview.isError,preview)
        self.assertTrue(any(c.type=='image' for c in preview.content))
        applied=await call('build_step',model_id=m,expected_revision=1,parts=parts,dry_run=False)
        self.assertTrue(applied['valid'],applied)
        self.assertEqual(applied['revision'],2)
        empty=(await call('create_model',inventory={'3020':1}))['model_id']
        preview=await session.call_tool('preview_build_steps',arguments={
            'model_id':empty,'expected_revision':0,'alternatives':[[
                {'ref':'seed','part_id':'3020','position_ldu':[0,0,0]}]]})
        self.assertFalse(preview.isError,preview)
        self.assertTrue(any(c.type=='image' for c in preview.content))
