"""Opt-in search and pose explanations, with the original validator and budgets."""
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
class SearchDiagnosticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_multiple_blockers_and_extra_budget(self):
        e = Engine(self.mechanics)
        m = e.create_model(inventory={'3020':1,'3024':2,'3023':1})['model_id']
        anchor = e.seed_part(m,0,'3020')['instance_id']
        blockers = []
        for revision,x in [(1,-10),(2,10)]:
            found = e.find_placements(m,revision,'3024',anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=(x,-8,-10),quarter_turns=[0]))
            blockers.append(e.add_part(m,revision,found['candidates'][0]['placement_id'])['instance_id'])
        before = e.inspect_model(m)
        candidates = dict(e._model(m,3).candidates)
        args = dict(position_ldu=(-10,-8,0))
        ordinary = e.diagnose_placement(m,3,'3023',**args)
        limited = e.diagnose_placement(m,3,'3023',**args,diagnostic_blocker_budget=1)
        full = e.diagnose_placement(m,3,'3023',**args,diagnostic_blocker_budget=8)
        self.assertEqual(full['reasons'],ordinary['reasons'])
        self.assertEqual(full['evidence']['blocking_collision'],ordinary['evidence']['blocking_collision'])
        self.assertFalse(limited['evidence']['collision_scan_complete'])
        self.assertEqual(limited['evidence']['extra_collision_checks'],1)
        self.assertTrue(full['evidence']['collision_scan_complete'])
        self.assertEqual({r['instance_id'] for r in full['evidence']['collision_blockers']},
                         {anchor,*blockers})
        self.assertEqual(e.inspect_model(m),before)
        self.assertEqual(e._model(m,3).candidates,candidates)
        direct = e.find_placements(m,3,'3023',anchor_id=anchor)
        old_candidates = dict(e._model(m,3).candidates)
        explained = e.find_placements(m,3,'3023',anchor_id=anchor,diagnostic_limit=4)
        info = explained.pop('explanation')
        self.assertEqual(explained,direct)
        self.assertEqual(e._model(m,3).candidates,old_candidates)
        self.assertTrue(any(x['stage']=='mechanical' and x['diagnosis']['evidence']['collision_blockers']
                            for x in info['examples']))
        self.assertLessEqual(len(info['examples']),4)

    def test_budget_limit_inventory_and_incompatible_kinds(self):
        e = Engine(self.mechanics)
        m = e.create_model(inventory={'3020':1,'3024':1,'2780':1,'3023':0})['model_id']
        a = e.seed_part(m,0,'3020')['instance_id']
        with patch('lego_engine.placement_search.MAX_POSES',1):
            result = e.find_placements(m,1,'3024',anchor_id=a,diagnostic_limit=2)
            self.assertTrue(result['explanation']['work_budget_exhausted'])
            self.assertFalse(result['complete'])
        result = e.find_placements(m,1,'3024',anchor_id=a,limit=1,diagnostic_limit=2)
        self.assertFalse(result['complete'])
        self.assertFalse(result['explanation']['work_budget_exhausted'])
        stock = e.find_placements(m,1,'3023',anchor_id=a,diagnostic_limit=2)
        self.assertEqual(stock['explanation']['outcome'],'insufficient_inventory')
        self.assertEqual(stock['explanation']['examples'],[])
        no_mate = e.find_placements(m,1,'2780',anchor_id=a,diagnostic_limit=2)
        self.assertEqual(no_mate['explanation']['outcome'],'no_proposals')
        self.assertEqual(no_mate['explanation']['anchor_profiles']['profiles'][0]['kind_compatibility'],
                         'no_registered_compatible_kinds')
        with self.assertRaises(ValueError):
            e.find_placements(m,1,'3024',diagnostic_limit=7)
        with self.assertRaises(ValueError):
            e.diagnose_placement(m,1,'3024',position_ldu=(0,0,0),diagnostic_blocker_budget=33)

    def test_required_occupied_connector_observation_and_unknown_geometry(self):
        e = Engine(self.mechanics)
        m = e.create_model(inventory={'3020':1,'3024':2})['model_id']
        a = e.seed_part(m,0,'3020')['instance_id']
        pos = (-10,-8,-10)
        ordinary = e.diagnose_placement(m,1,'3024',position_ldu=pos)
        index = ordinary['evidence']['matched_connections'][0]['existing_connector_index']
        target = e.inspect_model(m,include_connectors=True)['pieces'][0]
        connector = next(c for c in target['connectors'] if c['connector_id']==f'c{index+1}')
        req = [{'target_instance_id':a,'target_connector_id':connector['connector_id'],
                'target_profile_version':connector['profile_version']}]
        found = e.find_placements(m,1,'3024',connector_requirements=req,
                                 placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
        e.add_part(m,1,found['candidates'][0]['placement_id'])
        result = e.diagnose_placement(m,2,'3024',position_ldu=pos,connector_requirements=req,
                                      diagnostic_blocker_budget=3)
        self.assertFalse(result['valid'])
        row = result['explanation']['connector_observations']['observations'][0]
        self.assertEqual(row['connector_id'],connector['connector_id'])
        self.assertEqual(row['occupancy'],'occupied')
        self.assertEqual(row['profile_version'],connector['profile_version'])
        other = e.create_model(allowed_parts=['3020','3024'])['model_id']
        e.seed_part(other,0,'3020')
        get = self.mechanics.solids.get
        name = self.mechanics.info('3024').name
        with patch.object(self.mechanics.solids,'get',side_effect=lambda n:None if n==name else get(n)):
            plain = e.diagnose_placement(other,1,'3024',position_ldu=(-10,0,-10))
            detailed = e.diagnose_placement(other,1,'3024',position_ldu=(-10,0,-10),diagnostic_blocker_budget=3)
            self.assertEqual(plain['reasons'],detailed['reasons'])
            self.assertIn('collision_unknown',detailed['reasons'])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SearchDiagnosticsMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_filter_examples_and_verified_correction(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model',inventory={'3020':1,'3024':1}))['model_id']}
        anchor = (await seed_first(call, **ref,expected_revision=0,part_id='3020'))['instance_id']
        await call('set_model_frame',**ref,expected_revision=1,forward='-z',up='-y',right='+x')
        args = {**ref,'expected_revision':2}
        before = await call('inspect_model',**args)
        search_args = {**args,'part_id':'3024','anchor_id':anchor,'position_frame_ldu':[10,9,-10],'quarter_turns':[0]}
        plain = await call('find_placements',**search_args)
        detail = await call('find_placements',**search_args,diagnostic_limit=2)
        explanation = detail.pop('explanation')
        self.assertEqual(detail,plain)
        self.assertEqual(explanation['outcome'],'all_proposals_filtered')
        example = explanation['examples'][0]['diagnosis']
        self.assertFalse(example['valid'])
        self.assertFalse(example['explanation']['filter_details']['frame']['position']['matched'])
        correction = explanation['advisory_corrections'][0]
        self.assertEqual(correction['delta_frame_ldu'],[0,-1,0])
        self.assertEqual(correction['requires_explicit_filter_change'],'position_frame_ldu')
        self.assertNotIn('placement_id',correction)
        exact = await call('diagnose_placement',**args,part_id='3024',anchor_id=anchor,
                           position_frame_ldu=[10,9,-10],suggestion_radius_ldu=4,diagnostic_blocker_budget=2)
        self.assertFalse(exact['valid'])
        self.assertEqual(exact['explanation']['corrections'][0]['delta_frame_ldu'],[0,-1,0])
        self.assertEqual(await call('inspect_model',**args),before)
