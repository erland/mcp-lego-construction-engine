"""Cross-part intent search uses actual inventory and shared mechanical budgets."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConstructionOptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def model(self):
        e = Engine(self.mechanics)
        m = e.create_model(color_inventory=[
            {'part_id':'3020','color':7,'quantity':1},
            {'part_id':'3024','color':4,'quantity':1},
            {'part_id':'3024','color':1,'quantity':2},
            {'part_id':'3023b','color':4,'quantity':1}],owner='alice')['model_id']
        anchor = e.seed_part(m,0,'3020',7,owner='alice')['instance_id']
        return e,m,anchor

    def test_inventory_color_dimension_and_apply(self):
        e,m,anchor = self.model()
        before=e.inspect_model(m,owner='alice')
        part={'category':'Plate','color':4,'required_connections':['underside_stud_socket'],
              'min_size_ldu':[19,0,19],'max_size_ldu':[21,20,21]}
        placement={'anchor_id':anchor,'position_ldu':[10,-8,10],'quarter_turns':[0]}
        result=e.find_construction_options(m,1,part,placement,owner='alice')
        self.assertTrue(result['complete'],result)
        self.assertEqual(len(result['candidates']),1,result)
        choice=result['candidates'][0]
        self.assertEqual((choice['part_id'],choice['color'],choice['quantity_remaining']),('3024',4,1))
        self.assertEqual(choice['contacts'],(anchor,))
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        individual=e.find_placements(m,1,'3024',4,anchor_id=anchor,
            placement_filter=PlacementFilter(position_ldu=(10,-8,10),quarter_turns=[0]),owner='alice')
        self.assertEqual(choice['placement_id'],individual['candidates'][0]['placement_id'])
        preview=e.placement_preview_snapshot(m,1,[choice['placement_id']],owner='alice')
        self.assertEqual(preview[1][0]['pieces'][0]['color'],4)
        committed=e.add_part(m,1,choice['placement_id'],owner='alice')
        self.assertEqual(committed['revision'],2)
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            e.find_construction_options(m,1,part,placement,owner='alice')
        depleted=e.find_construction_options(m,2,part,placement,owner='alice')
        self.assertEqual(depleted['diagnostic'],'no_matching_parts')
        self.assertTrue(depleted['complete'])
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.find_construction_options(m,2,part,placement,owner='bob')

    def test_multi_part_equivalence_and_cache_only_shortlist(self):
        e,m,anchor=self.model()
        part={'category':'Plate','color':4}
        placement={'anchor_id':anchor,'position_ldu':[10,-8,10],'quarter_turns':[0]}
        expected={}
        for p in ('3024','3023b'):
            r=e.find_placements(m,1,p,4,anchor_id=anchor,
                placement_filter=PlacementFilter(position_ldu=(10,-8,10),quarter_turns=[0]),owner='alice')
            for c in r['candidates']:
                expected[c['placement_id']]=(p,4,c['position_ldu'],c['contacts'])
        state=e._model(m,1,owner='alice')
        state.candidates.clear()
        before=e.inspect_model(m,owner='alice')
        result=e.find_construction_options(m,1,part,placement,owner='alice')
        self.assertEqual({c['placement_id']:(c['part_id'],c['color'],c['position_ldu'],c['contacts'])
                          for c in result['candidates']},expected)
        self.assertEqual(set(state.candidates),set(expected))
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        # Multiple returned poses and colors, but only selected candidates cached.
        state.candidates.clear()
        short=e.find_construction_options(m,1,{'category':'Plate'},{'anchor_id':anchor},
                                          limit=1,owner='alice')
        self.assertEqual(len(short['candidates']),1)
        self.assertFalse(short['complete'])
        self.assertEqual(set(state.candidates),{short['candidates'][0]['placement_id']})
        again=e.find_construction_options(m,1,{'category':'Plate'},{'anchor_id':anchor},
                                          limit=1,owner='alice')
        self.assertEqual(short,again)

    def test_budget_and_no_match_mean_different_things(self):
        e,m,anchor=self.model()
        before=e.inspect_model(m,owner='alice')
        # Catalog cap can stop before it reaches any available matching row.
        result=e.find_construction_options(m,1,{'category':'Not a category'},budget={'max_catalog_rows':1},owner='alice')
        self.assertFalse(result['complete'])
        self.assertEqual(result['diagnostic'],'search_incomplete')
        self.assertEqual(result['search']['catalog_rows_seen'],1)
        self.assertIn('catalog_budget',result['search']['truncation_reasons'])
        result=e.find_construction_options(m,1,{'category':'Not a category'},owner='alice')
        self.assertTrue(result['complete'])
        self.assertEqual(result['diagnostic'],'no_matching_parts')
        result=e.find_construction_options(m,1,{'category':'Plate'},
            {'anchor_id':anchor,'position_ldu':[1000,1000,1000]},
            budget={'max_proposals':3,'max_checks':2},owner='alice')
        self.assertFalse(result['complete'])
        self.assertEqual(result['diagnostic'],'search_incomplete')
        self.assertEqual(result['search']['proposals_seen'],3)
        self.assertEqual(result['search']['checked'],0)
        self.assertIn('proposal_budget',result['search']['truncation_reasons'])
        result=e.find_construction_options(m,1,{'part_id':'3024','color':4},
            {'anchor_id':anchor,'position_ldu':[1000,1000,1000]},owner='alice')
        self.assertTrue(result['complete'])
        self.assertEqual(result['diagnostic'],'no_verified_placement')
        self.assertGreater(result['filtered_out'],0)
        with patch.object(self.mechanics,'check',wraps=self.mechanics.check) as checked:
            result=e.find_construction_options(m,1,{'category':'Plate'},{'anchor_id':anchor},
                budget={'max_checks':2,'max_proposals':256},owner='alice')
        self.assertLessEqual(checked.call_count,2)
        self.assertEqual(checked.call_count,result['search']['checked'])
        self.assertFalse(result['complete'])
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        state=e._model(m,1,owner='alice')
        self.assertEqual(set(state.candidates),{r['placement_id'] for r in result['candidates']})
        cap=e.find_construction_options(m,1,{'category':'Plate'},budget={'max_parts':1},owner='alice')
        self.assertIn('part_budget',cap['search']['truncation_reasons'])
        self.assertEqual(cap['search']['part_color_rows_selected'],1)

    def test_unlimited_requires_scope_and_frame_constraints(self):
        e=Engine(self.mechanics)
        m=e.create_model()['model_id']
        anchor=e.seed_part(m,0,'3020')['instance_id']
        with self.assertRaisesRegex(ValueError,'requires part_id'):
            e.find_construction_options(m,1,{})
        with self.assertRaisesRegex(ValueError,'reference frame'):
            e.find_construction_options(m,1,{'part_id':'3024'},{'position_frame_ldu':[10,8,-10]})
        e.set_model_frame(m,1,ModelFrame('-z','-y','+x'))
        result=e.find_construction_options(m,2,{'part_id':'3024','color':4},
            {'anchor_id':anchor,'position_frame_ldu':[10,8,-10],'quarter_turns_frame':[0],
             'preferences':{'region':'back'}})
        self.assertTrue(result['complete'],result)
        self.assertEqual(len(result['candidates']),1)
        self.assertEqual(result['candidates'][0]['position_ldu'],(10,-8,10))
        self.assertEqual(result['candidates'][0]['part_id'],'3024')
        self.assertEqual(result['candidates'][0]['color'],4)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConstructionOptionsMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mcp_combines_and_mounts(self, call, session, ldraw):
        m=(await call('create_model',inventory={'3020':1,'3024':1}))['model_id']
        anchor=(await seed_first(call, model_id=m,expected_revision=0,part_id='3020'))['instance_id']
        result=await call('find_construction_options',model_id=m,expected_revision=1,
            part={'category':'Plate','color':4},placement={'anchor_id':anchor,
              'position_ldu':[10,-8,10],'quarter_turns':[0]})
        self.assertTrue(result['complete'],result)
        c=result['candidates'][0]
        self.assertEqual(c['part_id'],'3024')
        self.assertEqual(c['color'],4)
        result=await call('add_part',model_id=m,expected_revision=1,placement_id=c['placement_id'])
        self.assertEqual(result['revision'],2)
