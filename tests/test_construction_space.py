"""Model-wide spatial policy and named full-bounds placement targets."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose
from lego_engine.construction_space import ConstructionSpace, violation
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartTransform, PartReplacement
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

FRAME = ModelFrame('-z','-y','+x')
SPACE = {'envelope':[[-40,-8,-20],[40,24,20]],
         'reserved':[{'name':'driver','bounds_frame_ldu':[[0,4,-20],[20,24,0]]}],
         'regions':[{'name':'rear','bounds_frame_ldu':[[-20,0,0],[0,12,20]]}]}
BLOCKED = (10,-8,10)
ALLOWED = (-10,-8,-10)


class SpaceGeometryTest(unittest.TestCase):
    def test_strict_boxes_touching_and_unknown_bounds(self):
        for invalid in (
            {'envelope':[[0,0,0],[1,1,0]]},
            {'envelope':[[0,0,0],[1,1,float('inf')]]},
            {'reserved':[{'name':'a','bounds_frame_ldu':[[0,0,0],[1,1,1]]}],
             'regions':[{'name':'a','bounds_frame_ldu':[[0,0,0],[1,1,1]]}]}
        ):
            with self.assertRaises(ValueError):
                ConstructionSpace.model_validate(invalid)
        space=ConstructionSpace.model_validate(SPACE)
        self.assertEqual(violation(space,FRAME,Pose(),None)['reason'],'construction_bounds_unknown')
        self.assertIsNone(violation(space,FRAME,Pose(),((-40,-4,-20),(40,8,20))))
        self.assertEqual(violation(space,FRAME,Pose(),((-41,-4,-20),(40,8,20)))['reason'],
                         'outside_construction_envelope')


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'),'Requires LDraw')
class ConstructionSpaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache=TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics=Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def model(self):
        e=Engine(self.mechanics)
        m=e.create_model(inventory={'3020':1,'3024':4,'3023b':2,'3005':2},owner='alice')['model_id']
        a=e.seed_part(m,0,'3020',owner='alice')['instance_id']
        e.set_model_frame(m,1,FRAME,owner='alice')
        return e,m,a

    def test_policy_lifecycle_and_exact_search(self):
        e,m,a=self.model()
        old=e.find_placements(m,2,'3024',anchor_id=a,owner='alice')['candidates'][0]
        before=e.inspect_model(m,owner='alice')
        bad=e.set_construction_space(m,2,{'envelope':[[-10,-8,-10],[10,24,10]]},owner='alice')
        self.assertFalse(bad['valid'])
        self.assertEqual(bad['violations'][0]['instance_id'],a)
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        self.assertEqual(e.set_construction_space(m,2,SPACE,owner='alice')['revision'],3)
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            e.add_part(m,2,old['placement_id'],owner='alice')
        with self.assertRaisesRegex(ValueError,'Unknown placement'):
            e.add_part(m,3,old['placement_id'],owner='alice')
        with self.assertRaisesRegex(ValueError,'Clear construction space'):
            e.set_model_frame(m,3,ModelFrame('+x','-y','+z'),owner='alice')
        blocked=e.find_placements(m,3,'3024',anchor_id=a,placement_filter=PlacementFilter(
            position_ldu=BLOCKED,quarter_turns=[0]),owner='alice')
        self.assertFalse(blocked['candidates'])
        self.assertGreater(blocked['search']['filtered_by']['reserved_volume_overlap'],0)
        diag=e.diagnose_placement(m,3,'3024',position_ldu=BLOCKED,owner='alice')
        self.assertEqual(diag['construction_space_violation']['volume'],'driver')
        self.assertFalse(diag['valid'])
        r=e.find_construction_options(m,3,{'part_id':'3024'},{'anchor_id':a,'construction_region':'rear',
            'quarter_turns':[0]},owner='alice')
        self.assertEqual([x['position_ldu'] for x in r['candidates']],[ALLOWED])
        with self.assertRaisesRegex(ValueError,'Unknown construction_region'):
            e.find_construction_options(m,3,{'part_id':'does-not-exist'},{'construction_region':'missing'},owner='alice')
        e.add_part(m,3,r['candidates'][0]['placement_id'],owner='alice')
        current=e.inspect_model(m,owner='alice')
        snapshot=json.loads(json.dumps(e._snapshot(e._model(m,owner='alice'))))
        e.models[m]=e._restore('alice',4,snapshot)
        self.assertEqual(e.inspect_model(m,owner='alice'),current)
        clone=e.duplicate_model(m,4,owner='alice')['model_id']
        self.assertEqual(e.inspect_model(clone,owner='alice')['construction_space'],current['construction_space'])
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.set_construction_space(m,4,None,owner='bob')
        self.assertEqual(e.set_construction_space(m,4,None,owner='alice')['revision'],5)
        self.assertNotIn('construction_space',e.inspect_model(m,owner='alice'))

    def test_atomic_step_and_edits(self):
        e,m,a=self.model()
        e.set_construction_space(m,2,SPACE,owner='alice')
        before=e.inspect_model(m,owner='alice')
        rows=[{'ref':'good','part_id':'3024','position_ldu':ALLOWED,'construction_region':'rear'},
              {'ref':'bad','part_id':'3024','position_ldu':BLOCKED}]
        failed=e.build_step(m,3,rows,dry_run=False,owner='alice')
        self.assertEqual(failed['diagnostic']['reason'],'reserved_volume_overlap')
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        search=e.find_build_steps(m,3,[{'ref':'good','part':{'part_id':'3024'},
              'placement':{'anchor_id':a,'construction_region':'rear','quarter_turns':[0]}}],
              owner='alice')
        self.assertTrue(search['alternatives'],search)
        parts=search['alternatives'][0]['parts']
        self.assertEqual(parts[0]['construction_region'],'rear')
        result=e.build_step(m,3,parts,dry_run=False,owner='alice')
        instance=result['parts'][0]['instance_id']
        current=e.inspect_model(m,owner='alice')
        moved=e.transform_parts(m,4,[PartTransform(instance_id=instance,translate_frame_ldu=(20,0,-20))],
                                owner='alice')
        self.assertEqual(moved['diagnostic']['reason'],'reserved_volume_overlap')
        # A taller replacement extends beyond this narrowed envelope.
        tight={**SPACE,'envelope':[[-40,-8,-20],[40,12,20]]}
        e.set_construction_space(m,4,tight,owner='alice')
        current=e.inspect_model(m,owner='alice')
        replacement=e.replace_parts(m,5,[PartReplacement(instance_id=instance,part_id='3005')],owner='alice')
        self.assertEqual(replacement['diagnostic']['reason'],'outside_construction_envelope')
        self.assertEqual(e.inspect_model(m,owner='alice'),current)
        e.undo(m,5,owner='alice')
        self.assertEqual(len(e.inspect_model(m,owner='alice')['pieces']),1)

    def test_global_policy_on_seed_pair_and_submodel(self):
        e,m,a=self.model()
        child=e.create_submodel(m,2,owner='alice')['model_id']
        e.seed_part(child,0,'3024',owner='alice')
        # Make the envelope so tight that no addition can protrude above the seed.
        tight={'envelope':[[-40,-8,-20],[40,4,20]]}
        e.set_construction_space(m,2,tight,owner='alice')
        before=e.inspect_model(m,owner='alice')
        result=e.find_submodel_placements(m,3,child,1,a,owner='alice')
        self.assertFalse(result['candidates'],result)
        self.assertGreater(result['rejected']['outside_construction_envelope'],0)
        pair=e.find_symmetric_placements(m,3,'3024',a,mirror_axis='x',owner='alice')
        self.assertFalse(pair['candidates'],pair)
        self.assertGreater(pair['rejected']['outside_construction_envelope'],0)
        self.assertEqual(e.inspect_model(m,owner='alice'),before)
        new=e.create_model(owner='alice')['model_id']
        e.set_model_frame(new,0,FRAME,owner='alice')
        e.set_construction_space(new,1,{'envelope':[[0,0,0],[1,1,1]]},owner='alice')
        with self.assertRaisesRegex(ValueError,'outside_construction_envelope'):
            e.seed_part(new,2,'3020',owner='alice')
        self.assertEqual(e.inspect_model(new,owner='alice')['pieces'],[])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'),'Requires LDraw')
class ConstructionSpaceMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mcp_policy_search_commit_clear(self,call,session,ldraw):
        m=(await call('create_model',inventory={'3020':1,'3024':2}))['model_id']
        a=(await seed_first(call, model_id=m,expected_revision=0,part_id='3020'))['instance_id']
        await call('set_model_frame',model_id=m,expected_revision=1,forward='-z',up='-y',right='+x')
        r=await call('set_construction_space',model_id=m,expected_revision=2,space=SPACE)
        self.assertTrue(r['applied'],r)
        r=await call('find_placements',model_id=m,expected_revision=3,part_id='3024',anchor_id=a,
                     construction_region='rear',quarter_turns=[0])
        self.assertEqual([x['position_ldu'] for x in r['candidates']],[list(ALLOWED)])
        await call('add_part',model_id=m,expected_revision=3,placement_id=r['candidates'][0]['placement_id'])
        r=await call('inspect_model',model_id=m,expected_revision=4)
        self.assertEqual(r['construction_space'],SPACE)
        await call('set_construction_space',model_id=m,expected_revision=4,space=None)
