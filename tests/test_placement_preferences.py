"""Soft ranking must prioritize actual candidates without bypassing mechanics."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.placement_report import quarter_turns
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, PlacementProposal, ProposalKind
from lego_engine.model_frame import ModelFrame
from lego_engine.relative_constraints import PlacementPreferences


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PlacementPreferencesTest(unittest.TestCase):
    def test_priority_before_budget_and_real_collision(self):
        with TemporaryDirectory() as cache:
            mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache))
            e = Engine(mechanics)
            model = e.create_model(allowed_parts=['3031','3024'])['model_id']
            anchor = e.seed_part(model,0,'3031')['instance_id']
            e.set_model_frame(model,1,ModelFrame(forward='-z',up='-y',right='+x'))
            back = e.find_placements(model,2,'3024',anchor_id=anchor,
                                     placement_filter=PlacementFilter(position_ldu=(10,-8,30),quarter_turns=[0]))
            self.assertTrue(back['candidates'],back)
            e.add_part(model,2,back['candidates'][0]['placement_id'])
            before = e.inspect_model(model)
            state = e._model(model,3)
            poses = list(mechanics.proposals('3024',[state.index.get(anchor)]))
            blocked = next(p for p in poses if p.translation == (10,-8,30) and quarter_turns(p) == 0)
            target = next(p for p in poses if p.translation == (10,-8,-30) and quarter_turns(p) == 0)
            self.assertEqual(mechanics.check('3024',blocked,state.index)[1],'rejected')
            self.assertEqual(mechanics.check('3024',target,state.index)[1],'verified')
            # Control enumeration only; both poses came from the real generator,
            # and every mechanical check uses the real validator.
            with patch.object(mechanics,'typed_proposals',side_effect=lambda *a,**kw: iter(
                    PlacementProposal(p, ProposalKind.TOP_STUD) for p in (blocked,target))):
                with patch('lego_engine.placement_search.MAX_POSES',1):
                    plain = e.find_placements(model,3,'3024',anchor_id=anchor)
                    self.assertFalse(plain['candidates'])
                    self.assertFalse(plain['complete'])
                    self.assertEqual(plain['diagnostic'],'search_incomplete')
                    self.assertEqual(plain['search']['checked'],1)
                    prefs = PlacementPreferences(region='front')
                    preferred = e.find_placements(model,3,'3024',anchor_id=anchor,preferences=prefs)
                    self.assertEqual(preferred['candidates'][0]['position_ldu'],target.translation)
                    self.assertEqual(preferred['truncated_by'],'pose_budget')
                    self.assertEqual(preferred['search']['checked'],1)
                    hard = e.find_placements(model,3,'3024',anchor_id=anchor,preferences=prefs,
                                             placement_filter=PlacementFilter(position_ldu=blocked.translation))
                    self.assertFalse(hard['candidates'])
                    self.assertTrue(hard['complete'])
                    self.assertEqual(hard['rejected'],{'collision':1})
                    self.assertEqual(hard['search']['filtered_by'],{'ldraw':1})
                    with patch('lego_engine.placement_search.MAX_PREFERENCE_PROPOSALS',1):
                        capped = e.find_placements(model,3,'3024',anchor_id=anchor,preferences=prefs)
                        self.assertFalse(capped['candidates'])
                        self.assertFalse(capped['complete'])
                        self.assertEqual(capped['truncated_by'],'proposal_budget')
                        self.assertEqual(capped['diagnostic'],'search_incomplete')
            self.assertEqual(e.inspect_model(model),before)
