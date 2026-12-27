"""Centred single-part rotations with verified nearby connector alternatives."""
import json

from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


class CenteredRotationTest(MCPScenarioTestCase):
    async def assembly(self, call, part, base='3034'):
        ref = {'model_id':(await call('create_model',inventory={base:1,part:1}))['model_id']}
        await seed_first(call, **ref,expected_revision=0,part_id=base)
        options = await call('find_placements',**ref,expected_revision=1,part_id=part,quarter_turns=[0])
        mounted = await call('add_part',**ref,expected_revision=1,
                             placement_id=options['candidates'][0]['placement_id'])
        await call('set_model_frame',**ref,expected_revision=2,right='+x',up='-y',forward='-z')
        return {**ref,'expected_revision':3}, mounted['instance_id']

    @mcp_scenario
    async def test_off_center_2x3_brick_keeps_same_footprint(self, call, session, ldraw):
        args, item = await self.assembly(call,'6215')
        before = await call('inspect_model',**args,include_geometry=True)
        old = before['pieces'][-1]
        self.assertEqual(old['geometry']['bounds_local_ldu'][0][0],-20)
        self.assertEqual(old['geometry']['bounds_local_ldu'][1][0],40)
        rotate = {'instance_id':item,'rotate_y_deg':180}
        exact = await call('transform_parts',**args,changes=[rotate],dry_run=True)
        self.assertTrue(exact['valid'],exact)
        row = exact['changes'][0]
        self.assertEqual(row['pivot_local_ldu'],[10,10,0])
        self.assertEqual(row['previous_pivot_position_ldu'],row['pivot_position_ldu'])
        # A change in LDraw origin is necessary to keep the footprint fixed.
        self.assertEqual(row['position_ldu'][0]-old['position_ldu'][0],20)
        preview = await session.call_tool('preview_transforms',{**args,'alternatives':[[rotate]],'views':['top']})
        self.assertFalse(preview.isError,preview.content)
        self.assertEqual(json.loads(preview.content[0].text)['alternatives'][0]['changes'],exact['changes'])
        self.assertEqual(await call('inspect_model',**args,include_geometry=True),before)
        applied = await call('transform_parts',**args,changes=[rotate])
        self.assertTrue(applied['applied'],applied)
        after = await call('inspect_model',model_id=args['model_id'],expected_revision=4,include_geometry=True)
        self.assertEqual(after['pieces'][-1]['geometry']['bounds_model_ldu'],old['geometry']['bounds_model_ldu'])
        self.assertEqual(after['inventory'],before['inventory'])
        self.assertEqual(after['pieces'][-1]['rotation_ldraw'],[-1,0,0,0,1,0,0,0,-1])
        reverse = await call('transform_parts',model_id=args['model_id'],expected_revision=4,changes=[rotate])
        self.assertTrue(reverse['applied'],reverse)
        self.assertEqual(await call('inspect_model',model_id=args['model_id'],expected_revision=5,
                                    include_geometry=True),{**before,'revision':5})

    @mcp_scenario
    async def test_failed_180_rotation_suggests_horizontal_snap(self, call, session, ldraw):
        args, item = await self.assembly(call,'4079')
        before = await call('inspect_model',**args)
        rotate = {'instance_id':item,'rotate_y_deg':180}
        exact = await call('transform_parts',**args,changes=[rotate])
        self.assertFalse(exact['valid'])
        self.assertTrue(exact['suggestion_search']['complete'])
        self.assertEqual(exact['suggested_transform'][0]['translate_frame_ldu'],[0,0,5])
        self.assertEqual(await call('inspect_model',**args),before)
        auto = await call('transform_parts',**args,changes=[{**rotate,'snap':{'axes':['right','up','forward']}}],dry_run=True)
        self.assertTrue(auto['valid'],auto)
        self.assertEqual(auto['resolved_changes'],exact['suggested_transform'])
        result = await call('transform_parts',**args,changes=exact['suggested_transform'])
        self.assertTrue(result['applied'],result)
        self.assertEqual(result['changes'],auto['changes'])

    @mcp_scenario
    async def test_ambiguous_nearby_rotations_are_not_committed(self, call, session, ldraw):
        args, item = await self.assembly(call,'3023','3020')
        before = await call('inspect_model',**args)
        rotate = {'instance_id':item,'rotate_y_deg':90}
        result = await call('transform_parts',**args,changes=[rotate])
        self.assertFalse(result['valid'])
        alternatives = result['suggested_alternatives']
        self.assertGreaterEqual(len(alternatives),2)
        for alternative in alternatives:
            dry = await call('transform_parts',**args,changes=alternative,dry_run=True)
            self.assertTrue(dry['valid'],dry)
        snapped = await call('transform_parts',**args,changes=[{**rotate,'snap':{'axes':['right','up','forward']}}])
        self.assertEqual(snapped['diagnostic']['reason'],'ambiguous_snap')
        self.assertEqual(await call('inspect_model',**args),before)
