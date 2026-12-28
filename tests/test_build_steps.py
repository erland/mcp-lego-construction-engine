"""Atomic exact-pose steps across engine, persistence, MPD and MCP."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine import model_overview
from lego_engine.engine import Engine
from lego_engine.mcp_tools.export import download_url, model_url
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
class BuildOnStudTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']

    def stack(self):
        return [{'ref':'base','part_id':'3031','color':2},
                {'ref':'core','part_id':'3003','color':2,'on':{'ref':'base','stud':[1,1]}},
                {'ref':'slope','part_id':'3040b','color':2,'on':{'ref':'base','stud':[0,0]},'facing':'forward'},
                {'ref':'tip','part_id':'54200','color':14,'on':{'ref':'core'},'facing':'left'}]

    def test_parts_are_placed_without_coordinates(self):
        result = self.e.build_step(self.m, 0, self.stack(), dry_run=False)
        self.assertTrue(result['applied'], result)
        rows = {r['ref']: r for r in result['parts']}
        self.assertEqual(rows['core']['position_ldu'], (0.0, -24.0, 0.0))
        self.assertEqual(rows['slope']['contacts'], [{'ref':'base'}])
        self.assertEqual(rows['tip']['contacts'], [{'ref':'core'}])
        # A mounted part is named by instance_id.
        more = self.e.build_step(self.m, 1, [{'ref':'up','part_id':'3024','color':4,
                                             'on':{'instance_id':rows['core']['instance_id'],'stud':[1,1]}}])
        self.assertTrue(more['valid'], more)

    def test_stud_cells_follow_the_reference_frame(self):
        self.e.set_model_frame(self.m, 0, ModelFrame(forward='+z', up='-y', right='-x'))
        result = self.e.build_step(self.m, 1, self.stack()[:2])
        self.assertTrue(result['valid'], result)
        self.assertEqual(result['parts'][1]['position_ldu'], (0.0, -24.0, 0.0))

    def test_repeat_copies_parts_around_the_vertical_axis(self):
        result = self.e.build_step(self.m, 0, self.stack()[:3], repeat={'count':4,'refs':['slope']})
        self.assertTrue(result['valid'], result)
        rows = {r['ref']: r for r in result['parts']}
        self.assertEqual(set(rows), {'base','core','slope','slope~2','slope~3','slope~4'})
        first, opposite = rows['slope']['position_ldu'], rows['slope~3']['position_ldu']
        self.assertEqual(opposite, (-first[0], first[1], -first[2]))
        self.assertEqual(len({r['rotation_ldraw'] for n, r in rows.items() if n.startswith('slope')}), 4)

    def test_every_refused_row_is_explained(self):
        rows = self.stack()[:2] + [
            {'ref':'hit','part_id':'3003','color':4,'position_ldu':[0,-24,0]},
            {'ref':'after','part_id':'3024','color':4,'on':{'ref':'hit'}},
            {'ref':'far','part_id':'3024','color':4,'on':{'ref':'core','stud':[5,0]}}]
        result = self.e.build_step(self.m, 0, rows, dry_run=False)
        self.assertFalse(result['valid'])
        self.assertEqual(self.e.inspect_model(self.m)['revision'], 0)
        found = {d['ref']: d for d in result['diagnostics']}
        self.assertEqual(result['diagnostic'], found['hit'])
        self.assertEqual(found['hit']['blocked_by'], {'ref':'core'})
        # The core is a brick: three plates up the same brick rests on it.
        self.assertEqual(found['hit']['free_if_raised'], {'plates':3, 'connected':True})
        self.assertEqual(found['after']['reason'], 'depends_on_failed_ref')
        self.assertIn('[1, 1]', found['far']['message'])
        # The suggestion is itself accepted.
        rows[2].update(found['hit']['nearby'])
        self.assertTrue(self.e.build_step(self.m, 0, rows[:3])['valid'])

    def test_a_part_that_connects_to_nothing_there_says_so(self):
        self.e.seed_part(self.m, 0, '3022')
        result = self.e.find_placements(self.m, 1, '30374')
        self.assertEqual(result['diagnostic'], 'no_compatible_connectors')
        self.assertEqual(result['connector_kinds']['part'], ['bar'])
        self.assertNotIn('connector_kinds', self.e.find_placements(self.m, 1, '3024'))

    def test_free_studs_address_what_can_be_built_on(self):
        self.e.build_step(self.m, 0, self.stack(), dry_run=False)
        result = model_overview.free_studs(self.e, self.m, 1)
        self.assertTrue(result['complete'])
        base = result['levels'][0]
        self.assertEqual(base['height_plates'], 0)
        # 16 studs, less the 4 under the core and the 2 under the slope.
        self.assertEqual(sum(len(p['studs']) for p in base['parts']), 10)
        self.assertEqual(sum(row.count('#') for row in base['grid']), 10)
        for part in base['parts']:
            row = {'ref':'new','part_id':'3024','color':4,
                   'on':{'instance_id':part['instance_id'],'stud':part['studs'][0]}}
            self.assertTrue(self.e.build_step(self.m, 1, [row])['valid'])

    def test_a_part_hangs_under_another(self):
        self.e.build_step(self.m, 0, [{'ref':'base','part_id':'3020','color':7}], dry_run=False)
        base = self.e.inspect_model(self.m)['pieces'][0]['instance_id']
        free = model_overview.free_studs(self.e, self.m, 1, direction='down')
        self.assertEqual(free['fits_part'], '6141')
        # Eight sockets under the studs and three between them.
        self.assertEqual(sum(len(p['studs']) for p in free['levels'][0]['parts']), 11)
        self.assertEqual(free['levels'][0]['character_studs'], .5)
        result = self.e.build_step(self.m, 1, [{'ref':'ball','part_id':'6141','color':4,
            'on':{'instance_id':base,'stud':[1,0],'under':True}}], dry_run=False)
        self.assertTrue(result['applied'], result)
        self.assertEqual(result['parts'][0]['position_ldu'][1], 8)
        free = model_overview.free_studs(self.e, self.m, 2, direction='down', instance_ids=[base])
        left = [cell for p in free['levels'][0]['parts'] for cell in p['studs']]
        self.assertNotIn([1, 0], left)
        self.assertLess(len(left), 11)

    def test_several_steps_keep_those_before_the_first_refused(self):
        stack = self.stack()
        steps = [stack[:2], stack[2:], [{'ref':'hit','part_id':'3003','color':4,'position_ldu':[0,-24,0]}]]
        dry = self.e.build_step(self.m, 0, steps=steps)
        self.assertEqual((dry['valid'], dry['applied'], dry['failed_step']), (False, False, 3))
        self.assertEqual(dry['diagnostic']['blocked_by'], {'ref':'core'})
        self.assertEqual(self.e.inspect_model(self.m)['revision'], 0)
        result = self.e.build_step(self.m, 0, steps=steps, dry_run=False)
        self.assertEqual((result['applied'], result['revision'], len(result['steps'])), (True, 2, 2))
        self.assertEqual(len(self.e.inspect_model(self.m)['pieces']), 4)
        self.assertEqual(self.e.undo(self.m, 2)['undone'], 'build_step')
        self.assertEqual(len(self.e.inspect_model(self.m)['pieces']), 2)
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            self.e.build_step(self.m, 3)

    def test_finite_stock_is_counted_down(self):
        m = self.e.create_model(inventory={'3020': 1, '3024': 3})['model_id']
        result = self.e.build_step(m, 0, [{'ref':'a','part_id':'3020'}], dry_run=False)
        self.assertEqual(result['remaining_parts'], 3)

    def test_a_bar_and_an_axle_go_into_the_hole_of_a_round_plate(self):
        self.e.seed_part(self.m, 0, '4032a')
        for part, contact in (('30374', 'bar_hole_contact'), ('3704', 'axle_contact')):
            found = self.e.find_placements(self.m, 1, part)
            self.assertTrue(found['candidates'], (part, found))
            self.assertEqual(found['candidates'][0]['checks'][contact], 'verified')
        # A plate without a hole still takes neither.
        other = self.e.create_model()['model_id']
        self.e.seed_part(other, 0, '3022')
        self.assertEqual(self.e.find_placements(other, 1, '30374')['diagnostic'], 'no_compatible_connectors')

    def test_profile_against_a_target(self):
        self.e.build_step(self.m, 0, self.stack()[:2], dry_run=False)
        profile = model_overview.size_profile(self.e, self.m, 1)
        self.assertEqual(profile['height_plates'], 4)
        self.assertEqual([(r['width'], r['depth']) for r in profile['levels']], [(4, 4)] + [(2, 2)] * 3)
        result = model_overview.size_profile(self.e, self.m, 1, target=[
            {'from_plate':0,'to_plate':1,'width':4,'depth':4}, {'from_plate':1,'to_plate':4,'width':3}])
        self.assertEqual(result['target'][1]['width_difference'], -1)
        self.assertFalse(result['matches'])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BuildStepMCPTest(MCPScenarioTestCase):
    def test_download_address(self):
        self.assertEqual(download_url('https://x.test','m',3), 'https://x.test/models/m/download?revision=3')
        self.assertEqual(model_url('https://x.test','m',3), 'https://x.test/models/m')
        self.assertEqual(model_url('https://x.test','m',3,historical=True), 'https://x.test/models/m/revisions/3')
        self.assertEqual(download_url('https://x.test','m',3,historical=True),
                         'https://x.test/models/m/revisions/3/download')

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
        result=await call('build_step',model_id=model,expected_revision=2,repeat={'count':2,'refs':['slope']},parts=[
            {'ref':'base','part_id':'3031','color':2},
            {'ref':'slope','part_id':'3040b','color':2,'on':{'ref':'base','stud':[1,0]},'facing':'forward'}])
        self.assertTrue(result['valid'],result)
        self.assertEqual([r['ref'] for r in result['parts']],['base','slope','slope~2'])
        plate=[{'ref':'base','part_id':'3031','color':2}]
        result=await call('build_step',model_id=model,expected_revision=2,parts=plate,dry_run=False,compact=True)
        self.assertIn('quarter_turns',result['parts'][0])
        self.assertNotIn('rotation_ldraw',result['parts'][0])
        revision=result['revision']
        full=await call('list_free_studs',model_id=model,expected_revision=revision)
        brief=await call('list_free_studs',model_id=model,expected_revision=revision,summary=True)
        self.assertIn('parts',full['levels'][0])
        self.assertNotIn('parts',brief['levels'][0])
        exported=await call('export_model',model_id=model,expected_revision=revision,include_mpd=False)
        self.assertNotIn('mpd',exported)
        self.assertIn('sha256',exported)
        other=(await call('create_model',inventory={'3005':2}))['model_id']
        refused=await call('build_step',model_id=other,expected_revision=0,parts=[
            {'ref':'a','part_id':'3005','position_ldu':[0,-24,0]},
            {'ref':'b','part_id':'3005','on':{'ref':'a','stud':[0,0]}}])
        self.assertEqual([d['reason'] for d in refused['diagnostics']],['seed_requires_origin'])
        self.assertIn('leave out',refused['diagnostic']['message'])
        self.assertEqual(set(result['parts'][0]),{'ref','instance_id','position_ldu','quarter_turns'})
        self.assertNotIn('contacts',result['parts'][0])
        args={'model_id':model,'expected_revision':3}
        found=await call('find_placements',**args,part_id='3001',compact=True,limit=2)
        self.assertNotIn('checks',found['candidates'][0])
        self.assertEqual((await call('list_free_studs',**args))['studs_checked'],16)
        self.assertEqual((await call('measure_model_profile',**args))['levels'][0]['width'],4)
