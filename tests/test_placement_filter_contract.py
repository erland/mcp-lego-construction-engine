"""Characterize the shared search/diagnosis contract before refactoring."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.connect import Pose
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, ROTATIONS, PlacementProposal, ProposalKind
from lego_engine.model_frame import FrameFilter, ModelFrame
from lego_engine.placement_intent import AnchorIntent
from lego_engine.relative_constraints import RelativeConstraints


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PlacementFilterContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.engine = Engine(self.mechanics)
        self.model = self.engine.create_model(inventory={'3020':1, '3024':2})['model_id']
        self.anchor = self.engine.seed_part(self.model, 0, '3020')['instance_id']
        self.engine.set_model_frame(self.model, 1, ModelFrame('-z','-y','+x'))
        self.pose = Pose.from_ldraw((10,-8,10), ROTATIONS[0])

    def constraints(self, offset):
        return RelativeConstraints(relations=[{
            'reference_id':self.anchor, 'axis':'right', 'offset_ldu':offset}])

    def search(self, **filters):
        with patch.object(self.mechanics, 'typed_proposals', side_effect=lambda *a, **k: iter(
                [PlacementProposal(self.pose, ProposalKind.TOP_STUD)])):
            return self.engine.find_placements(self.model,2,'3024',anchor_id=self.anchor,**filters)

    def diagnose(self, **filters):
        return self.engine.diagnose_placement(self.model,2,'3024',anchor_id=self.anchor,
            position_ldu=self.pose.translation, rotation_ldraw=self.pose.rotation, **filters)

    def test_combined_filters_share_success_metadata(self):
        filters = {
            'placement_filter':PlacementFilter(position_ldu=(10,-8,10),quarter_turns=[0]),
            'frame_filter':FrameFilter(position=(10,8,-10),turns=[0]),
            'anchor_intent':AnchorIntent(quarter_turns=(0,)),
            'constraints':self.constraints(10),
        }
        before = self.engine.inspect_model(self.model)
        found = self.search(**filters)
        self.assertTrue(found['complete'],found)
        self.assertEqual(found['filtered_out'],0)
        self.assertEqual(found['search']['checked'],1)
        self.assertEqual(len(found['candidates']),1)
        candidate = found['candidates'][0]
        diag = self.diagnose(**filters)
        self.assertTrue(diag['valid'],diag)
        self.assertEqual(diag['filtered_by'],[])
        for key in ('position_ldu','rotation_ldraw','contacts','anchor_alignment','constraints'):
            self.assertEqual(candidate[key],diag[key],key)
        self.assertEqual(self.engine.inspect_model(self.model),before)

    def test_search_first_failure_diagnosis_all_failures_in_order(self):
        filters = {
            'placement_filter':PlacementFilter(position_ldu=(30,-8,10)),
            'frame_filter':FrameFilter(position=(30,8,-10)),
            'anchor_intent':AnchorIntent(quarter_turns=(1,)),
            'constraints':self.constraints(30),
        }
        # The exact position is mechanically good despite failing all filters.
        diag = self.diagnose(**filters)
        self.assertEqual(diag['filtered_by'],['ldraw','frame','anchor','constraints'])
        self.assertEqual(diag['reasons'],['hard_filter'])
        self.assertEqual(diag['mechanical_status'],'verified')
        self.assertNotIn('anchor_alignment',diag)
        self.assertNotIn('constraints',diag)
        for key, label in zip(tuple(filters), ('ldraw','frame','anchor','constraints')):
            found = self.search(**filters)
            self.assertEqual(found['search']['filtered_by'],{label:1})
            self.assertEqual(found['search']['checked'],0)
            self.assertEqual(found['diagnostic'],'all_proposals_filtered')
            del filters[key]
        mixed = self.diagnose(placement_filter=PlacementFilter(quarter_turns=[1]),
                              anchor_intent=AnchorIntent(quarter_turns=(0,)),
                              constraints=self.constraints(10))
        self.assertEqual(mixed['filtered_by'],['ldraw'])
        self.assertIn('anchor_alignment',mixed)
        self.assertIn('constraints',mixed)

    def test_mechanical_reason_detail_depends_on_evidence_and_operation(self):
        # A conservative fallback collision is counted in ordinary search,
        # but not called a verified solid collision by exact diagnostics.
        def fallback(*args, evidence=None, **kwargs):
            if evidence is not None:
                evidence['blocking_collision'] = {'geometry_basis':'slab_fallback'}
            return (), 'rejected', (), ()
        with patch.object(self.mechanics,'check',side_effect=fallback):
            self.assertEqual(self.search()['rejected'],{'collision':1})
            self.assertEqual(self.diagnose()['reasons'],['collision_unknown'])
            with patch.object(self.mechanics,'typed_proposals',side_effect=lambda *a, **k: iter(
                    [PlacementProposal(self.pose, ProposalKind.TOP_STUD)])):
                exact = self.diagnose(suggestion_radius_ldu=1)
            self.assertEqual(exact['suggestion_search']['rejected'],{'collision_unknown':1})
        def missing(*args, evidence=None, **kwargs):
            if evidence is not None:
                evidence['contact_check'] = 'required_anchor_contact_missing'
            return (), 'verified', (), ()
        with patch.object(self.mechanics,'check',side_effect=missing):
            self.assertEqual(self.search()['rejected'],{'no_free_contact':1})
            self.assertEqual(self.diagnose()['reasons'],['required_anchor_contact_missing'])
