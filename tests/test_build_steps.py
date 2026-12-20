"""Atomic exact-pose steps across engine, persistence, MPD and MCP."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartReplacement
from mcp_test_support import MCPScenarioTestCase, mcp_scenario


def rows():
    return [
        {'ref':'base','part_id':'3020','color':7,'position_ldu':[0,0,0]},
        {'ref':'middle','part_id':'3024','color':4,'position_ldu':[10,-8,10],'anchor_ref':'base'},
        {'ref':'top','part_id':'3024','color':4,'position_ldu':[10,-16,10],'anchor_ref':'middle'},
    ]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BuildStepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_validate_save_restore_copy_edit_and_undo(self):
        e = Engine(self.mechanics)
        m = e.create_model(color_inventory=[{'part_id':'3020','color':7,'quantity':1},
            {'part_id':'3024','color':4,'quantity':2},{'part_id':'3024','color':1,'quantity':1}],owner='alice')['model_id']
        initial = e.inspect_model(m,owner='alice')
        preview = e.build_step(m,0,rows(),owner='alice')
        self.assertTrue(preview['valid'],preview)
        self.assertFalse(preview['applied'])
        self.assertNotIn('instance_id',preview['parts'][0])
        self.assertEqual(preview['parts'][2]['contacts'],[{'ref':'middle'}])
        self.assertEqual(e.inspect_model(m,owner='alice'),initial)
        result = e.build_step(m,0,rows(),dry_run=False,owner='alice')
        self.assertTrue(result['applied'],result)
        self.assertEqual(result['revision'],1)
        ids = [r['instance_id'] for r in result['parts']]
        self.assertEqual(e.export_model(m,1,owner='alice')['mpd'].count('0 STEP'),0)
        state = e._model(m,1,owner='alice')
        snapshot = json.loads(json.dumps(e._snapshot(state)))
        e.models[m] = e._restore('alice',1,snapshot)
        restored = e.inspect_model(m,owner='alice')
        self.assertEqual({p['build_step_id'] for p in restored['pieces']},{result['build_step_id']})
        clone = e.duplicate_model(m,1,owner='alice')['model_id']
        copied = e.inspect_model(clone,owner='alice')
        self.assertNotEqual(copied['pieces'][0]['build_step_id'],result['build_step_id'])
        self.assertEqual(e.export_model(clone,0,owner='alice')['mpd'].count('0 STEP'),0)
        self.assertTrue(e.replace_parts(m,1,[PartReplacement(instance_id=ids[-1],color=1)],owner='alice')['applied'])
        self.assertEqual(e.undo(m,2,owner='alice')['undone'],'replacement')
        undone = e.undo(m,3,owner='alice')
        self.assertEqual(undone['instance_ids'],ids)
        self.assertEqual(undone['undone'],'build_step')
        self.assertEqual(e.inspect_model(m,owner='alice'),{**initial,'revision':4})
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            e.build_step(m,0,rows(),dry_run=False,owner='alice')
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.build_step(m,4,rows(),dry_run=False,owner='bob')

    def test_atomic_failure_and_candidate_cache_unchanged(self):
        e=Engine(self.mechanics)
        m=e.create_model(inventory={'3020':1,'3024':1})['model_id']
        base=e.seed_part(m,0,'3020')['instance_id']
        e.find_placements(m,1,'3024',anchor_id=base)
        state=e._model(m,1)
        candidates=dict(state.candidates)
        before=e.inspect_model(m)
        parts=rows()[1:]
        parts[0]={**parts[0],'anchor_ref':None,'anchor_id':base}
        fail=e.build_step(m,1,parts,dry_run=False)
        self.assertEqual(fail['diagnostic']['reason'],'insufficient_inventory')
        self.assertEqual(fail['diagnostic']['ref'],'top')
        self.assertEqual(e.inspect_model(m),before)
        self.assertEqual(state.candidates,candidates)
        bad=[{**parts[0],'position_ldu':[10,0,10]}]
        fail=e.build_step(m,1,bad,dry_run=False)
        self.assertEqual(fail['diagnostic']['reason'],'collision')
        self.assertEqual(e.inspect_model(m),before)
        bad=[{**parts[0],'anchor_ref':'future','anchor_id':None}]
        with self.assertRaisesRegex(ValueError,'earlier part'):
            e.build_step(m,1,bad,dry_run=False)
        self.assertEqual(e.inspect_model(m),before)
        # With enough stock the second pose must still be checked, and a
        # rejected/unknown second placement must never leave the first mounted.
        other=e.create_model(inventory={'3020':1,'3024':2})['model_id']
        empty=e.inspect_model(other)
        collision_rows=rows()
        collision_rows[2]={**collision_rows[2],'position_ldu':[10,-8,10]}
        fail=e.build_step(other,0,collision_rows,dry_run=False)
        self.assertEqual(fail['diagnostic']['ref'],'top')
        self.assertEqual(fail['diagnostic']['reason'],'collision')
        self.assertEqual(e.inspect_model(other),empty)
        real_check=self.mechanics.check
        def uncertain(part_id,pose,index,**kwargs):
            if pose.translation == (10,-16,10):
                return (), 'unknown', (), ()
            return real_check(part_id,pose,index,**kwargs)
        with patch.object(self.mechanics,'check',side_effect=uncertain):
            fail=e.build_step(other,0,rows(),dry_run=False)
        self.assertEqual(fail['diagnostic']['reason'],'collision_unknown')
        self.assertEqual(e.inspect_model(other),empty)
        reflected=rows()
        reflected[1]['rotation_ldraw']=[1,0,0,0,1,0,0,0,-1]
        with self.assertRaisesRegex(ValueError,'proper orthonormal'):
            e.build_step(other,0,reflected,dry_run=False)
        self.assertEqual(e.inspect_model(other),empty)

    def test_frame_and_mixed_legacy_steps(self):
        e=Engine(self.mechanics)
        m=e.create_model()['model_id']
        a=e.seed_part(m,0,'3020')['instance_id']
        e.set_model_frame(m,1,ModelFrame('-z','-y','+x'))
        parts=[{'ref':'a','part_id':'3024','position_frame_ldu':[10,8,-10],
                'quarter_turns_frame':0,'anchor_id':a},
               {'ref':'b','part_id':'3024','position_frame_ldu':[10,16,-10],
                'quarter_turns_frame':0,'anchor_ref':'a'}]
        result=e.build_step(m,2,parts,dry_run=False)
        self.assertTrue(result['valid'],result)
        self.assertEqual(result['parts'][0]['position_ldu'],(10,-8,10))
        self.assertEqual(e.export_model(m,3)['mpd'].count('0 STEP'),1)
        self.assertEqual(len(e.undo(m,3)['instance_ids']),2)
        self.assertEqual(len(e.inspect_model(m)['pieces']),1)

    def test_nested_draft_step_groups_preserved(self):
        e=Engine(self.mechanics)
        m=e.create_model()['model_id']
        anchor=e.seed_part(m,0,'3031')['instance_id']
        draft=e.create_submodel(m,1)['model_id']
        parts=[{'ref':'a','part_id':'3023','position_ldu':[0,0,0]},
               {'ref':'b','part_id':'3024','position_ldu':[10,-8,0],'anchor_ref':'a'}]
        result=e.build_step(draft,0,parts,dry_run=False)
        self.assertTrue(result['applied'],result)
        candidate=e.find_submodel_placements(m,1,draft,1,anchor,limit=1)['candidates'][0]
        mounted=e.add_submodel(m,1,candidate['placement_id'])
        pieces=e.inspect_model(m)['pieces'][1:]
        self.assertEqual(len({p['build_step_id'] for p in pieces}),1)
        self.assertNotEqual(pieces[0]['build_step_id'],result['build_step_id'])
        mpd=e.export_model(m,2)['mpd']
        self.assertEqual(mpd.count('0 STEP'),1)  # root mount only, grouped child
        self.assertEqual(e.undo(m,2)['undone'],'submodel')


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BuildStepMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mcp_dry_run_apply_and_undo(self, call, session, ldraw):
        model=(await call('create_model'))['model_id']
        result=await call('build_step',model_id=model,expected_revision=0,parts=rows())
        self.assertTrue(result['valid'])
        self.assertFalse(result['applied'])
        result=await call('build_step',model_id=model,expected_revision=0,parts=rows(),dry_run=False)
        self.assertTrue(result['applied'])
        self.assertEqual(result['revision'],1)
        result=await call('undo',model_id=model,expected_revision=1)
        self.assertEqual(result['undone'],'build_step')
        self.assertEqual(len(result['instance_ids']),3)
