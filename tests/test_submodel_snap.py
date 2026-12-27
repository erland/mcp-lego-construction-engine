"""MCP group snap and bounded, non-mutating correction search."""
import json
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


class GroupSnapMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_horizontal_suggestion_preview_and_snap(self, call, session, ldraw):
        parent = (await call('create_model',inventory={'3031':1,'3022':1,'4079':1}))['model_id']
        anchor = (await seed_first(call, model_id=parent,expected_revision=0,part_id='3031'))['instance_id']
        child = (await call('create_submodel',model_id=parent,expected_revision=1))['model_id']
        seed = (await seed_first(call, model_id=child,expected_revision=0,part_id='3022'))['instance_id']
        opts = await call('find_placements',model_id=child,expected_revision=1,part_id='4079',
                          anchor_id=seed,position_ldu=[0,-8,0],quarter_turns=[0])
        self.assertTrue(opts['candidates'],opts)
        await call('add_part',model_id=child,expected_revision=1,placement_id=opts['candidates'][0]['placement_id'])
        opts = await call('find_submodel_placements',model_id=parent,expected_revision=1,submodel_id=child,
                          submodel_revision=2,anchor_id=anchor,source_anchor_id=seed,quarter_turns=[0],
                          position_ldu=[0,-8,0])
        self.assertTrue(opts['candidates'],opts)
        group = (await call('add_part',model_id=parent,expected_revision=1,
                           placement_id=opts['candidates'][0]['placement_id']))['submodel_id']
        await call('set_model_frame',model_id=parent,expected_revision=2,forward='-z',up='-y',right='+x')
        args = {'model_id':parent,'expected_revision':3,'submodel_id':group}
        before = await call('inspect_model',model_id=parent,expected_revision=3)
        rotate = {'rotate_y_deg':180}
        rejected = await session.call_tool('preview_submodel_transform',{**args,'transform':rotate})
        self.assertFalse(rejected.isError,rejected.content)
        meta = json.loads(rejected.content[0].text)
        self.assertEqual(meta['image_count'],0)
        failure = meta['result']
        self.assertFalse(failure['valid'],failure)
        self.assertTrue(failure['suggestion_search']['complete'])
        proposed = failure['suggested_transform']
        self.assertEqual(proposed['translate_frame_ldu'],[0,0,5])
        preview = await session.call_tool('preview_submodel_transform',{**args,'transform':proposed})
        self.assertFalse(preview.isError,preview.content)
        self.assertEqual(preview.content[1].type,'image')
        rendered = json.loads(preview.content[0].text)['result']
        self.assertTrue(rendered['valid'],rendered)
        auto = await call('transform_submodel',**args,transform={**rotate,'snap':{'axes':['right','up','forward']}},
                          dry_run=True)
        self.assertTrue(auto['valid'],auto)
        self.assertEqual(auto['resolved_transform'],proposed)
        self.assertEqual(auto['changes'],rendered['changes'])
        self.assertEqual(await call('inspect_model',model_id=parent,expected_revision=3),before)
        applied = await call('transform_submodel',**args,transform=proposed)
        self.assertTrue(applied['applied'],applied)
        self.assertEqual(applied['changes'],rendered['changes'])
        self.assertEqual(len(applied['changes']),2)
        after = await call('inspect_model',model_id=parent,expected_revision=4)
        self.assertEqual(after['inventory'],before['inventory'])
        self.assertEqual(after['submodels'],before['submodels'])
        await call('undo',model_id=parent,expected_revision=4)
        self.assertEqual(await call('inspect_model',model_id=parent,expected_revision=5),{**before,'revision':5})
        # A lifted module returns rigidly to its only valid mounting height.
        adjusted = await call('transform_submodel',**{**args,'expected_revision':5},
                              transform={'translate_frame_ldu':[0,8,0],'snap':{'axes':['up']}})
        self.assertTrue(adjusted['valid'],adjusted)
        self.assertFalse(adjusted['applied']) # snap back to unchanged original pose
        self.assertEqual(adjusted['snap']['delta_frame_ldu'],[0,-8,0])
        auto_applied = await call('transform_submodel',**{**args,'expected_revision':5},
                                  transform={**rotate,'snap':{'axes':['right','up','forward']}})
        self.assertTrue(auto_applied['applied'],auto_applied)
        self.assertEqual(auto_applied['changes'],applied['changes'])
        self.assertEqual(auto_applied['resolved_transform'],proposed)
        self.assertEqual(await call('inspect_model',model_id=parent,expected_revision=6),{**after,'revision':6})
