"""Placement diagnostics, model frames, corrections and symmetry through MCP."""
from base64 import b64decode
import json
import numpy as np
from test_thumbnail import read_png

from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


class PlacementMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_candidates_are_short_unless_asked(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model', inventory={'3020': 1, '3024': 1}))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='3020')
        args = {**ref, 'expected_revision': 1, 'part_id': '3024'}
        short = (await session.call_tool('find_placements', args)).structuredContent['candidates'][0]
        self.assertNotIn('contacts', short)
        self.assertNotIn('checks', short)
        self.assertIn('placement_id', short)
        rows = [{'source': 'ldraw', 'id': '3024', 'color': 4, 'quantity': 1}]
        brief = await call('resolve_inventory', rows=rows, include_rows=False)
        self.assertNotIn('rows', brief)
        self.assertEqual(len(brief['color_inventory']), 1)

    @mcp_scenario
    async def test_placement_diagnostics(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model', allowed_parts=['3020','3024']))['model_id']}
        seed = await seed_first(call, **ref, expected_revision=0, part_id='3020')
        args = {**ref, 'expected_revision':1, 'part_id':'3024', 'anchor_id':seed['instance_id']}
        before = await call('inspect_model', **ref)
        exact = await call('diagnose_placement', **args, position_ldu=[10,-8,10])
        self.assertTrue(exact['valid'])
        self.assertEqual(exact['evidence']['matched_connections'][0]['instance_id'],seed['instance_id'])
        collision = await call('diagnose_placement', **args, position_ldu=[10,0,10], suggestion_radius_ldu=20)
        self.assertEqual(collision['reasons'],['collision'])
        self.assertEqual(collision['suggestions'][0]['position_ldu'],[10,-8,10])
        self.assertNotIn('placement_id',collision['suggestions'][0])
        await call('diagnose_placement', **args, position_ldu=[10,-8,10],
                   position_frame_ldu=[10,8,-10], expect_error='exactly one')
        self.assertEqual(before,await call('inspect_model', **ref))


    @mcp_scenario
    async def test_model_frame(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model', allowed_parts=['3020','3024']))['model_id']}
        self.assertIsNone((await call('inspect_model', **ref))['reference_frame'])
        seed = await seed_first(call, **ref, expected_revision=0, part_id='3020')
        args = {**ref, 'expected_revision':1, 'part_id':'3024', 'anchor_id':seed['instance_id'], 'limit':64}
        await call('find_placements', **args, quarter_turns_frame=[0], expect_error='Set the model reference frame')
        await call('find_placements', **args, constraints={'orientation':'transverse'},
                   expect_error='Set the model reference frame')
        await call('find_placements', **args, preferences={'centered':True},
                   expect_error='Set the model reference frame')
        old = await call('find_placements', **args)
        old_id = old['candidates'][0]['placement_id']
        before = await call('export_model', **ref, expected_revision=1)
        await call('set_model_frame', **ref, expected_revision=1, forward='+x', up='-y', right='+x',
                   expect_error='orthogonal')
        # Rotated, translated frame: forward +X, right +Z, up -Y.
        frame = {'forward':'+x','up':'-y','right':'+z','origin_ldu':[20,0,-20]}
        result = await call('set_model_frame', **ref, expected_revision=1, **frame)
        self.assertEqual(result['revision'], 2)
        self.assertEqual(result['reference_frame'], frame)
        self.assertEqual(await call('set_model_frame', **ref, expected_revision=2, **frame), result)
        self.assertEqual((await call('export_model', **ref, expected_revision=2))['mpd'], before['mpd'])
        await call('add_part', **ref, expected_revision=2, placement_id=old_id, expect_error='Unknown placement')
        await call('set_model_frame', **ref, expected_revision=1, **frame, expect_error='Stale revision')
        state = await call('inspect_model', **ref)
        self.assertEqual(state['pieces'][0]['position_frame_ldu'], [20,0,-20])
        self.assertEqual(state['reference_frame'], frame)
        args['expected_revision'] = 2
        options = await call('find_placements', **args)
        candidate = next(c for c in options['candidates'] if c['quarter_turns_frame'] is not None)
        x,y,z = candidate['position_ldu']
        self.assertEqual(candidate['position_frame_ldu'], [z+20,-y,x-20])
        filtered = await call('find_placements', **args, position_frame_ldu=candidate['position_frame_ldu'],
                              quarter_turns_frame=[candidate['quarter_turns_frame']])
        self.assertTrue(filtered['candidates'])
        self.assertIn(candidate['placement_id'], [c['placement_id'] for c in filtered['candidates']])
        self.assertTrue(all(c['position_frame_ldu'] == candidate['position_frame_ldu'] for c in filtered['candidates']))
        exact = await call('find_placements', **args, position_ldu=candidate['position_ldu'],
                           rotation_ldraw=candidate['rotation_ldraw'])
        self.assertIn(candidate['placement_id'], [c['placement_id'] for c in exact['candidates']])
        preferred = await call('find_placements', **args,
                               preferences={'orientation':'longitudinal','centered':True,'region':'front'})
        ranks = [c['preference_rank'] for c in preferred['candidates']]
        self.assertTrue(ranks)
        self.assertEqual(ranks, sorted(ranks))
        self.assertTrue(all(rank[0] == 1 for rank in ranks))  # square plate is still valid
        self.assertEqual(preferred['search']['checked'],
                         preferred['search']['verified'] + sum(preferred['rejected'].values()))
        no_match = await call('find_placements', **args, position_frame_ldu=[2000,2000,2000],
                              preferences={'region':'front'})
        self.assertEqual(no_match['diagnostic'], 'all_proposals_filtered')
        self.assertEqual(no_match['search']['filtered_by']['frame'], no_match['filtered_out'])
        self.assertTrue(no_match['complete'])
        await call('find_placements', **args, preferences={'region':'middle'}, expect_error='validation error')
        await call('find_placements', **args, preferences={'unknown':True}, expect_error='validation error')
        ranged = await call('find_placements', **args, bounds_frame_ldu=[[-100,-100,0],[100,100,100]])
        self.assertTrue(ranged['candidates'])
        self.assertTrue(all(c['position_frame_ldu'][2] >= 0 for c in ranged['candidates']))
        for tool, parameters in [('preview_model', {'view':'front'}),
                                 ('preview_changes', {'views':['front'], 'placement_ids':[candidate['placement_id']]})]:
            response = await session.call_tool(tool, {**ref, 'expected_revision':2, **parameters})
            self.assertFalse(response.isError, response.content)
            meta = json.loads(response.content[0].text)
            self.assertEqual(meta['reference_frame'], frame)
            self.assertEqual(meta['ldraw_view'] if tool == 'preview_model' else meta['images'][0]['ldraw_view'], 'positive_x')
            pixels = read_png(b64decode(response.content[1].data))
            for rgb in [(185,42,48),(22,126,67),(36,82,190)]:
                self.assertTrue(np.any(np.all(pixels[:,-120:] == rgb, axis=2)))
        # Signed offsets are independent of frame origin, and apply to the
        # reference's origin, even when the frame uses rotated axes.
        relations = [{'reference_id':seed['instance_id'], 'axis':'forward', 'offset_ldu':10},
                     {'reference_id':seed['instance_id'], 'axis':'right', 'offset_ldu':0}]
        relations[1]['offset_ldu'] = 10
        relative = await call('find_placements', **args, constraints={'relations':relations}, quarter_turns_frame=[0])
        self.assertTrue(relative['candidates'], relative)
        self.assertTrue(all(c['position_ldu'][0] == 10 and c['position_ldu'][2] == 10
                            for c in relative['candidates']))
        none = await call('find_placements', **args, constraints={'orientation':'longitudinal'})
        self.assertTrue(none['complete'])  # square 1x1 plate has no long axis
        self.assertFalse(none['candidates'])
        await call('find_placements', **args, constraints={'relations':[{'reference_id':'missing','axis':'right'}]},
                   expect_error='Unknown constraint reference')
        await call('find_placements', **args, constraints={'relations':[{'reference_id':seed['instance_id'],
                   'axis':'right','tolerance_ldu':-1}]}, expect_error='validation error')
        self.assertEqual(await call('inspect_model', **ref), state)


    @mcp_scenario
    async def test_pivot_rotation(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model',inventory={'4070':1,'3069b':1}))['model_id']}
        anchor = (await seed_first(call, expected_revision=0,part_id='4070',**ref))['instance_id']
        options = await call('find_placements',expected_revision=1,part_id='3069b',anchor_id=anchor,
                             side_studs_only=True,position_ldu=[0,0,-14],
                             rotation_ldraw=[0,0,-1,-1,0,0,0,1,0],**ref)
        item = (await call('add_part',expected_revision=1,placement_id=options['candidates'][0]['placement_id'],**ref))['instance_id']
        await call('set_model_frame',expected_revision=2,right='+x',up='-y',forward='-z',**ref)
        args = {**ref,'expected_revision':3}
        before = await call('inspect_model',**ref)
        await call('transform_parts',**args,changes=[{'instance_id':item,'rotate_x_deg':90,'rotate_z_deg':90}],
                   expect_error='validation error')
        change = {'instance_id':item,'rotate_z_deg':90,'pivot_local_ldu':[-10,8,0],
                  'translate_frame_ldu':[0,8,0],'snap':{'axes':['up']}}
        dry = await call('transform_parts',**args,changes=[change],dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertFalse(dry['applied'])
        self.assertEqual(await call('inspect_model',**ref),before)
        self.assertEqual(dry['resolved_changes'][0]['translate_frame_ldu'],[0,0,0])
        applied = await call('transform_parts',**args,changes=dry['resolved_changes'])
        self.assertTrue(applied['applied'],applied)
        self.assertEqual(applied['changes'],dry['changes'])
        self.assertEqual(applied['changes'][0]['position_ldu'],[10,10,-14])
        self.assertEqual(applied['changes'][0]['checks']['side_stud_contact'],'verified')
        self.assertEqual((await call('undo',expected_revision=4,**ref))['undone'],'transform')
        self.assertEqual(await call('inspect_model',**ref),{**before,'revision':5})


    @mcp_scenario
    async def test_replace_parts(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model',inventory={'3031':1,'3023':1,'3710':1}))['model_id']}
        base = await seed_first(call, expected_revision=0,part_id='3031',**ref)
        anchor = base['instance_id']
        ids = []
        for revision,part,position in [(1,'3023',[0,-8,10]),(2,'3710',[0,-16,10])]:
            options = await call('find_placements',expected_revision=revision,part_id=part,
                                 anchor_id=anchor,position_ldu=position,quarter_turns=[0],**ref)
            placed = await call('add_part',expected_revision=revision,
                                placement_id=options['candidates'][0]['placement_id'],**ref)
            anchor = placed['instance_id']
            ids.append(anchor)
        before = await call('inspect_model',**ref)
        args = {**ref,'expected_revision':3}
        await call('replace_parts',**args,changes=[{'instance_id':ids[0]}],expect_error='validation error')
        changes = [{'instance_id':ids[0],'part_id':'3710','color':4},
                   {'instance_id':ids[1],'part_id':'3023'}]
        dry = await call('replace_parts',**args,changes=changes,dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertFalse(dry['applied'])
        self.assertEqual(await call('inspect_model',**ref),before)
        applied = await call('replace_parts',**args,changes=changes)
        self.assertTrue(applied['applied'],applied)
        self.assertEqual(applied['changes'],dry['changes'])
        state = await call('inspect_model',**ref)
        self.assertEqual(state['pieces'][1]['part_id'],'3710')
        self.assertEqual(state['pieces'][1]['color'],4)
        self.assertEqual(state['pieces'][2]['contacts'],[ids[0]])
        undone = await call('undo',expected_revision=4,**ref)
        self.assertEqual(undone['undone'],'replacement')
        self.assertEqual(await call('inspect_model',**ref),{**before,'revision':5})


    @mcp_scenario
    async def test_transform_parts(self, call, session, ldraw):
        # Real steering wheel and chair on a test plate, in a rotated frame.
        ref = {'model_id':(await call('create_model', inventory={'3034':1,'3829c01':1,'4079':1,'3024':2}))['model_id']}
        seed = await seed_first(call, expected_revision=0, part_id='3034', **ref)
        revision = seed['revision']
        anchor = seed['instance_id']
        ids = []
        for part, position in [('3829c01',[-40,-8,-10]), ('4079',[20,-8,0])]:
            options = await call('find_placements', expected_revision=revision, part_id=part, anchor_id=anchor,
                                 position_ldu=position, quarter_turns=[0], **ref)
            result = await call('add_part', expected_revision=revision, placement_id=options['candidates'][0]['placement_id'], **ref)
            revision = result['revision']
            ids.append(result['instance_id'])
        changes = [{'instance_id':ids[0],'rotate_y_deg':180,'pivot_local_ldu':[0,0,0]},
                   {'instance_id':ids[1],'translate_studs':{'backward':1}}]
        await call('transform_parts', expected_revision=revision, changes=changes, expect_error='Set the model reference frame', **ref)
        frame = await call('set_model_frame', expected_revision=revision, forward='-x', up='-y', right='-z',
                           origin_ldu=[20,0,-20], **ref)
        revision = frame['revision']
        before = await call('inspect_model', include_geometry=True, **ref)
        exported = await call('export_model', expected_revision=revision, **ref)
        pending = await call('find_placements', expected_revision=revision, part_id='3024', anchor_id=anchor, **ref)
        old_id = pending['candidates'][0]['placement_id']
        args = {**ref,'expected_revision':revision}
        await call('transform_parts', **args, changes=[changes[0],changes[0]], expect_error='distinct instance IDs')
        await call('transform_parts', **args, changes=[{'instance_id':'missing','rotate_y_deg':90}], expect_error='Unknown transform instance')
        await call('transform_parts', **args, changes=[{'instance_id':ids[0],'rotate_y_deg':45}], expect_error='validation error')
        invalid = await call('transform_parts', **args, changes=[changes[0],{'instance_id':ids[1],
                              'translate_frame_ldu':[0,0,500]}])
        self.assertFalse(invalid['valid'])
        self.assertFalse(invalid['applied'])
        self.assertEqual(invalid['diagnostic']['reason'],'no_free_contact')
        self.assertEqual(invalid['diagnostic']['instance_id'],ids[1])
        collision = await call('transform_parts', **args, changes=[{'instance_id':ids[1], 'translate_frame_ldu':[0,0,60]}])
        self.assertFalse(collision['valid'])
        self.assertEqual(collision['diagnostic']['reason'],'collision')
        dry = await call('transform_parts', **args, changes=changes, dry_run=True)
        self.assertTrue(dry['valid'], dry)
        self.assertFalse(dry['applied'])
        self.assertEqual(dry['revision'],revision)
        self.assertEqual(await call('inspect_model', include_geometry=True, **ref),before)
        check_preview = await session.call_tool('preview_changes',{**args,'placement_ids':[old_id]})
        self.assertFalse(check_preview.isError) # rejected/dry run preserve candidates
        actual = await call('transform_parts', **args, changes=changes)
        self.assertTrue(actual['valid'])
        self.assertTrue(actual['applied'])
        self.assertEqual(actual['revision'],revision+1)
        self.assertEqual(actual['changes'],dry['changes'])
        self.assertEqual(actual['changes'][0]['rotation_ldraw'],[-1,0,0,0,1,0,0,0,-1])
        self.assertEqual(actual['changes'][1]['position_ldu'],[40,-8,0])
        state = await call('inspect_model', include_geometry=True, **ref)
        self.assertEqual([p['instance_id'] for p in state['pieces']],[p['instance_id'] for p in before['pieces']])
        self.assertEqual(state['pieces'][0],before['pieces'][0])
        self.assertEqual(state['inventory'],before['inventory'])
        new_export = await call('export_model', expected_revision=revision+1, **ref)
        self.assertNotEqual(new_export['sha256'],exported['sha256'])
        self.assertEqual(new_export['bom'],exported['bom'])
        await call('transform_parts', **args, changes=changes, expect_error='Stale revision')
        await call('add_part', expected_revision=revision+1, placement_id=old_id, expect_error='Unknown placement', **ref)
        noop = await call('transform_parts', expected_revision=revision+1, changes=[{'instance_id':ids[0]}], **ref)
        self.assertTrue(noop['valid'])
        self.assertFalse(noop['applied'])
        self.assertEqual(noop['revision'],revision+1)
        undone = await call('undo', expected_revision=revision+1, **ref)
        self.assertEqual(undone['undone'],'transform')
        self.assertEqual(set(undone['instance_ids']),set(ids))
        self.assertEqual(await call('inspect_model', include_geometry=True, **ref),{**before,'revision':revision+2})
        self.assertEqual((await call('export_model', expected_revision=revision+2, **ref))['mpd'],exported['mpd'])
        # A detached dependent piece must not silently follow its selected support.
        ref = {'model_id':(await call('create_model', inventory={'3020':1,'3024':2}))['model_id']}
        seed = await seed_first(call, expected_revision=0, part_id='3020', **ref)
        anchor,revision = seed['instance_id'],seed['revision']
        ids = []
        for y in (-8,-16):
            options = await call('find_placements', expected_revision=revision, part_id='3024', anchor_id=anchor,
                                 position_ldu=[-10,y,10],quarter_turns=[0], **ref)
            result = await call('add_part', expected_revision=revision,placement_id=options['candidates'][0]['placement_id'],**ref)
            anchor,revision = result['instance_id'],result['revision']
            ids.append(anchor)
        revision = (await call('set_model_frame', expected_revision=revision, forward='-z', up='-y',right='+x',**ref))['revision']
        before = await call('inspect_model', **ref)
        detached = await call('transform_parts',expected_revision=revision,
                              changes=[{'instance_id':ids[0],'translate_studs':{'right':1}}],**ref)
        self.assertFalse(detached['valid'])
        self.assertEqual(detached['diagnostic'],{'instance_id':ids[1],'reason':'no_free_contact','selected':False})
        self.assertEqual(await call('inspect_model', **ref),before)
        # Both *explicit* individual corrections are validated as one final state.
        shifted = await call('transform_parts',expected_revision=revision,
                             changes=[{'instance_id':i,'translate_studs':{'right':1}} for i in ids],**ref)
        self.assertTrue(shifted['applied'],shifted)
        self.assertEqual([p['position_ldu'] for p in shifted['changes']],[[10,-8,10],[10,-16,10]])

        # MCP schema and exact suggestion / snap on a real multilevel slope.
        ref = {'model_id':(await call('create_model', inventory={'3666':1,'3023':1,'11477':1}))['model_id']}
        seed = await seed_first(call, expected_revision=0, part_id='3666', **ref)
        revision = seed['revision']
        for part, position, turn in [('3023',[0,-8,0],0),('11477',[20,-8,0],1)]:
            options = await call('find_placements', expected_revision=revision, part_id=part,
                                 position_ldu=position, quarter_turns=[turn], **ref)
            mounted = await call('add_part', expected_revision=revision,
                                 placement_id=options['candidates'][0]['placement_id'], **ref)
            revision = mounted['revision']
        slope = mounted['instance_id']
        revision = (await call('set_model_frame', expected_revision=revision, forward='-z',
                               up='-y',right='+x',**ref))['revision']
        change = {'instance_id':slope,'rotate_y_deg':180}
        exact = await call('transform_parts',expected_revision=revision,changes=[change],**ref)
        self.assertFalse(exact['valid'])
        self.assertEqual(exact['suggested_transform'][0]['translate_frame_ldu'],[0,-8,0])
        snapped = await call('transform_parts',expected_revision=revision,
                             changes=[{**change,'snap':{'axes':['up']}}],dry_run=True,**ref)
        self.assertTrue(snapped['valid'],snapped)
        self.assertEqual(snapped['snap']['adjustments'][0]['delta_frame_ldu'],[0,-8,0])
        applied = await call('transform_parts',expected_revision=revision,
                             changes=snapped['resolved_changes'],**ref)
        self.assertTrue(applied['applied'],applied)
        self.assertEqual(applied['changes'],snapped['changes'])


    @mcp_scenario
    async def test_relative_regions(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model', allowed_parts=['3021', '3024']))['model_id']}
        seed = await seed_first(call, expected_revision=0, part_id='3021', **ref)
        args = {'expected_revision': 1, 'part_id': '3024', 'anchor_id': seed['instance_id'], **ref}
        edge = await call('find_placements', anchor_top_region='max_z', anchor_quarter_turns=[0], **args)
        self.assertEqual([x['position_ldu'] for x in edge['candidates']],
                         [[0, -8, 10], [-20, -8, 10], [20, -8, 10]])
        self.assertEqual(edge['candidates'][0]['anchor_alignment']['center_offset_xz_ldu'], [0, 10])
        corner = await call('find_placements', anchor_top_region='min_x_max_z',
                            anchor_quarter_turns=[0], **args)
        self.assertEqual([x['position_ldu'] for x in corner['candidates']], [[-20, -8, 10]])
        center = await call('find_placements', anchor_top_region='center', **args)
        self.assertEqual(center['candidates'], [])
        self.assertTrue(center['complete'])
        await call('find_placements', anchor_top_region='max_z', side_studs_only=True,
                   expect_error='conflicts', **args)
        await call('find_placements', anchor_top_region='max_z',
                   expect_error='anchor_id is required', **{**args, 'anchor_id': None})
        await call('find_placements', anchor_top_region='max_z',
                   expect_error='Unknown anchor', **{**args, 'anchor_id': 'missing'})
        await call('find_placements', anchor_top_region='max_z',
                   expect_error='Part is not allowed', **{**args, 'part_id': '3004'})

        no_studs = {'model_id': (await call('create_model', allowed_parts=['3070b', '3024']))['model_id']}
        tile = await seed_first(call, expected_revision=0, part_id='3070b', **no_studs)
        await call('find_placements', expected_revision=1, part_id='3024', anchor_id=tile['instance_id'],
                   anchor_top_region='center', expect_error='no known top studs', **no_studs)


    @mcp_scenario
    async def test_symmetric_clearance(self, call, session, ldraw):
        # Two individually valid 2x3 bricks can intersect across the mirror
        # plane. The result must exclude this pair without changing the model.
        ref = {'model_id': (await call('create_model', allowed_parts=['3020', '3002']))['model_id']}
        plate = await seed_first(call, expected_revision=0, part_id='3020', **ref)
        args = {'expected_revision': 1, 'anchor_id': plate['instance_id'], 'part_id': '3002', **ref}
        for x in (-10, 10):
            single = await call('find_placements', position_ldu=[x, -24, 0], quarter_turns=[0], **args)
            self.assertTrue(single['candidates'])
        before = await call('inspect_model', **ref)
        pairs = await call('find_symmetric_placements', negative_quarter_turns=[0], limit=64, **args)
        self.assertTrue(pairs['complete'])
        self.assertGreater(pairs['rejected'].get('collision', 0), 0)
        self.assertTrue(pairs['candidates'])
        self.assertTrue(all(pair['placements'][0]['position_ldu'][0] <= -30 for pair in pairs['candidates']))
        pair_id = pairs['candidates'][0]['pair_id']
        result = await session.call_tool('preview_changes', {**ref, 'expected_revision':1, 'placement_ids':[pair_id]})
        self.assertFalse(result.isError, result.content)
        data = json.loads(result.content[0].text)['candidates'][0]
        self.assertEqual(data['kind'], 'pair')
        self.assertEqual(len(data['pieces']), 2)
        self.assertEqual(result.content[1].type, 'image')

        self.assertEqual(await call('inspect_model', **ref), before)


    @mcp_scenario
    async def test_frame_mirror(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model', inventory={'3020':1,'3024':4}))['model_id']}
        base = await seed_first(call, expected_revision=0, part_id='3020', **ref)
        revision = base['revision']
        anchors = []
        for x in (-10,30):
            options = await call('find_placements', expected_revision=revision, part_id='3024',
                                 anchor_id=base['instance_id'], position_ldu=[x,-8,10], quarter_turns=[0], **ref)
            mounted = await call('add_part', expected_revision=revision,
                                 placement_id=options['candidates'][0]['placement_id'], **ref)
            revision = mounted['revision']
            anchors.append(mounted['instance_id'])
        args = {**ref,'expected_revision':revision,'part_id':'3024','anchor_id':anchors[0],
                'positive_anchor_id':anchors[1], 'mirror_plane_frame':'forward', 'limit':64}
        await call('find_symmetric_placements', **args, expect_error='Set the model reference frame')
        frame = await call('set_model_frame', expected_revision=revision, forward='+x', up='-y', right='+z',
                           origin_ldu=[10,0,-10], **ref)
        revision = frame['revision']
        args['expected_revision'] = revision
        await call('find_symmetric_placements', **args, mirror_axis='z', expect_error='Choose mirror_axis')
        await call('find_symmetric_placements', **{**args,'positive_anchor_id':'missing'}, expect_error='Unknown positive anchor')
        await call('find_symmetric_placements', **{**args,'mirror_plane_frame':None}, expect_error='Separate contact anchors')
        before = await call('inspect_model', **ref)
        pairs = await call('find_symmetric_placements', **args, negative_quarter_turns=[0])
        self.assertTrue(pairs['complete'], pairs)
        self.assertTrue(pairs['candidates'], pairs)
        for pair in pairs['candidates']:
            a,b = pair['placements']
            self.assertEqual(a['position_frame_ldu'], [20,16,-20])
            self.assertEqual(b['position_frame_ldu'], [20,16,20])
            self.assertEqual(a['quarter_turns_frame'], 0)
            self.assertIn(anchors[0], a['contacts'])
            self.assertIn(anchors[1], b['contacts'])
        self.assertEqual(await call('inspect_model', **ref), before)
        added = await call('add_part', expected_revision=revision,
                           placement_id=pairs['candidates'][0]['pair_id'], **ref)
        self.assertEqual(added['revision'], revision+1)
        after = await call('inspect_model', **ref)
        self.assertEqual(next(row['remaining'] for row in after['inventory'] if row['part_id']=='3024'),0)
        shortage = await call('find_symmetric_placements', **{**args,'expected_revision':added['revision']})
        self.assertEqual(shortage['diagnostic'], 'insufficient_inventory')

