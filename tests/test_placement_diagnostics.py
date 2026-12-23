"""Read-only evidence from the production mechanical placement validator."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PlacementDiagnosticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_exact_pose_and_commit_agree_without_mutation(self):
        e = Engine(self.mechanics)
        m = e.create_model(inventory={'3020':1,'3024':2})['model_id']
        a = e.seed_part(m,0,'3020')['instance_id']
        e.set_model_frame(m,1,ModelFrame(forward='-z',up='-y',right='+x'))
        before = e.inspect_model(m)
        candidates = dict(e._model(m,2).candidates)
        good = e.diagnose_placement(m,2,'3024',position_frame_ldu=(10,8,-10),anchor_id=a)
        self.assertTrue(good['valid'],good)
        self.assertEqual(good['position_ldu'],(10,-8,10))
        self.assertEqual(good['evidence']['matched_connections'][0]['instance_id'],a)
        bad = e.diagnose_placement(m,2,'3024',position_ldu=(10,0,10),anchor_id=a,suggestion_radius_ldu=40)
        self.assertEqual(bad['reasons'],['collision'])
        blocker = bad['evidence']['blocking_collision']
        self.assertEqual(blocker['instance_id'],a)
        self.assertEqual(blocker['geometry_basis'],'solid_overlap')
        self.assertGreater(blocker['raw_overlap_depth_ldu'],0)
        self.assertFalse(bad['evidence']['collision_scan_complete'])
        self.assertEqual(bad['suggestions'][0]['position_ldu'],good['position_ldu'])
        for suggestion in bad['suggestions']:
            self.assertNotIn('placement_id',suggestion)
            self.assertLessEqual(suggestion['distance_ldu'],40)
            self.assertTrue(e.diagnose_placement(m,2,'3024',position_ldu=suggestion['position_ldu'],
                            rotation_ldraw=suggestion['rotation_ldraw'],anchor_id=a)['valid'])
        disconnected = e.diagnose_placement(m,2,'3024',position_ldu=(10,-50,10))
        self.assertEqual(disconnected['reasons'],['no_free_contact'])
        filtered = e.diagnose_placement(m,2,'3024',position_ldu=(10,-8,10),suggestion_radius_ldu=40,
                       placement_filter=PlacementFilter(bounds_ldu=((100,-100,-100),(200,100,100))))
        self.assertEqual(filtered['reasons'],['hard_filter'])
        self.assertEqual(filtered['mechanical_status'],'verified')
        self.assertEqual(filtered['filtered_by'],['ldraw'])
        self.assertFalse(filtered['suggestions'])
        self.assertGreater(filtered['suggestion_search']['search']['filtered_by']['ldraw'],0)
        with patch('lego_engine.placement_search.MAX_POSES',1):
            limited = e.diagnose_placement(m,2,'3024',position_ldu=(10,0,10),suggestion_radius_ldu=40)
        self.assertEqual(limited['suggestion_search']['truncated_by'],'pose_budget')
        self.assertFalse(limited['suggestion_search']['complete'])
        self.assertEqual(e.inspect_model(m),before)
        self.assertEqual(e._model(m,2).candidates,candidates)
        found = e.find_placements(m,2,'3024',anchor_id=a,
                placement_filter=PlacementFilter(position_ldu=good['position_ldu'],quarter_turns=[0]))
        self.assertEqual(found['candidates'][0]['contacts'],good['contacts'])
        self.assertEqual(e.add_part(m,2,found['candidates'][0]['placement_id'])['revision'],3)

    def test_missing_solid_is_not_a_verified_collision(self):
        e = Engine(self.mechanics)
        m = e.create_model(allowed_parts=['3020','3024'])['model_id']
        e.seed_part(m,0,'3020')
        part_name = self.mechanics.info('3024').name
        get = self.mechanics.solids.get
        with patch.object(self.mechanics.solids,'get',side_effect=lambda name: None if name == part_name else get(name)):
            result = e.diagnose_placement(m,1,'3024',position_ldu=(-10,0,-10))
        self.assertFalse(result['valid'],result)
        self.assertIn('collision_unknown',result['reasons'])
        self.assertNotIn('collision',result['reasons'])

    def test_refined_overlap_is_not_blocking(self):
        e = Engine(self.mechanics)
        m = e.create_model(allowed_parts=['3022','50943'])['model_id']
        e.seed_part(m,0,'3022')
        result = e.diagnose_placement(m,1,'50943',position_ldu=(0,-32,0))
        self.assertTrue(result['valid'],result)
        self.assertTrue(any(p['status']=='cleared_by_refinement' and p['refinement']=='seated_stud_cavity'
                            for p in result['evidence']['collision_pairs']))
        self.assertNotIn('blocking_collision',result['evidence'])

    def test_invalid_args_and_inventory(self):
        e = Engine(self.mechanics)
        m = e.create_model(inventory={'3020':1,'3024':0})['model_id']
        e.seed_part(m,0,'3020')
        result = e.diagnose_placement(m,1,'3024',position_ldu=(10,-8,10))
        self.assertEqual(result['reasons'],['insufficient_inventory'])
        self.assertEqual(result['mechanical_status'],'verified')
        with self.assertRaises(ValueError):
            e.diagnose_placement(m,1,'3024',position_ldu=(10,-8,10),rotation_ldraw=(1,0,0,0,1,0,0,0,-1))
        with self.assertRaises(ValueError):
            e.diagnose_placement(m,1,'3024',position_ldu=(10,-8,10),position_frame_ldu=(10,8,-10))
