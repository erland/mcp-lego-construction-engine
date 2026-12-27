"""Whole-group corrections, safe detachment and revision-bound undo."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.connect import Pose
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import SubmodelTransform
from mcp_test_support import seed_first


FRAME = ModelFrame('-z','-y','+x')


def stock(part, count=1, color=4):
    return {'part_id':part,'color':color,'quantity':count}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelEditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache=TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics=Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def setUp(self):
        e=self.e=Engine(self.mechanics)
        self.model=e.create_model(color_inventory=[stock('3031',color=7),stock('3023',2),stock('3024',2),
                                                      stock('3005')],owner='alice')['model_id']
        self.anchor=e.seed_part(self.model,0,'3031',7,owner='alice')['instance_id']
        self.child=e.create_submodel(self.model,1,'Modul',owner='alice')['model_id']
        seed=e.seed_part(self.child,0,'3023',4,owner='alice')['instance_id']
        self.mount(self.child,1,'3024',seed)
        options=e.find_submodel_placements(self.model,1,self.child,2,self.anchor,
            source_anchor_id=seed,placement_filter=PlacementFilter(position_ldu=(0,-8,-10),quarter_turns=[0]),owner='alice')
        self.assertTrue(options['candidates'],options)
        group=e.add_submodel(self.model,1,options['candidates'][0]['placement_id'],owner='alice')
        self.group=group['submodel_id']
        self.members=group['instance_ids']
        e.set_model_frame(self.model,2,FRAME,owner='alice')

    def mount(self, model, rev, part, anchor, filter=None):
        opts=self.e.find_placements(model,rev,part,4,anchor_id=anchor,
                                    placement_filter=filter,owner='alice')
        self.assertTrue(opts['candidates'],opts)
        return self.e.add_part(model,rev,opts['candidates'][0]['placement_id'],owner='alice')['instance_id']

    def state(self):
        return self.e.inspect_model(self.model,owner='alice')

    def transform(self, rev, change, **kwargs):
        return self.e.transform_submodel(self.model,rev,self.group,SubmodelTransform(**change),owner='alice',**kwargs)

    def detach(self, rev, **kwargs):
        return self.e.detach_submodel(self.model,rev,self.group,owner='alice',**kwargs)

    def restore(self, rev):
        snapshot=json.loads(json.dumps(self.e._snapshot(self.e._model(self.model,owner='alice'))))
        self.e.models[self.model]=self.e._restore('alice',rev,snapshot)

    def test_rigid_transform_roundtrip_pivot_preview_undo(self):
        e=self.e
        before=self.state()
        draft=e.inspect_model(self.child,owner='alice')
        change={'rotate_y_deg':180,'pivot_instance_id':self.members[1],
                'translate_frame_ldu':(20,0,0)}
        dry=self.transform(3,change,dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertFalse(dry['applied'])
        self.assertEqual(self.state(),before)
        preview,snapshot=e.submodel_transform_preview_snapshot(self.model,3,self.group,
            SubmodelTransform(**change),owner='alice')
        self.assertEqual(preview,dry)
        self.assertEqual(self.state(),before)
        applied=self.transform(3,change)
        self.assertTrue(applied['applied'],applied)
        self.assertEqual(applied['revision'],4)
        after=self.state()
        before_members=[p for p in before['pieces'] if p.get('submodel_id')==self.group]
        after_members=[p for p in after['pieces'] if p.get('submodel_id')==self.group]
        def pose(p): return Pose.from_ldraw(p['position_ldu'],p['rotation_ldraw'])
        self.assertEqual(pose(before_members[0]).inverse().compose(pose(before_members[1])).as_list(),
                         pose(after_members[0]).inverse().compose(pose(after_members[1])).as_list())
        self.assertEqual(after_members[1]['position_ldu'],
                         tuple(x+y for x,y in zip(before_members[1]['position_ldu'],(20,0,0))))
        self.assertEqual(before['inventory'],after['inventory'])
        self.assertEqual(before['submodels'],after['submodels'])
        self.assertEqual(after['pieces'][0],before['pieces'][0])
        self.assertEqual([p['position_ldu'] for p in snapshot['pieces']],[p['position_ldu'] for p in after['pieces']])
        exported=e.export_model(self.model,4,owner='alice')
        self.assertEqual(exported['mpd'].count('0 FILE '),2)
        self.assertEqual(e.inspect_model(self.child,owner='alice'),draft)
        self.restore(4)
        undone=e.undo(self.model,4,owner='alice')
        self.assertEqual(undone['undone'],'submodel_transform')
        self.assertEqual(undone['instance_ids'],self.members)
        self.assertEqual(self.state(),{**before,'revision':5})
        # Empty correction is a no-op, unknown group/pivot are errors.
        self.assertFalse(self.transform(5,{})['applied'])
        self.assertEqual(self.state()['revision'],5)
        with self.assertRaisesRegex(ValueError,'Pivot instance'):
            self.transform(5,{'pivot_instance_id':self.anchor})
        with self.assertRaisesRegex(ValueError,'Unknown mounted submodel'):
            e.transform_submodel(self.model,5,self.child,SubmodelTransform(),owner='alice')
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            self.transform(4,change)
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.detach_submodel(self.model,5,self.group,owner='bob')

    def test_detach_earlier_group_preserves_independent_later_piece_and_stock(self):
        e=self.e
        independent=self.mount(self.model,3,'3005',self.anchor,PlacementFilter(position_ldu=(30,-24,30)))
        before=self.state()
        preview=self.detach(4,dry_run=True)
        self.assertTrue(preview['valid'],preview)
        self.assertFalse(preview['applied'])
        self.assertEqual(self.state(),before)
        removed=self.detach(4)
        self.assertTrue(removed['applied'],removed)
        self.assertEqual(removed['instance_ids'],self.members)
        after=self.state()
        self.assertNotIn('submodels',after)
        self.assertEqual([p['instance_id'] for p in after['pieces']],[self.anchor,independent])
        self.assertEqual(sum(r['quantity'] for r in removed['released_inventory']),2)
        self.assertEqual(e.export_model(self.model,5,owner='alice')['mpd'].count('0 FILE '),1)
        self.assertEqual({r['part_id']:r['remaining'] for r in after['inventory']}['3024'],2)
        self.restore(5)
        undone=e.undo(self.model,5,owner='alice')
        self.assertEqual(undone['undone'],'submodel_detach')
        self.assertEqual(self.state(),{**before,'revision':6})
        self.assertEqual(e.inspect_model(self.child,owner='alice')['revision'],2)
        # Removal history is normally invalidated by a later edit.
        self.detach(6)
        copy=e.duplicate_model(self.model,7,owner='alice')['model_id']
        self.assertNotIn('undone',e.undo(copy,0,owner='alice'))
        e.rename_model(self.model,7,'Changed',owner='alice')
        self.assertNotIn('undone',e.undo(self.model,8,owner='alice'))

    def test_refuse_detach_or_move_with_dependent_parts(self):
        e=self.e
        dependent=self.mount(self.model,3,'3024',self.members[1])
        before=self.state()
        result=self.detach(4)
        self.assertFalse(result['valid'],result)
        self.assertEqual(result['diagnostic']['instance_id'],dependent)
        self.assertEqual(self.state(),before)
        result=self.transform(4,{'translate_frame_ldu':(40,0,0)})
        self.assertFalse(result['valid'],result)
        self.assertEqual(self.state(),before)
        result=self.transform(4,{'translate_frame_ldu':(0,100,0)})
        self.assertFalse(result['valid'],result)
        self.assertEqual(self.state(),before)

    def test_refuse_detach_when_another_group_depends_on_it(self):
        e=self.e
        options=e.find_submodel_placements(self.model,3,self.child,2,self.members[1],
                                           source_anchor_id=e.inspect_model(self.child,owner='alice')['pieces'][0]['instance_id'],
                                           limit=1,owner='alice')
        self.assertTrue(options['candidates'],options)
        second=e.add_submodel(self.model,3,options['candidates'][0]['placement_id'],owner='alice')
        before=self.state()
        result=self.detach(4)
        self.assertFalse(result['valid'],result)
        self.assertIn(result['diagnostic']['instance_id'],second['instance_ids'])
        self.assertEqual(self.state(),before)
        detached=e.detach_submodel(self.model,4,second['submodel_id'],owner='alice')
        self.assertTrue(detached['applied'],detached)
        self.assertTrue(self.detach(5)['applied'])

    def test_group_snap_budget_and_dependent_attachment(self):
        before = self.state()
        turn = {'rotate_y_deg':90,'snap':{'axes':['right','up','forward']}}
        with patch('lego_engine.submodel_transform.MAX_SUBMODEL_PROPOSALS',1):
            result = self.transform(3,turn)
        self.assertFalse(result['valid'])
        self.assertFalse(result['snap']['complete'])
        self.assertEqual(result['diagnostic']['reason'],'snap_search_limit')
        self.assertEqual(self.state(),before)
        with patch('lego_engine.submodel_transform.MAX_SUBMODEL_CHECKS',1):
            result = self.transform(3,turn)
        self.assertFalse(result['valid'])
        self.assertFalse(result['snap']['complete'])
        self.assertEqual(self.state(),before)
        self.mount(self.model,3,'3024',self.members[1])
        before=self.state()
        result=self.transform(4,{'translate_frame_ldu':(40,0,0),'snap':{'axes':['up']}})
        self.assertFalse(result['valid'],result)
        self.assertEqual(self.state(),before)

    def test_refuse_collision_of_any_member(self):
        e=self.e
        # The group moves toward a solid 1x1 brick on the parent plate.
        self.mount(self.model,3,'3005',self.anchor,PlacementFilter(position_ldu=(30,-24,-10)))
        before=self.state()
        collision=self.transform(4,{'translate_frame_ldu':(20,0,0)})
        self.assertFalse(collision['valid'],collision)
        self.assertIn(collision['diagnostic']['reason'],('collision','collision_unknown'))
        self.assertEqual(self.state(),before)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelEditMCPTest(unittest.TestCase):
    def test_mcp_preview_transform_detach_and_undo(self):
        async def run(cache):
            params=StdioServerParameters(command=sys.executable,args=['-m','lego_engine.mcp_server',
                '--ldraw',os.environ['LDRAW_ROOT'],'--cache',cache],env=dict(os.environ))
            async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
                await session.initialize()
                async def call(tool,**args):
                    result=await session.call_tool(tool,args)
                    self.assertFalse(result.isError,result)
                    return result.structuredContent
                parent=(await call('create_model',inventory={'3031':1,'3023':1,'3024':1}))['model_id']
                anchor=(await seed_first(call, model_id=parent,expected_revision=0,part_id='3031'))['instance_id']
                child=(await call('create_submodel',model_id=parent,expected_revision=1))['model_id']
                seed=(await seed_first(call, model_id=child,expected_revision=0,part_id='3023'))['instance_id']
                opts=await call('find_placements',model_id=child,expected_revision=1,part_id='3024',anchor_id=seed)
                await call('add_part',model_id=child,expected_revision=1,placement_id=opts['candidates'][0]['placement_id'])
                opts=await call('find_submodel_placements',model_id=parent,expected_revision=1,
                    submodel_id=child,submodel_revision=2,anchor_id=anchor,source_anchor_id=seed,
                    position_ldu=[0,-8,-10],quarter_turns=[0])
                group=(await call('add_part',model_id=parent,expected_revision=1,
                    placement_id=opts['candidates'][0]['placement_id']))['submodel_id']
                await call('set_model_frame',model_id=parent,expected_revision=2,forward='-z',up='-y',right='+x')
                args={'model_id':parent,'expected_revision':3,'submodel_id':group,
                      'transform':{'rotate_y_deg':180}}
                preview=await session.call_tool('preview_submodel_transform',args)
                self.assertFalse(preview.isError,preview)
                self.assertTrue(json.loads(preview.content[0].text)['result']['valid'])
                self.assertEqual(preview.content[1].type,'image')
                transformed=await call('transform_submodel',**args)
                self.assertTrue(transformed['applied'],transformed)
                detached=await call('detach_submodel',model_id=parent,expected_revision=4,submodel_id=group)
                self.assertTrue(detached['applied'],detached)
                undo=await call('undo',model_id=parent,expected_revision=5)
                self.assertEqual(undo['undone'],'submodel_detach')
                state=await call('inspect_model',model_id=parent)
                self.assertEqual(state['submodels'][0]['submodel_id'],group)
        with TemporaryDirectory() as cache:
            asyncio.run(run(cache))
