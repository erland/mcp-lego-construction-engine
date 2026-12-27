"""Rigid submodel search, atomic attachment, persistence and MCP contract."""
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
from lego_engine.part_transform import PartReplacement
from lego_engine.model_frame import FrameFilter, ModelFrame
from mcp_test_support import seed_first


def stock(part, count=1, color=4):
    return {'part_id':part,'color':color,'quantity':count}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.model = self.e.create_model(color_inventory=[stock('3031',color=7),stock('3023',2),stock('3024',2),
                                                           stock('3005',1)],owner='alice')['model_id']
        self.anchor = self.e.seed_part(self.model,0,'3031',7,owner='alice')['instance_id']
        self.child = self.e.create_submodel(self.model,1,'Modul',owner='alice')['model_id']
        self.seed = self.e.seed_part(self.child,0,'3023',4,owner='alice')['instance_id']
        self.extra = self.mount(self.child,1,'3024',self.seed)

    def mount(self, model, rev, part, anchor, filter=None):
        opts = self.e.find_placements(model,rev,part,4,anchor_id=anchor,
                                     placement_filter=filter,owner='alice')
        self.assertTrue(opts['candidates'],opts)
        return self.e.add_part(model,rev,opts['candidates'][0]['placement_id'],owner='alice')['instance_id']

    def search(self, rev=1, child_rev=2, **kwargs):
        return self.e.find_submodel_placements(self.model,rev,self.child,child_rev,self.anchor,
                                               owner='alice',**kwargs)

    def test_roundtrip_rigid_mpd_stock_and_undo(self):
        e = self.e
        source_before = e.inspect_model(self.child,owner='alice')
        parent_before = e.inspect_model(self.model,owner='alice')
        self.assertEqual(next(r for r in source_before['inventory'] if r['part_id']=='3031')['total'],0)
        opts = self.search(source_anchor_id=self.seed,placement_filter=PlacementFilter(quarter_turns=[1]))
        self.assertTrue(opts['candidates'],opts)
        candidate = opts['candidates'][0]
        self.assertEqual(candidate['quarter_turns'],1)
        ident = candidate['placement_id']
        _,preview=e.placement_preview_snapshot(self.model,1,[ident],owner='alice')
        self.assertEqual(preview[0]['kind'],'submodel')
        self.assertEqual(len(preview[0]['pieces']),2)
        self.assertEqual(e.inspect_model(self.model,owner='alice'),parent_before)
        mounted=e.add_submodel(self.model,1,ident,owner='alice')
        self.assertEqual(mounted['revision'],2)
        self.assertEqual(len(mounted['instance_ids']),2)
        self.assertEqual(e.inspect_model(self.child,owner='alice'),source_before)
        parent=e.inspect_model(self.model,owner='alice')
        self.assertEqual(parent['submodels'][0]['instance_ids'],mounted['instance_ids'])
        transform=Pose.from_ldraw(candidate['position_ldu'],candidate['rotation_ldraw'])
        for original,actual in zip(source_before['pieces'],parent['pieces'][1:]):
            expected=transform.compose(Pose.from_ldraw(original['position_ldu'],original['rotation_ldraw']))
            self.assertEqual(expected.as_list(),[*actual['position_ldu'],*actual['rotation_ldraw']])
            self.assertEqual(actual['submodel_id'],mounted['submodel_id'])
        self.assertEqual(len(set(mounted['instance_ids']) & {p['instance_id'] for p in source_before['pieces']}),0)
        out=e.export_model(self.model,2,owner='alice')
        mpd=out['mpd']
        self.assertEqual(mpd.count('0 FILE '),2)
        self.assertEqual(mpd.count('0 STEP'),2)
        # Reconstruct world poses from the actual MPD local child lines.
        root,local=mpd.split('0 NOFILE\n')[:2]
        reference=[l.split() for l in root.splitlines() if l.startswith('1 ')][-1]
        local_origin=Pose.from_ldraw(tuple(map(float,reference[2:5])),tuple(map(float,reference[5:14])))
        for line,actual in zip([l.split() for l in local.splitlines() if l.startswith('1 ')],parent['pieces'][1:]):
            child_pose=Pose.from_ldraw(tuple(map(float,line[2:5])),tuple(map(float,line[5:14])))
            self.assertEqual(local_origin.compose(child_pose).as_list(),[*actual['position_ldu'],*actual['rotation_ldraw']])
        self.assertEqual(sum(r['quantity'] for r in out['bom']),3)
        self.assertEqual(next(r for r in out['inventory'] if r['part_id']=='3024')['remaining'],1)
        if path := os.environ.get('SUBMODEL_MPD'):
            Path(path).write_text(mpd)
        snapshot=json.loads(json.dumps(e._snapshot(e._model(self.model,owner='alice'))))
        e.models[self.model]=e._restore('alice',2,snapshot)
        self.assertEqual(e.export_model(self.model,2,owner='alice'),out)
        copy=e.duplicate_model(self.model,2,owner='alice')['model_id']
        duplicated=e.inspect_model(copy,owner='alice')
        self.assertNotEqual(duplicated['submodels'][0]['submodel_id'],mounted['submodel_id'])
        self.assertEqual(duplicated['submodels'][0]['instance_ids'],[p['instance_id'] for p in duplicated['pieces'][1:]])
        e.delete_model(self.child,2,owner='alice')
        self.assertEqual(e.export_model(self.model,2,owner='alice'),out)
        undo=e.undo(self.model,2,owner='alice')
        self.assertEqual(undo['undone'],'submodel')
        self.assertEqual(e.inspect_model(self.model,owner='alice'),{**parent_before,'revision':3})

    def test_stale_revisions_owners_and_stock_checked_atomically(self):
        e=self.e
        opts=self.search(source_anchor_id=self.seed,limit=1)
        ident=opts['candidates'][0]['placement_id']
        before=e.inspect_model(self.model,owner='alice')
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.add_submodel(self.model,1,ident,owner='bob')
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.find_submodel_placements(self.model,1,self.child,2,self.anchor,owner='bob')
        e.rename_model(self.child,2,'Updated',owner='alice')
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            e.add_submodel(self.model,1,ident,owner='alice')
        self.assertEqual(e.inspect_model(self.model,owner='alice'),before)
        with self.assertRaisesRegex(ValueError,'reference frame'):
            self.search(1,3,frame_filter=FrameFilter(turns=[0]))
        # A draft can be reused only while the parent has enough physical stock.
        for rev in (1,2):
            opts=self.search(rev,3,source_anchor_id=self.seed,limit=1)
            self.assertTrue(opts['candidates'],opts)
            e.add_submodel(self.model,rev,opts['candidates'][0]['placement_id'],owner='alice')
        before=e.inspect_model(self.model,owner='alice')
        shortage=self.search(3,3)
        self.assertEqual(shortage['diagnostic'],'insufficient_inventory')
        self.assertEqual(len(shortage['inventory_shortages']),2)
        self.assertEqual(e.inspect_model(self.model,owner='alice'),before)
        with self.assertRaisesRegex(ValueError,'Unknown submodel placement'):
            e.add_submodel(self.model,3,ident,owner='alice')
        with self.assertRaisesRegex(ValueError,'itself'):
            e.find_submodel_placements(self.model,3,self.model,3,self.anchor,owner='alice')

    def test_parent_collision_of_non_anchor_piece(self):
        e=self.e
        block=self.mount(self.model,1,'3005',self.anchor,PlacementFilter(position_ldu=(10,-24,10)))
        # Source: one-stud base, wider upper plate extending one stud to +X.
        child=e.create_submodel(self.model,2,owner='alice')['model_id']
        bottom=e.seed_part(child,0,'3024',4,owner='alice')['instance_id']
        self.mount(child,1,'3023',bottom,PlacementFilter(position_ldu=(10,-8,0),quarter_turns=[0]))
        target=PlacementFilter(position_ldu=(-10,-8,10),quarter_turns=[0])
        single=e.find_placements(self.model,2,'3024',4,anchor_id=self.anchor,
                                 placement_filter=target,owner='alice')
        self.assertTrue(single['candidates'],single)
        before=e.inspect_model(self.model,owner='alice')
        group=e.find_submodel_placements(self.model,2,child,2,self.anchor,source_anchor_id=bottom,
                                        placement_filter=target,owner='alice')
        self.assertFalse(group['candidates'],group)
        self.assertGreater(group['rejected'].get('collision',0),0)
        self.assertEqual(e.inspect_model(self.model,owner='alice'),before)

    def test_mount_by_nonseed_piece_and_keep_group_connected(self):
        e=self.e
        m=e.create_model(color_inventory=[stock('3024',2),stock('3023'),stock('3023',color=1)],owner='alice')['model_id']
        anchor=e.seed_part(m,0,'3024',4,owner='alice')['instance_id']
        child=e.create_submodel(m,1,owner='alice')['model_id']
        seed=e.seed_part(child,0,'3024',4,owner='alice')['instance_id']
        upper=self.mount(child,1,'3023',seed,PlacementFilter(position_ldu=(10,-8,0),quarter_turns=[0]))
        result=e.find_submodel_placements(m,1,child,2,anchor,source_anchor_id=upper,
                placement_filter=PlacementFilter(position_ldu=(-20,0,0),quarter_turns=[0]),owner='alice')
        self.assertTrue(result['candidates'],result)
        group=e.add_submodel(m,1,result['candidates'][0]['placement_id'],owner='alice')
        pieces=e.inspect_model(m,owner='alice')['pieces']
        self.assertFalse(pieces[1]['contacts'])
        self.assertIn(anchor,pieces[2]['contacts'])
        self.assertIn(pieces[1]['instance_id'],pieces[2]['contacts'])
        # A group can be attached through a later constituent. A subsequent
        # replay must keep the original internal and external connection.
        self.assertTrue(e.replace_parts(m,2,[PartReplacement(instance_id=pieces[2]['instance_id'],color=1)],owner='alice')['applied'])
        self.assertEqual(e.undo(m,3,owner='alice')['undone'],'replacement')
        before=e.inspect_model(m,owner='alice')
        e.set_model_frame(m,4,ModelFrame('-z','-y','+x'),owner='alice')
        from lego_engine.part_transform import PartTransform
        rejected=e.transform_parts(m,5,[PartTransform(instance_id=pieces[1]['instance_id'],
            translate_frame_ldu=(-100,0,0))],owner='alice')
        self.assertFalse(rejected['valid'],rejected)
        self.assertEqual(e.inspect_model(m,owner='alice')['pieces'],[{
            **p,**ModelFrame('-z','-y','+x').pose_data(Pose.from_ldraw(p['position_ldu'],p['rotation_ldraw']))
            } for p in before['pieces']])

    def test_edit_group_member_and_further_build(self):
        e=self.e
        opts=self.search(source_anchor_id=self.seed,limit=1)
        group=e.add_submodel(self.model,1,opts['candidates'][0]['placement_id'],owner='alice')
        # Continue using the ordinary part-level API on a group member.
        self.mount(self.model,2,'3024',group['instance_ids'][1])
        self.assertEqual(e.inspect_model(self.model,owner='alice')['submodels'][0]['piece_count'],2)
        e.undo(self.model,3,owner='alice')
        result=e.replace_parts(self.model,4,[PartReplacement(instance_id=group['instance_ids'][1],
                        part_id='3023')],owner='alice')
        if result['valid']:
            self.assertTrue(result['applied'])
            self.assertEqual(e.undo(self.model,5,owner='alice')['undone'],'replacement')
        else:
            self.assertEqual(e.inspect_model(self.model,owner='alice')['revision'],4)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelMCPTest(unittest.TestCase):
    def test_mcp_build_preview_mount_export(self):
        async def run(cache):
            params=StdioServerParameters(command=sys.executable,args=['-m','lego_engine.mcp_server',
                '--ldraw',os.environ['LDRAW_ROOT'],'--cache',cache],env=dict(os.environ))
            async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
                await session.initialize()
                async def call(tool_name,**args):
                    result=await session.call_tool(tool_name,args)
                    self.assertFalse(result.isError,result)
                    return result.structuredContent
                parent=(await call('create_model',inventory={'3031':1,'3023':1,'3024':1}))['model_id']
                anchor=(await seed_first(call, model_id=parent,expected_revision=0,part_id='3031'))['instance_id']
                child=(await call('create_submodel',model_id=parent,expected_revision=1,name='Draft'))['model_id']
                seed=(await seed_first(call, model_id=child,expected_revision=0,part_id='3023'))['instance_id']
                opts=await call('find_placements',model_id=child,expected_revision=1,part_id='3024',anchor_id=seed)
                await call('add_part',model_id=child,expected_revision=1,placement_id=opts['candidates'][0]['placement_id'])
                await call('set_model_frame',model_id=parent,expected_revision=1,forward='-z',up='-y',right='+x')
                opts=await call('find_submodel_placements',model_id=parent,expected_revision=2,
                    submodel_id=child,submodel_revision=2,anchor_id=anchor,source_anchor_id=seed,quarter_turns_frame=[0],limit=1)
                self.assertEqual(opts['candidates'][0]['quarter_turns_frame'],0)
                ident=opts['candidates'][0]['placement_id']
                preview=await session.call_tool('preview_placements',{'model_id':parent,'expected_revision':2,'placement_ids':[ident]})
                self.assertFalse(preview.isError,preview)
                self.assertEqual(json.loads(preview.content[0].text)['candidates'][0]['kind'],'submodel')
                mounted=await call('add_part',model_id=parent,expected_revision=2,placement_id=ident)
                self.assertEqual(mounted['piece_count'],2)
                exported=await call('export_model',model_id=parent,expected_revision=3)
                self.assertEqual(exported['mpd'].count('0 FILE '),2)
        with TemporaryDirectory() as cache:
            asyncio.run(run(cache))
