"""Nested mounted groups retain build context, stock and MPD hierarchy."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import SubmodelTransform
from mcp_test_support import seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class NestedSubmodelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.root = self.e.create_model(inventory={'3031':1,'3024':2,'3023':1},owner='alice')['model_id']
        self.anchor = self.e.seed_part(self.root,0,'3031',7,owner='alice')['instance_id']
        self.outer = self.e.create_submodel(self.root,1,'Outer',owner='alice')['model_id']
        self.seed = self.e.seed_part(self.outer,0,'3024',4,owner='alice')['instance_id']
        self.inner = self.e.create_submodel(self.outer,1,'Inner',owner='alice')['model_id']
        bottom = self.e.seed_part(self.inner,0,'3024',4,owner='alice')['instance_id']
        options = self.e.find_placements(self.inner,1,'3023',4,anchor_id=bottom,
            placement_filter=PlacementFilter(position_ldu=(10,-8,0),quarter_turns=[0]),owner='alice')
        upper = self.e.add_part(self.inner,1,options['candidates'][0]['placement_id'],owner='alice')['instance_id']
        # A non-seed part attaches the inner module to the outer seed.
        self.original_inner = self.mount(self.outer,1,self.inner,2,self.seed,upper,(-20,0,0))
        self.assertFalse(self.e.inspect_model(self.outer,owner='alice')['pieces'][1]['contacts'])

    def mount(self, target, revision, source, source_revision, anchor, source_anchor, position):
        options = self.e.find_submodel_placements(target,revision,source,source_revision,anchor,
            source_anchor_id=source_anchor,placement_filter=PlacementFilter(position_ldu=position,quarter_turns=[0]),
            owner='alice')
        self.assertTrue(options['candidates'],options)
        placement = options['candidates'][0]['placement_id']
        _, preview = self.e.placement_preview_snapshot(target,revision,[placement],owner='alice')
        self.assertEqual(preview[0]['kind'],'submodel')
        return self.e.add_submodel(target,revision,placement,owner='alice')

    def mounted(self):
        result = self.mount(self.root,1,self.outer,2,self.anchor,self.seed,(10,-8,-10))
        state = self.e.inspect_model(self.root,owner='alice')
        outer,inner = state['submodels']
        self.assertEqual(outer['submodel_id'],result['submodel_id'])
        self.assertEqual(inner['parent_submodel_id'],outer['submodel_id'])
        self.assertNotEqual(inner['submodel_id'],self.original_inner['submodel_id'])
        self.assertEqual(outer['piece_count'],3)
        self.assertEqual(inner['piece_count'],2)
        self.assertEqual(outer['instance_ids'][1:],inner['instance_ids'])
        return outer['submodel_id'], inner['submodel_id']

    def test_export_copy_restore_and_undo(self):
        e = self.e
        outer,inner = self.mounted()
        state = e.inspect_model(self.root,owner='alice')
        out = e.export_model(self.root,2,owner='alice')
        self.assertEqual(sum(r['quantity'] for r in out['bom']),4)
        self.assertEqual(out['mpd'].count('0 FILE '),3)
        files = {}
        for section in out['mpd'].split('0 NOFILE\n')[:-1]:
            lines = section.splitlines()
            files[lines[0][7:]] = [l.split() for l in lines if l.startswith('1 ')]
        self.assertEqual([r[-1] for r in files['model.ldr']],['3031.dat',f'submodel-{outer}.ldr'])
        self.assertEqual([r[-1] for r in files[f'submodel-{outer}.ldr']],['3024.dat',f'submodel-{inner}.ldr'])
        def flatten(name, pose):
            for row in files[name]:
                p = Pose.from_ldraw(tuple(map(float,row[2:5])),tuple(map(float,row[5:14])))
                world = pose.compose(p) if pose else p
                if row[-1] in files:
                    yield from flatten(row[-1],world)
                else:
                    yield row[-1],world.as_list()
        self.assertEqual(list(flatten('model.ldr',None)),
            [(p['ldraw_id']+'.dat',[*p['position_ldu'],*p['rotation_ldraw']]) for p in state['pieces']])
        if path := os.environ.get('NESTED_SUBMODEL_MPD'):
            Path(path).write_text(out['mpd'])
        copy = e.duplicate_model(self.root,2,owner='alice')['model_id']
        a,b = e.inspect_model(copy,owner='alice')['submodels']
        self.assertNotEqual(a['submodel_id'],outer)
        self.assertEqual(b['parent_submodel_id'],a['submodel_id'])
        snapshot = json.loads(json.dumps(e._snapshot(e._model(self.root,owner='alice'))))
        # Simulate JSONB's unordered metadata keys.
        snapshot['submodels'] = dict(reversed(list(snapshot['submodels'].items())))
        e.models[self.root] = e._restore('alice',2,snapshot)
        # Mounted hierarchy does not require the source drafts to exist.
        e.delete_model(self.outer,2,owner='alice')
        e.delete_model(self.inner,2,owner='alice')
        self.assertEqual(e.export_model(self.root,2,owner='alice'),out)
        erased = e.undo(self.root,2,owner='alice')
        self.assertEqual(erased['submodel_id'],outer)
        self.assertEqual(len(erased['instance_ids']),3)
        self.assertNotIn('submodels',e.inspect_model(self.root,owner='alice'))

    def test_three_levels_and_undo_last_attachment(self):
        e = self.e
        self.mounted()
        top = e.create_model(inventory={'3031':2,'3024':2,'3023':1},owner='alice')['model_id']
        anchor = e.seed_part(top,0,'3031',7,owner='alice')['instance_id']
        group = self.mount(top,1,self.root,2,anchor,self.anchor,(0,-8,0))
        state = e.inspect_model(top,owner='alice')
        a,b,c = state['submodels']
        self.assertEqual(a['submodel_id'],group['submodel_id'])
        self.assertEqual(b['parent_submodel_id'],a['submodel_id'])
        self.assertEqual(c['parent_submodel_id'],b['submodel_id'])
        self.assertEqual([x['piece_count'] for x in (a,b,c)],[4,3,2])
        self.assertEqual(e.export_model(top,2,owner='alice')['mpd'].count('0 FILE '),4)
        self.assertEqual(len(e.undo(top,2,owner='alice')['instance_ids']),4)
        self.assertNotIn('submodels',e.inspect_model(top,owner='alice'))

    def test_centered_nested_rotation_and_alternatives(self):
        e = self.e
        outer,inner = self.mounted()
        e.set_model_frame(self.root,2,ModelFrame('-z','-y','+x'),owner='alice')
        before = e.inspect_model(self.root,include_geometry=True,owner='alice')
        def transform(change, revision=3, dry_run=False):
            return e.transform_submodel(self.root,revision,outer,SubmodelTransform(**change),
                                        dry_run=dry_run,owner='alice')
        def relative(state):
            pieces = state['pieces'][1:]
            poses = [Pose.from_ldraw(p['position_ldu'],p['rotation_ldraw']) for p in pieces]
            return [poses[0].inverse().compose(p).as_list() for p in poses]
        def bounds(state):
            boxes = [p['geometry']['bounds_model_ldu'] for p in state['pieces'][1:]]
            return (tuple(min(b[0][i] for b in boxes) for i in range(3)),
                    tuple(max(b[1][i] for b in boxes) for i in range(3)))
        change = {'rotate_y_deg':180}
        dry = transform(change,dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertNotEqual(dry['pivot_local_ldu'][0],0)
        self.assertEqual(dry['previous_pivot_position_ldu'],dry['pivot_position_ldu'])
        self.assertEqual(len(dry['changes']),3)
        self.assertEqual(e.inspect_model(self.root,include_geometry=True,owner='alice'),before)
        applied = transform(change)
        self.assertTrue(applied['applied'],applied)
        after = e.inspect_model(self.root,include_geometry=True,owner='alice')
        self.assertEqual(bounds(after),bounds(before))
        self.assertEqual(relative(after),relative(before))
        self.assertEqual(after['inventory'],before['inventory'])
        self.assertEqual(after['submodels'],before['submodels'])
        self.assertEqual(after['pieces'][0],before['pieces'][0])
        e.undo(self.root,4,owner='alice')
        self.assertEqual(e.inspect_model(self.root,include_geometry=True,owner='alice'),{**before,'revision':5})
        # The centred quarter turn is between studs. All equally ranked
        # translations are replayable; even explicit snap may not choose one.
        rotation = {'rotate_y_deg':90}
        result = transform(rotation,5)
        self.assertFalse(result['valid'])
        self.assertTrue(result['suggestion_search']['complete'])
        self.assertEqual(len(result['suggested_alternatives']),4)
        for option in result['suggested_alternatives']:
            self.assertTrue(transform(option,5,True)['valid'])
        auto = transform({**rotation,'snap':{'axes':['right','up','forward']}},5)
        self.assertEqual(auto['diagnostic']['reason'],'ambiguous_snap')
        self.assertFalse(auto['applied'])
        self.assertEqual(e.inspect_model(self.root,include_geometry=True,owner='alice'),{**before,'revision':5})
        picked = transform(result['suggested_alternatives'][0],5)
        self.assertTrue(picked['applied'],picked)
        final = e.inspect_model(self.root,include_geometry=True,owner='alice')
        self.assertEqual(relative(final),relative(before))
        self.assertEqual(final['submodels'],before['submodels'])

    def test_transform_detach_nested_and_undo(self):
        e = self.e
        outer,inner = self.mounted()
        e.set_model_frame(self.root,2,ModelFrame('-z','-y','+x'),owner='alice')
        before = e.inspect_model(self.root,owner='alice')
        result = e.transform_submodel(self.root,3,outer,SubmodelTransform(translate_frame_ldu=(20,0,0)),owner='alice')
        self.assertTrue(result['applied'],result)
        self.assertEqual(len(result['instance_ids']),3)
        e.undo(self.root,4,owner='alice')
        self.assertEqual(e.inspect_model(self.root,owner='alice'),{**before,'revision':5})
        # The nested group cannot become disconnected from its own context,
        # even if it is still supported by the root plate.
        move = e.transform_submodel(self.root,5,inner,SubmodelTransform(translate_frame_ldu=(-20,0,0)),owner='alice')
        self.assertFalse(move['valid'],move)
        removed = e.detach_submodel(self.root,5,inner,owner='alice')
        self.assertTrue(removed['applied'],removed)
        self.assertEqual(len(removed['instance_ids']),2)
        self.assertEqual(e.inspect_model(self.root,owner='alice')['submodels'][0]['piece_count'],1)
        e.undo(self.root,6,owner='alice')
        self.assertEqual(e.inspect_model(self.root,owner='alice'),{**before,'revision':7})
        removed = e.detach_submodel(self.root,7,outer,owner='alice')
        self.assertTrue(removed['applied'],removed)
        self.assertEqual(len(removed['instance_ids']),3)
        self.assertNotIn('submodels',e.inspect_model(self.root,owner='alice'))
        e.undo(self.root,8,owner='alice')
        self.assertEqual(e.inspect_model(self.root,owner='alice'),{**before,'revision':9})

    def test_mcp_nested_draft_workflow(self):
        async def run(cache):
            params = StdioServerParameters(command=sys.executable,args=['-m','lego_engine.mcp_server',
                '--ldraw',os.environ['LDRAW_ROOT'],'--cache',cache],env=dict(os.environ))
            async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
                await session.initialize()
                async def call(tool, **args):
                    result = await session.call_tool(tool,args)
                    self.assertFalse(result.isError,result)
                    return result.structuredContent
                root = (await call('create_model',inventory={'3031':1,'3023':1,'3024':1}))['model_id']
                anchor = (await seed_first(call, model_id=root,expected_revision=0,part_id='3031'))['instance_id']
                outer = (await call('create_submodel',model_id=root,expected_revision=1))['model_id']
                seed = (await seed_first(call, model_id=outer,expected_revision=0,part_id='3023'))['instance_id']
                inner = (await call('create_submodel',model_id=outer,expected_revision=1))['model_id']
                sub = (await seed_first(call, model_id=inner,expected_revision=0,part_id='3024'))['instance_id']
                async def mount(parent, source, rev, anchor, source_anchor):
                    search = await call('find_submodel_placements',model_id=parent,expected_revision=1,
                        submodel_id=source,submodel_revision=rev,anchor_id=anchor,
                        source_anchor_id=source_anchor,limit=1)
                    self.assertTrue(search['candidates'],search)
                    return await call('add_part',model_id=parent,expected_revision=1,
                        placement_id=search['candidates'][0]['placement_id'])
                await mount(outer,inner,1,seed,sub)
                mounted = await mount(root,outer,2,anchor,seed)
                state = await call('inspect_model',model_id=root)
                a,b = state['submodels']
                self.assertEqual(a['submodel_id'],mounted['submodel_id'])
                self.assertEqual(b['parent_submodel_id'],a['submodel_id'])
                out = await call('export_model',model_id=root,expected_revision=2)
                self.assertEqual(out['mpd'].count('0 FILE '),3)
                removed = await call('detach_submodel',model_id=root,expected_revision=2,submodel_id=a['submodel_id'])
                self.assertTrue(removed['applied'],removed)
        with TemporaryDirectory() as cache:
            asyncio.run(run(cache))
