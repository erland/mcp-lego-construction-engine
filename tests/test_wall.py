"""Build and export a low wall using the actual local MCP transport."""
import asyncio
from base64 import b64decode
import json

import numpy as np
from test_thumbnail import read_png
import hashlib
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class WallTest(unittest.TestCase):
    def test_build_models_through_mcp(self):
        asyncio.run(self.build_wall())

    async def build_wall(self):
        ldraw = Path(os.environ['LDRAW_ROOT']).resolve()
        with tempfile.TemporaryDirectory() as cache:
            params = StdioServerParameters(
                command=sys.executable,
                args=['-m', 'lego_engine.mcp_server', '--ldraw', str(ldraw), '--cache', cache],
                env={'PYTHONPATH': os.environ['PYTHONPATH']},
            )
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                await self.exercise(session, ldraw)

    async def exercise(self, session, ldraw):
        async def call(name, expect_error=None, **args):
            result = await session.call_tool(name, args)
            if expect_error:
                self.assertTrue(result.isError, name)
                self.assertIn(expect_error, result.content[0].text)
                return
            self.assertFalse(result.isError, f'{name}: {result.content}')
            return result.structuredContent

        all_parts = (await call('create_model'))['model_id']
        self.assertIn('3001', [p['part_id'] for p in (await call('list_parts', model_id=all_parts, query='3001'))['result']])
        await self.exercise_part_preview(call, session, all_parts)
        await self.exercise_identity_import(call, session)
        await self.exercise_model_frame(call, session)
        await self.exercise_placement_diagnostics(call)
        await self.exercise_transform_parts(call, session)
        await self.exercise_pivot_rotation(call)
        await self.exercise_replace_parts(call)
        await self.exercise_catalog(call, all_parts)
        await self.exercise_geometric_catalog(call)
        empty = (await call('create_model', allowed_parts=[]))['model_id']
        self.assertEqual((await call('list_parts', model_id=empty))['result'], [])
        await call('preview_model', expect_error='Modellen har inga delar', model_id=empty, expected_revision=0)
        model = await call('create_model', allowed_parts=['3034', '3004', '3023'])
        ref = {'model_id': model['model_id']}
        self.assertEqual([p['part_id'] for p in (await call('list_parts', query='brick', **ref))['result']], ['3004'])
        await call('seed_part', expect_error='not allowed', expected_revision=0, part_id='3001', **ref)
        base = await call('seed_part', expected_revision=0, part_id='3034', color=7, **ref)

        async def brick_options(revision):
            return await call('find_placements', expected_revision=revision, part_id='3004',
                              color=4, anchor_id=base['instance_id'], limit=64, **ref)

        before = await brick_options(1)
        self.assertFalse(before['complete'])
        aligned = [c for c in before['candidates'] if c['quarter_turns'] == 0]
        left = min((c for c in aligned if c['position_ldu'][0] < 0),
                   key=lambda c: (abs(c['position_ldu'][0]), abs(c['position_ldu'][2]), c['position_ldu'][2]))
        # Compare actual alternatives through MCP without changing revision or inventory.
        other = next(c for c in aligned if c['position_ldu'][0] > 0)
        ids = [left['placement_id'], other['placement_id']]
        snapshot_before = await call('inspect_model', **ref)
        args = {**ref, 'expected_revision': 1, 'placement_ids': ids}
        compare = await session.call_tool('preview_placements', {**args, 'views': ['isometric', 'top']})
        self.assertFalse(compare.isError, compare.content)
        meta = json.loads(compare.content[0].text)
        self.assertEqual([x['placement_id'] for x in meta['candidates']], ids)
        self.assertEqual([x['number'] for x in meta['candidates']], [1, 2])
        self.assertEqual([x['column'] for x in meta['candidates']], [1, 2])
        self.assertEqual([x['view'] for x in meta['images']], ['isometric', 'top'])
        for image in compare.content[1:]:
            self.assertEqual((image.type, image.mimeType), ('image', 'image/png'))
            pixels = read_png(b64decode(image.data, validate=True))
            self.assertEqual(pixels.shape, (324, 960, 3))
            for x in (0, 480):
                tile = pixels[24:, x:x+480]
                self.assertGreater(np.count_nonzero((tile[:,:,0] > tile[:,:,1]*1.8) &
                                                     (tile[:,:,2] > tile[:,:,1]*1.4)), 100)
                self.assertTrue(np.any(pixels[:24, x:x+480] < 100))  # visible number
            self.assertFalse(np.array_equal(pixels[:, :480], pixels[:, 480:]))
        self.assertEqual(await call('inspect_model', **ref), snapshot_before)
        await call('preview_placements', expect_error='Unknown placement', **{**args, 'placement_ids':['unknown']})
        await call('preview_placements', expect_error='distinct placement', **{**args, 'placement_ids':[ids[0]]*2})
        await call('preview_placements', expect_error='distinct views', **args, views=['top', 'top'])
        await call('preview_placements', expect_error='validation error', **{**args, 'placement_ids':ids*3})
        await call('preview_placements', expect_error='Stale revision', **{**args, 'expected_revision':0})
        actual = await session.call_tool('preview_placements', {**args, 'highlight_new_parts':False,
                                                               'dim_existing_parts':False})
        self.assertFalse(actual.isError)
        self.assertNotEqual(actual.content[1].data, compare.content[1].data)

        first = await call('add_part', expected_revision=1, placement_id=left['placement_id'], **ref)
        await call('preview_placements', expect_error='Unknown placement', **{**args, 'expected_revision':2})

        await call('add_part', expect_error='Stale revision', expected_revision=1, placement_id=left['placement_id'], **ref)
        await call('add_part', expect_error='Unknown placement', expected_revision=2, placement_id=left['placement_id'], **ref)
        self.assertEqual(len((await call('inspect_model', **ref))['pieces']), 2)
        after = await brick_options(2)
        self.assertGreater(after['rejected']['collision'], 0)
        self.assertNotIn((left['position_ldu'], 0), [(c['position_ldu'], c['quarter_turns']) for c in after['candidates']])
        right = next(c for c in after['candidates'] if c['quarter_turns'] == 0
                     and c['position_ldu'][0] == -left['position_ldu'][0]
                     and c['position_ldu'][2] == left['position_ldu'][2])
        second = await call('add_part', expected_revision=2, placement_id=right['placement_id'], **ref)

        async def cap_options(revision):
            result = await call('find_placements', expected_revision=revision, part_id='3023',
                                color=15, anchor_id=first['instance_id'], **ref)
            return next(c for c in result['candidates'] if c['quarter_turns'] == 0
                        and set(c['contacts']) == {first['instance_id'], second['instance_id']})

        cap = await cap_options(3)
        await call('add_part', expected_revision=3, placement_id=cap['placement_id'], **ref)
        await call('undo', expected_revision=4, **ref)
        self.assertEqual(len((await call('inspect_model', **ref))['pieces']), 3)
        cap = await cap_options(5)
        await call('add_part', expected_revision=5, placement_id=cap['placement_id'], **ref)

        # Actual image content over stdio MCP, not base64 text or a URL.
        images = {}
        for view in ('isometric', 'opposite', 'top', 'bottom', 'positive_x', 'negative_x', 'positive_z', 'negative_z'):
            result = await session.call_tool('preview_model', {**ref, 'expected_revision': 6, 'view': view})
            self.assertFalse(result.isError, result.content)
            info, block = result.content
            metadata = json.loads(info.text)
            self.assertEqual(metadata['view'], view)
            self.assertEqual(metadata['revision'], 6)
            self.assertTrue(metadata['visual_preview_only'])
            self.assertEqual(block.type, 'image')
            self.assertEqual(block.mimeType, 'image/png')
            data = b64decode(block.data, validate=True)
            pixels = read_png(data)
            self.assertEqual(pixels.shape, (metadata['height'], metadata['width'], 3))
            self.assertGreater(len(np.unique(pixels.reshape(-1, 3), axis=0)), 1)
            self.assertGreater(np.count_nonzero(np.any(pixels != pixels[0, 0], axis=2)), 100)
            images[view] = data
        self.assertNotEqual(images['top'], images['bottom'])
        self.assertNotEqual(images['isometric'], images['positive_x'])
        self.assertEqual((await session.call_tool('preview_model', {**ref, 'expected_revision': 6})).content[1].data,
                         (await session.call_tool('preview_model', {**ref, 'expected_revision': 6, 'view': 'isometric'})).content[1].data)
        await call('preview_model', expect_error='Stale revision', expected_revision=5, **ref)
        await call('preview_model', expect_error='validation error', expected_revision=6, view='arbitrary', **ref)
        self.assertEqual((await call('inspect_model', **ref))['revision'], 6)

        export = await call('export_model', expected_revision=6, **ref)
        self.assertEqual(export['physical_build'], 'not_tested')
        self.assertEqual(export['sha256'], hashlib.sha256(export['mpd'].encode()).hexdigest())
        self.assertEqual(export['bom'], [
            {'part_id': '3004', 'color': 4, 'quantity': 2},
            {'part_id': '3023', 'color': 15, 'quantity': 1},
            {'part_id': '3034', 'color': 7, 'quantity': 1},
        ])
        lines = export['mpd'].splitlines()
        self.assertEqual((lines[0], lines[-1], lines.count('0 STEP')), ('0 FILE model.ldr', '0 NOFILE', 3))
        parts = [line.split() for line in lines if line.startswith('1 ')]
        self.assertEqual([line[-1] for line in parts], ['3034.dat', '3004.dat', '3004.dat', '3023.dat'])
        for line in parts:
            self.assertEqual(len(line), 15)
            self.assertTrue(all(math.isfinite(float(value)) for value in line[2:14]))
            self.assertTrue((ldraw / 'parts' / line[-1]).is_file())
        if out := os.environ.get('WALL_MPD'):
            Path(out).write_bytes(export['mpd'].encode())
        await self.exercise_axles(call, ldraw)
        await self.exercise_pins(call)
        await self.exercise_clips(call)
        await self.exercise_hinges(call)
        await self.exercise_bodywork(call)
        await self.exercise_roof_bridge(call)
        await self.exercise_engine_scoop(call)
        await self.exercise_targeted_60312(call, session)
        await self.exercise_relative_regions(call)
        await self.exercise_city_wheels(call)
        await self.exercise_wheel_bar_families(call)
        await self.exercise_symmetric_clearance(call, session)
        await self.exercise_frame_mirror(call)
        await self.exercise_inventory_counts(call)
        await self.exercise_color_inventory(call)
        await self.exercise_rim_hubs(call)
        await self.exercise_tyre_profiles(call)
        await self.exercise_heavy_wheels(call)
        await self.exercise_hollow_wheel_pins(call)
        await self.exercise_vehicle_base(call)
        await self.exercise_vehicle_body(call)
        await self.exercise_part_ids(call)
        await self.exercise_wide_wheels(call)
        await self.exercise_brackets(call)
        await self.exercise_wings_and_arches(call)
        await self.exercise_accessories(call)
        await self.exercise_catalog_categories(call)
        await self.exercise_curved_sockets(call)
        await self.exercise_claw_clips(call)
        await self.exercise_doors_windows(call)
        await self.exercise_side_studs(call)

    async def exercise_wheel_bar_families(self, call):
        for seed, moving, category, capability, check in (
            ('21445','93595','Wheel','wheel_pin_bore','wheel_pin_contact'),
            ('30374','31990','Minifig Accessory','bar_socket','bar_socket_contact'),
            ('30374','30162','Minifig Accessory','bar_socket','bar_socket_contact'),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=[seed,moving]))['model_id']}
            rows = (await call('list_parts', category=category, required_connections=[capability], **ref))['result']
            self.assertEqual([r['part_id'] for r in rows], [moving])
            anchor = (await call('seed_part', expected_revision=0, part_id=seed, **ref))['instance_id']
            options = (await call('find_placements', expected_revision=1, part_id=moving,
                                  anchor_id=anchor, **ref))['candidates']
            self.assertTrue(options)
            self.assertEqual(options[0]['checks'][check], 'verified')
            await call('add_part', expected_revision=1, placement_id=options[0]['placement_id'], **ref)
            export = await call('export_model', expected_revision=2, **ref)
            self.assertIn(f'{moving}.dat', export['mpd'])

    async def exercise_placement_diagnostics(self, call):
        ref = {'model_id':(await call('create_model', allowed_parts=['3020','3024']))['model_id']}
        seed = await call('seed_part', **ref, expected_revision=0, part_id='3020')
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

    async def exercise_model_frame(self, call, session):
        ref = {'model_id':(await call('create_model', allowed_parts=['3020','3024']))['model_id']}
        self.assertIsNone((await call('inspect_model', **ref))['reference_frame'])
        seed = await call('seed_part', **ref, expected_revision=0, part_id='3020')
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
                                 ('preview_placements', {'views':['front'], 'placement_ids':[candidate['placement_id']]})]:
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

    async def exercise_pivot_rotation(self, call):
        ref = {'model_id':(await call('create_model',inventory={'4070':1,'3069b':1}))['model_id']}
        anchor = (await call('seed_part',expected_revision=0,part_id='4070',**ref))['instance_id']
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

    async def exercise_replace_parts(self, call):
        ref = {'model_id':(await call('create_model',inventory={'3031':1,'3023':1,'3710':1}))['model_id']}
        base = await call('seed_part',expected_revision=0,part_id='3031',**ref)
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

    async def exercise_transform_parts(self, call, session):
        # Real steering wheel and chair on a test plate, in a rotated frame.
        ref = {'model_id':(await call('create_model', inventory={'3034':1,'3829c01':1,'4079':1,'3024':2}))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='3034', **ref)
        revision = seed['revision']
        anchor = seed['instance_id']
        ids = []
        for part, position in [('3829c01',[-40,-8,-10]), ('4079',[20,-8,0])]:
            options = await call('find_placements', expected_revision=revision, part_id=part, anchor_id=anchor,
                                 position_ldu=position, quarter_turns=[0], **ref)
            result = await call('add_part', expected_revision=revision, placement_id=options['candidates'][0]['placement_id'], **ref)
            revision = result['revision']
            ids.append(result['instance_id'])
        changes = [{'instance_id':ids[0],'rotate_y_deg':180},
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
        check_preview = await session.call_tool('preview_placements',{**args,'placement_ids':[old_id]})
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
        seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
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
        seed = await call('seed_part', expected_revision=0, part_id='3666', **ref)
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

    async def exercise_part_preview(self, call, session, model_id):
        from lego_engine.mechanics import ROTATIONS
        snapshot = await call('inspect_model', model_id=model_id)
        for part, turns, count in [('3829c01', [0,2], 2), ('30413', [1,3], 4)]:
            result = await session.call_tool('preview_part', {
                'part_id':part, 'color':4, 'quarter_turns':turns,
                'views':['isometric','top'], 'show_connectors':True})
            self.assertFalse(result.isError, result.content)
            meta = json.loads(result.content[0].text)
            self.assertEqual(meta['ldraw_id'], part)
            self.assertEqual(meta['connector_metadata'], 'identified')
            self.assertEqual(meta['connector_count'], count)
            self.assertEqual(meta['connector_markers_shown'], count)
            self.assertEqual(len(meta['connectors_local_ldu']), count)
            self.assertEqual([o['quarter_turns'] for o in meta['orientations']], turns)
            self.assertEqual([o['rotation_ldraw'] for o in meta['orientations']],
                             [list(ROTATIONS[t]) for t in turns])
            self.assertEqual([o['column'] for o in meta['orientations']], [1,2])
            self.assertEqual([i['view'] for i in meta['images']], ['isometric','top'])
            for image in result.content[1:]:
                self.assertEqual((image.type, image.mimeType), ('image','image/png'))
                pixels = read_png(b64decode(image.data, validate=True))
                self.assertEqual(pixels.shape, (324,960,3))
                for x in (0,480):
                    geometry = pixels[24:, x:x+360]
                    self.assertTrue(np.any(np.all(geometry == (20,245,230), axis=2)))
                    panel = pixels[24:, x+360:x+480]
                    for rgb in [(185,42,48),(22,126,67),(36,82,190)]:
                        self.assertTrue(np.any(np.all(panel == rgb, axis=2)))
                self.assertFalse(np.array_equal(pixels[24:,:360], pixels[24:,480:840]))
        printed = await session.call_tool('preview_part', {'part_id':'3010pb332', 'color':4})
        self.assertFalse(printed.isError, printed.content)
        meta = json.loads(printed.content[0].text)
        self.assertEqual(meta['ldraw_id'], '3010p76')
        self.assertEqual(meta['connector_markers_shown'], 0)
        self.assertEqual([o['quarter_turns'] for o in meta['orientations']], [0,1,2,3])
        self.assertEqual(read_png(b64decode(printed.content[1].data)).shape, (648,960,3))
        await call('preview_part', expect_error='distinct quarter_turns', part_id='3829c01', quarter_turns=[0,0])
        await call('preview_part', expect_error='validation error', part_id='3829c01', quarter_turns=[4])
        await call('preview_part', expect_error='distinct views', part_id='3829c01', views=['top','top'])
        await call('preview_part', expect_error='Unknown or unsupported catalog part', part_id='nonexistent')
        await call('preview_part', expect_error='invalid LDraw part color', part_id='3829c01', color=24)
        self.assertEqual(await call('inspect_model', model_id=model_id), snapshot)

    async def exercise_identity_import(self, call, session):
        from lego_engine.thumbnail import DIGITS, BACKGROUND
        rows = [{'source':'element','id':'302301','quantity':2},
                {'source':'element','id':'300421','quantity':1},
                {'source':'ldraw','id':'3024','color':1,'quantity':1}]
        result = await call('resolve_inventory', rows=rows)
        self.assertTrue(result['complete'],result)
        ref = {'model_id':(await call('create_model', color_inventory=result['color_inventory']))['model_id']}
        before = await call('inspect_model', **ref)
        listed = (await call('list_parts', **ref))['result']
        response = await session.call_tool('preview_catalog_parts',{**ref,'limit':3})
        self.assertFalse(response.isError,response.content)
        meta = json.loads(response.content[0].text)
        self.assertEqual([r['part_id'] for r in meta['rows']],[r['part_id'] for r in listed])
        self.assertEqual([r['preview_color'] for r in meta['rows']],[r['color'] for r in listed])
        self.assertEqual([r['number'] for r in meta['rows']],[1,2,3])
        self.assertTrue(all(r['preview_available'] for r in meta['rows']))
        pixels = read_png(b64decode(response.content[1].data))
        self.assertEqual(pixels.shape,(648,960,3))
        for i in range(3):
            y,x = (i//2)*324,(i%2)*480
            glyph = np.array([[c=='1' for c in r] for r in DIGITS[i+1].split()])
            glyph = np.repeat(np.repeat(glyph,3,axis=0),3,axis=1)
            self.assertTrue(np.array_equal(np.all(pixels[y+4:y+19,x+12:x+21]==(28,39,49),axis=2),glyph))
            self.assertGreater(np.count_nonzero(np.any(pixels[y+24:y+324,x:x+480]!=BACKGROUND,axis=2)),100)
        self.assertEqual(await call('inspect_model', **ref),before)
        empty = await session.call_tool('preview_catalog_parts',{**ref,'query':'no-such-part'})
        self.assertFalse(empty.isError)
        self.assertEqual(len(empty.content),1)
        self.assertEqual(json.loads(empty.content[0].text)['rows'],[])
        await call('preview_catalog_parts', **ref, limit=7, expect_error='validation error')
        await call('resolve_inventory', rows=[{'source':'element','id':'302301','quantity':True}],
                   expect_error='validation error')

    async def exercise_axles(self, call, ldraw):
        parts = ['3034', '3700', '3706', '3482c01']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        self.assertEqual((await call('list_parts', category='Wheel', **ref))['result'][0]['connections'], ['axle_hole'])
        base = await call('seed_part', expected_revision=0, part_id=parts[0], color=4, **ref)
        revision = base['revision']

        async def options(part_id, anchor_id):
            return await call('find_placements', expected_revision=revision, part_id=part_id,
                              anchor_id=anchor_id, limit=64, **ref)

        async def place(result, choose):
            nonlocal revision
            candidate = next(c for c in result['candidates'] if choose(c))
            step = await call('add_part', expected_revision=revision, placement_id=candidate['placement_id'], **ref)
            revision = step['revision']
            return step['instance_id'], candidate

        # Design selects axles at distinct points on the chassis and one wheel at each end.
        # All poses used for construction come from the engine's placement IDs.
        for side in (-1, 1):
            holder_id, holder = await place(
                await options('3700', base['instance_id']),
                lambda c: c['position_ldu'][0] == side * 40 and c['position_ldu'][2] == -10
                and c['quarter_turns'] == 0,
            )
            axle_id, axle = await place(
                await options('3706', holder_id),
                lambda c: c['position_ldu'][2] == holder['position_ldu'][2]
                and c['checks']['axle_contact'] == 'verified',
            )
            center = axle['position_ldu'][2]
            left = await options('3482c01', axle_id)
            _, wheel = await place(left, lambda c: c['position_ldu'][2] < center - 30 and c['rotation_ldraw'][4] == 1)
            self.assertEqual(wheel['contacts'], [axle_id])
            self.assertEqual(wheel['checks']['axle_contact'], 'verified')
            self.assertEqual(wheel['checks']['stud_contact'], 'not_applicable')
            self.assertEqual(wheel['checks']['physical_build'], 'not_tested')
            right = await options('3482c01', axle_id)
            self.assertGreater(right['rejected']['collision'], 0)
            self.assertFalse(any(c['position_ldu'] == wheel['position_ldu'] for c in right['candidates']))
            await place(right, lambda c: c['position_ldu'][2] > center + 30 and c['rotation_ldraw'][4] == 1)
            self.assertFalse((await options('3482c01', axle_id))['candidates'])

        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id']: row['quantity'] for row in export['bom']}, {
            '3034': 1, '3700': 2, '3706': 2, '3482c01': 4,
        })
        lines = export['mpd'].splitlines()
        self.assertEqual(lines.count('0 STEP'), 8)
        self.assertTrue(all((ldraw / 'parts' / line.split()[-1]).is_file() for line in lines if line.startswith('1 ')))
        if out := os.environ.get('CAR_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        second = {'model_id': (await call('create_model', allowed_parts=['3705', '56145']))['model_id']}
        base = await call('seed_part', expected_revision=0, part_id='3705', **second)
        result = await call('find_placements', expected_revision=1, part_id='56145',
                            anchor_id=base['instance_id'], **second)
        self.assertTrue(any(c['checks']['axle_contact'] == 'verified' for c in result['candidates']))

    async def exercise_pins(self, call):
        parts = ['32316', '32523', '2780', '3673']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        self.assertEqual((await call('list_parts', query='2780', **ref))['result'][0]['connections'], ['pin_friction'])
        self.assertEqual((await call('list_parts', query='3673', **ref))['result'][0]['connections'], ['pin'])
        base = await call('seed_part', expected_revision=0, part_id=parts[0], **ref)
        revision = base['revision']

        async def options(part_id, anchor_id):
            return await call('find_placements', expected_revision=revision, part_id=part_id,
                              anchor_id=anchor_id, limit=64, **ref)

        async def place(result, choose):
            nonlocal revision
            candidate = next(c for c in result['candidates'] if choose(c))
            self.assertEqual(candidate['checks']['pin_contact'], 'verified')
            self.assertEqual(candidate['checks']['axle_contact'], 'not_applicable')
            step = await call('add_part', expected_revision=revision, placement_id=candidate['placement_id'], **ref)
            revision = step['revision']
            return step['instance_id'], candidate

        crossbeams = []
        # The client selects opposite ends and a square outline from returned placements.
        for end, pin in ((-40, '2780'), (40, '3673')):
            pin_id, placement = await place(
                await options(pin, base['instance_id']),
                lambda c: c['position_ldu'] == [0, -10, end],
            )
            after = await options(pin, base['instance_id'])
            self.assertTrue(any(c['position_ldu'][2] != end for c in after['candidates']))
            self.assertFalse(any(c['position_ldu'] == placement['position_ldu'] for c in after['candidates']))
            beam_id, _ = await place(
                await options('32523', pin_id),
                lambda c: c['position_ldu'] == [20, -20, end] and abs(c['rotation_ldraw'][2]) == 1,
            )
            crossbeams.append(beam_id)

        frame_pins = []
        for end, beam, pin in zip((-40, 40), crossbeams, ('2780', '3673')):
            pin_id, _ = await place(await options(pin, beam), lambda c: c['position_ldu'] == [40, -10, end])
            frame_pins.append(pin_id)
        _, closure = await place(
            await options('32316', frame_pins[0]),
            lambda c: c['position_ldu'] == [40, 0, 0] and set(c['contacts']) == set(frame_pins),
        )
        self.assertEqual(closure['checks']['formblocks_overlap'], 'verified')
        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id']: row['quantity'] for row in export['bom']}, dict.fromkeys(parts, 2))
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 7)
        if out := os.environ.get('FRAME_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        wrong = {'model_id': (await call('create_model', allowed_parts=['32064c', '2780', '3673']))['model_id']}
        holder = await call('seed_part', expected_revision=0, part_id='32064c', **wrong)
        for pin in ('2780', '3673'):
            denied = await call('find_placements', expected_revision=1, part_id=pin,
                                anchor_id=holder['instance_id'], **wrong)
            self.assertEqual(denied['candidates'], [])

    async def exercise_clips(self, call):
        parts = ['30374', '4085c', '61252', '15712']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        bars = (await call('list_parts', category='Bar', **ref))['result']
        self.assertEqual([(part['part_id'], part['connections']) for part in bars], [('30374', ['bar'])])
        base = await call('seed_part', expected_revision=0, part_id=parts[0], **ref)
        revision = base['revision']

        async def options(part_id):
            return await call('find_placements', expected_revision=revision, part_id=part_id,
                              anchor_id=base['instance_id'], limit=64, **ref)

        for part_id, lower, upper in (('4085c', 8, 20), ('61252', 29, 37), ('15712', 60, 75)):
            result = await options(part_id)
            chosen = next(candidate for candidate in result['candidates']
                          if lower <= candidate['position_ldu'][1] <= upper)
            self.assertEqual(chosen['contacts'], [base['instance_id']])
            self.assertEqual(chosen['checks']['clip_contact'], 'verified')
            self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
            applied = await call('add_part', expected_revision=revision, placement_id=chosen['placement_id'], **ref)
            revision = applied['revision']

            later = await options(part_id)
            self.assertGreater(later['rejected'].get('collision', 0), 0)
            self.assertFalse(any(c['position_ldu'] == chosen['position_ldu'] and
                                 c['rotation_ldraw'] == chosen['rotation_ldraw'] for c in later['candidates']))

        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id']: row['quantity'] for row in export['bom']}, dict.fromkeys(parts, 1))
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 3)
        if out := os.environ.get('CLIPS_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        # Reverse direction, with another clip and another bar from the catalog.
        reverse = {'model_id': (await call('create_model', allowed_parts=['11090', '87994']))['model_id']}
        clip = await call('seed_part', expected_revision=0, part_id='11090', **reverse)
        result = await call('find_placements', expected_revision=1, part_id='87994',
                            anchor_id=clip['instance_id'], **reverse)
        selected = next(c for c in result['candidates'] if c['checks']['clip_contact'] == 'verified')
        mounted = await call('add_part', expected_revision=1, placement_id=selected['placement_id'], **reverse)
        self.assertEqual(mounted['revision'], 2)

    async def exercise_hinges(self, call):
        parts = ['3035', '3710', '3004', '44301a', '44302a', '53923']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        self.assertIn('hinge_click_2',
                      (await call('list_parts', query='44302a', category='Hinge', **ref))['result'][0]['connections'])
        base = await call('seed_part', expected_revision=0, part_id=parts[0], color=7, **ref)
        revision = base['revision']

        async def options(part_id, anchor_id):
            return await call('find_placements', expected_revision=revision, part_id=part_id,
                              anchor_id=anchor_id, limit=64, **ref)

        async def place(result, choose, color):
            nonlocal revision
            candidate = next(c for c in result['candidates'] if choose(c))
            step = await call('add_part', expected_revision=revision, placement_id=candidate['placement_id'], **ref)
            revision = step['revision']
            return step['instance_id'], candidate

        for side in (-30, 30):
            await place(await options('3710', base['instance_id']),
                        lambda c: c['position_ldu'] == [0, -8, side] and c['quarter_turns'] == 0, 7)
        support, _ = await place(await options('3004', base['instance_id']),
                                 lambda c: c['position_ldu'] == [-60, -24, -10] and c['quarter_turns'] == 0, 7)
        fixed, _ = await place(await options('44301a', support),
                               lambda c: c['position_ldu'] == [-60, -32, -10] and c['quarter_turns'] == 0, 7)

        incompatible = await options('53923', fixed)
        self.assertEqual(incompatible['candidates'], [])
        choices = await options('44302a', fixed)
        latch = [p for p in choices['candidates'] if p['checks']['hinge_click_contact'] == 'verified']
        self.assertTrue({90.0, 135.0, 180.0} <= {angle for p in latch for angle in p['hinge_angles_deg']})
        self.assertGreater(choices['rejected'].get('collision', 0), 0)
        lid, chosen = await place(choices, lambda c: c['hinge_angles_deg'] == [135.0]
                                  and c['position_ldu'][1] < -32, 4)
        after = await options('44302a', fixed)
        self.assertFalse(any(c['hinge_angles_deg'] for c in after['candidates']))
        model = await call('inspect_model', **ref)
        self.assertEqual(next(p for p in model['pieces'] if p['instance_id'] == lid)['hinge_angles_deg'], [135.0])
        self.assertIsNone(chosen['quarter_turns'])

        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id']: row['quantity'] for row in export['bom']}, {
            '3035': 1, '3710': 2, '3004': 1, '44301a': 1, '44302a': 1,
        })
        if out := os.environ.get('HATCH_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        # Another double half derives its angles from a different tooth primitive.
        other = {'model_id': (await call('create_model', allowed_parts=['44301b', '39893']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='44301b', **other)
        second = await call('find_placements', expected_revision=1, part_id='39893',
                            anchor_id=seed['instance_id'], limit=64, **other)
        angle_set = {angle for p in second['candidates'] for angle in p['hinge_angles_deg']}
        self.assertTrue({90.0, 135.0, 180.0} <= angle_set)
        self.assertNotIn(157.5, angle_set)

    async def exercise_targeted_60312(self, call, session):
        # 60312, steps 2 and 4–8. The middle of 65202 is the origin.
        parts = ['65202', '3710', '3020', '3004', '3002', '22889',
                 '30413', '3010pb332', '3666', '72454']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='65202', **ref)
        chassis, revision = seed['instance_id'], seed['revision']

        async def search(part, anchor, **filters):
            return await call('find_placements', expected_revision=revision, part_id=part,
                              anchor_id=anchor, limit=1, **filters, **ref)

        async def mount(part, anchor, xyz, turn, color, **filters):
            nonlocal revision
            result = await search(part, anchor, position_ldu=xyz, quarter_turns=[turn],
                                  color=color, **filters)
            self.assertTrue(result['complete'], result)
            self.assertEqual(len(result['candidates']), 1, (part, xyz, result))
            candidate = result['candidates'][0]
            self.assertEqual(candidate['position_ldu'], xyz)
            self.assertEqual(candidate['quarter_turns'], turn)
            self.assertIn(anchor, candidate['contacts'])
            self.assertEqual(candidate['checks']['stud_contact'], 'verified')
            self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
            added = await call('add_part', expected_revision=revision,
                               placement_id=candidate['placement_id'], **ref)
            revision = added['revision']
            return added['instance_id']

        rows = {x: await mount('3710', chassis, [x, 8, 0], 1, 14 if abs(x) == 50 else 71)
                for x in (-50, -30, 30, 50)}
        rear = await mount('3020', chassis, [0, 8, 80], 1, 25)
        front = await mount('3020', chassis, [0, 8, -80], 1, 2)
        identity = [1, 0, 0, 0, 1, 0, 0, 0, 1]
        bounds = [[-1, -17, 49], [1, -15, 51]]
        result = await search('3004', rear, bounds_ldu=bounds, rotation_ldraw=identity)
        self.assertTrue(result['complete'])
        self.assertGreater(result['filtered_out'], 0)
        self.assertEqual([x['position_ldu'] for x in result['candidates']], [[0, -16, 50]])
        # Compare DEV-028's absolute position with the same intent expressed
        # on the rotated orange plate. No world coordinates in the new request.
        baseline = await call('find_placements', expected_revision=revision, part_id='3004',
                              anchor_id=rear, limit=64, **ref)
        inspected = await call('inspect_model', include_geometry=True, **ref)
        plate = next(piece for piece in inspected['pieces'] if piece['instance_id'] == rear)
        self.assertEqual(len(plate['geometry']['top_studs_local_ldu']), 8)
        self.assertTrue(plate['geometry']['anchor_top_regions_available'])
        relative = await search('3004', rear, anchor_top_region='max_x',
                                anchor_quarter_turns=[3], color=28)
        self.assertTrue(relative['complete'])
        self.assertEqual(relative['revision'], revision)
        self.assertGreater(len(baseline['candidates']), len(relative['candidates']))
        self.assertEqual(len(relative['candidates']), 1)
        choice = relative['candidates'][0]
        self.assertEqual(choice['position_ldu'], result['candidates'][0]['position_ldu'])
        self.assertEqual(choice['rotation_ldraw'], result['candidates'][0]['rotation_ldraw'])
        self.assertEqual(choice['anchor_alignment']['quarter_turns_anchor'], 3)
        self.assertEqual(choice['checks']['stud_contact'], 'verified')
        self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
        added = await call('add_part', expected_revision=revision, placement_id=choice['placement_id'], **ref)
        revision = added['revision']
        blocked_edge = await search('3004', rear, anchor_top_region='max_x', anchor_quarter_turns=[3])
        self.assertFalse(blocked_edge['candidates'])
        self.assertGreater(blocked_edge['rejected'].get('collision', 0), 0)
        await mount('3002', front, [0, -16, -70], 1, 4)

        sides = []
        for sign in (-1, 1):
            anchor = rows[sign * 50]
            sides.append(await mount('22889', anchor, [sign * 40, -16, 0], 0, 1))
        # Two independent panel anchors; both panels are mirrored about the
        # model's centre, not the local origin of either side module.
        frame = await call('set_model_frame', expected_revision=revision, forward='-z', up='-y', right='+x', **ref)
        revision = frame['revision']
        panels = await call('find_placements', expected_revision=revision, part_id='30413',
                            color=15, anchor_id=sides[0], position_ldu=[-30,-24,0],
                            quarter_turns=[1,3], limit=4, **ref)
        self.assertEqual({p['quarter_turns'] for p in panels['candidates']}, {1,3})
        ids = [p['placement_id'] for p in panels['candidates']]
        comparison = await session.call_tool('preview_placements', {**ref,
            'expected_revision':revision, 'placement_ids':ids, 'views':['isometric','top']})
        self.assertFalse(comparison.isError, comparison.content)
        info = json.loads(comparison.content[0].text)
        self.assertEqual([x['placement_id'] for x in info['candidates']], ids)
        pixels = read_png(b64decode(comparison.content[1].data))
        self.assertFalse(np.array_equal(pixels[24:, :480], pixels[24:, 480:]))
        pair_args = {**ref, 'expected_revision':revision, 'part_id':'30413',
                     'anchor_id':sides[0], 'positive_anchor_id':sides[1],
                     'mirror_plane_frame':'right', 'negative_quarter_turns':[1], 'color':15, 'limit':64}
        before = await call('inspect_model', **ref)
        pairs = await call('find_symmetric_placements', **pair_args)
        self.assertTrue(pairs['complete'], pairs)
        self.assertTrue(pairs['candidates'], pairs)
        # Multiple mechanically valid symmetric placements exist. Specify the
        # intended inset from the left anchor using the DEV-044 relations.
        pair_args['negative_constraints'] = {'relations':[
            {'reference_id':sides[0], 'axis':'right', 'offset_ldu':10},
            {'reference_id':sides[0], 'axis':'forward', 'offset_ldu':0}]}
        pairs = await call('find_symmetric_placements', **pair_args)
        self.assertTrue(pairs['complete'], pairs)
        self.assertEqual(len(pairs['candidates']),1, pairs)
        pair = pairs['candidates'][0]
        self.assertEqual(pair['negative_constraints']['relations'][0]['actual_offset_ldu'],10)
        self.assertEqual([(p['position_ldu'], p['quarter_turns']) for p in pair['placements']],
                         [([-30,-24,0],1), ([30,-24,0],3)])
        for anchor, placed in zip(sides, pair['placements']):
            self.assertEqual(placed['anchor_id'], anchor)
            self.assertIn(anchor, placed['contacts'])
            self.assertEqual(placed['checks']['stud_contact'], 'verified')
            self.assertEqual(placed['checks']['formblocks_overlap'], 'verified')
        wrong = await call('find_symmetric_placements', **{**pair_args, 'positive_anchor_id':front})
        self.assertFalse(wrong['candidates'])
        self.assertGreater(wrong['rejected'].get('no_free_anchor_contact', 0), 0)
        preview = await session.call_tool('preview_placements', {**ref, 'expected_revision':revision,
                                                                'placement_ids':[pair['pair_id']], 'views':['top']})
        self.assertFalse(preview.isError, preview.content)
        self.assertEqual(json.loads(preview.content[0].text)['candidates'][0]['kind'], 'pair')
        self.assertEqual(await call('inspect_model', **ref), before)
        added = await call('add_placement_pair', expected_revision=revision, pair_id=pair['pair_id'], **ref)
        self.assertEqual(added['revision'], revision+1)
        self.assertEqual(len(added['instance_ids']), 2)
        revision = added['revision']
        await call('add_placement_pair', expected_revision=revision, pair_id=pair['pair_id'], expect_error='Unknown placement pair', **ref)
        for sign, side, turn in ((-1, sides[0],1), (1,sides[1],3)):
            await mount('3010pb332', side, [sign * 50, -24, 0], turn, 1)
        first_plate = await mount('3666', sides[0], [0, -24, -50], 0, 1)
        # Four clear studs between body edges, a shared lateral centre and a
        # transverse long axis. Reference and contact anchor are different.
        constraints = {'orientation':'transverse', 'relations':[
            {'reference_id':first_plate, 'axis':'forward', 'moving_feature':'max',
             'reference_feature':'min', 'offset_ldu':-80, 'tolerance_ldu':0.1},
            {'reference_id':first_plate, 'axis':'right', 'moving_feature':'center',
             'reference_feature':'center'},
        ]}
        before = await call('inspect_model', **ref)
        options = await search('3666', sides[0], constraints=constraints, quarter_turns_frame=[0], color=1)
        self.assertTrue(options['complete'], options)
        self.assertGreater(options['filtered_out'], 0)
        self.assertEqual(len(options['candidates']), 1, options)
        candidate = options['candidates'][0]
        self.assertEqual(candidate['position_ldu'], [0,-24,50])
        self.assertEqual(candidate['constraints']['orientation'], 'transverse')
        self.assertAlmostEqual(candidate['constraints']['relations'][0]['actual_offset_ldu'], -80, delta=0.1)
        self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
        self.assertIn(sides[0], candidate['contacts'])
        self.assertEqual(await call('inspect_model', **ref), before)
        added = await call('add_part', expected_revision=revision, placement_id=candidate['placement_id'], **ref)
        revision = added['revision']

        blocked = await search('22889', rows[-50], position_ldu=[-40, -16, 0], quarter_turns=[0])
        self.assertEqual(blocked['candidates'], [])
        self.assertGreater(blocked['rejected'].get('collision', 0), 0)
        absent = await search('22889', rows[-50], position_ldu=[500, 500, 500])
        self.assertTrue(absent['complete'])
        self.assertEqual(absent['candidates'], [])
        self.assertEqual(absent['rejected'], {})
        self.assertGreater(absent['filtered_out'], 0)
        await call('find_placements', expected_revision=revision, part_id='22889',
                   bounds_ldu=[[1, 0, 0], [0, 0, 0]], expect_error='Bounds must be', **ref)

        # A second open-centre slope has the same tube-only metadata gap.
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
        revision = seed['revision']
        await mount('72454', seed['instance_id'], [0, -24, 0], 0, 1)

    async def exercise_relative_regions(self, call):
        ref = {'model_id': (await call('create_model', allowed_parts=['3021', '3024']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='3021', **ref)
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
        tile = await call('seed_part', expected_revision=0, part_id='3070b', **no_studs)
        await call('find_placements', expected_revision=1, part_id='3024', anchor_id=tile['instance_id'],
                   anchor_top_region='center', expect_error='no known top studs', **no_studs)

    async def exercise_bodywork(self, call):
        parts = ['65202', '57783', '15207', '45677', '50745']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        for category, number in (('Car', '65202'), ('Windscreen', '57783'), ('Panel', '15207'), ('Wedge', '45677')):
            rows = (await call('list_parts', category=category, query=number, **ref))['result']
            self.assertEqual([(row['part_id'], row['category']) for row in rows], [(number, category)])

        mudguard = (await call('list_parts', category='Car', query='50745', **ref))['result']
        self.assertIn('underside_stud_socket', mudguard[0]['connections'])
        base = await call('seed_part', expected_revision=0, part_id='65202', color=0, **ref)
        revision = base['revision']
        for part_id, color, choose in (
            ('57783', 47, lambda c: c['position_ldu'][0] == 0 and c['position_ldu'][2] == -50
             and c['quarter_turns'] == 0),
            ('15207', 15, lambda c: c['position_ldu'][0] == 30 and c['position_ldu'][2] == 0
             and c['quarter_turns'] == 3),
            ('45677', 1, lambda c: c['position_ldu'][0] == 0 and c['position_ldu'][2] == 50
             and c['quarter_turns'] == 2),
        ):
            options = await call('find_placements', expected_revision=revision, part_id=part_id, color=color,
                                 anchor_id=base['instance_id'], limit=64, **ref)
            selected = next(c for c in options['candidates'] if choose(c))
            self.assertIn(base['instance_id'], selected['contacts'])
            self.assertEqual(selected['checks']['stud_contact'], 'verified')
            self.assertEqual(selected['checks']['formblocks_overlap'], 'verified')
            applied = await call('add_part', expected_revision=revision, placement_id=selected['placement_id'], **ref)
            revision = applied['revision']

        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual([row['part_id'] for row in export['bom']], sorted(parts[:-1]))
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 3)
        if out := os.environ.get('BODYWORK_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

    async def exercise_roof_bridge(self, call):
        ref = {'model_id':(await call('create_model',inventory={'3035':1,'57783':2,'45677':1,'2431':1}))['model_id']}
        await call('seed_part',expected_revision=0,part_id='3035',**ref)
        windows = []
        for revision,x,turn in ((1,-50,1),(2,50,3)):
            choices = await call('find_placements',expected_revision=revision,part_id='57783',
                                 position_ldu=[x,-32,0],quarter_turns=[turn],**ref)
            windows.append((await call('add_part',expected_revision=revision,
                           placement_id=choices['candidates'][0]['placement_id'],**ref))['instance_id'])
        result = await call('find_placements',expected_revision=3,part_id='45677',
                            position_ldu=[30,-48,0],quarter_turns=[1],**ref)
        self.assertEqual(len(result['candidates']),1,result)
        roof = result['candidates'][0]
        self.assertEqual(set(roof['contacts']),set(windows))
        self.assertEqual(roof['checks']['formblocks_overlap'],'verified')
        roof_id = (await call('add_part',expected_revision=3,placement_id=roof['placement_id'],**ref))['instance_id']
        tile = await call('find_placements',expected_revision=4,part_id='2431',
                          position_ldu=[30,-56,0],quarter_turns=[1],**ref)
        self.assertEqual(tile['candidates'][0]['contacts'],[roof_id])
        await call('add_part',expected_revision=4,placement_id=tile['candidates'][0]['placement_id'],**ref)

    async def exercise_engine_scoop(self, call):
        ref = {'model_id':(await call('create_model',inventory={'3002':1,'50943':1}))['model_id']}
        anchor = (await call('seed_part',expected_revision=0,part_id='3002',**ref))['instance_id']
        result = await call('find_placements',expected_revision=1,part_id='50943',color=72,
                            anchor_id=anchor,position_ldu=[-10,-32,0],quarter_turns=[0],**ref)
        self.assertEqual(len(result['candidates']),1,result)
        item = result['candidates'][0]
        self.assertEqual(item['contacts'],[anchor])
        self.assertEqual(item['checks']['formblocks_overlap'],'verified')
        await call('add_part',expected_revision=1,placement_id=item['placement_id'],**ref)
        self.assertEqual((await call('inspect_model',**ref))['pieces'][-1]['part_id'],'50943')

    async def exercise_city_wheels(self, call):
        parts = ['65202', '4600', '11208', '11209', '50745', '28326', '3020', '98835']
        inventory = {part: 1 for part in parts}
        inventory.update({'11208': 4, '11209': 4, '50745': 4})
        ref = {'model_id': (await call('create_model', allowed_parts=parts, inventory=inventory))['model_id']}
        for number, category, connection in (
            ('65202', 'Car', 'wheel_pin'),
            ('4600', 'Plate', 'wheel_pin'),
            ('11208', 'Wheel', 'wheel_pin_bore'),
            ('11209', 'Tyre', 'tyre_bore'),
        ):
            rows = (await call('list_parts', category=category, query=number, **ref))['result']
            self.assertEqual(len(rows), 1)
            self.assertIn(connection, rows[0]['connections'])

        base = await call('seed_part', expected_revision=0, part_id='65202', color=0, **ref)
        revision = base['revision']

        async def options(part, anchor, color):
            return (await call('find_placements', expected_revision=revision, part_id=part,
                               color=color, anchor_id=anchor, limit=64, **ref))['candidates']

        async def attach(candidates, check):
            nonlocal revision
            self.assertTrue(candidates)
            chosen = candidates[0]
            self.assertEqual(chosen['checks'][check], 'verified')
            self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
            placed = await call('add_part', expected_revision=revision,
                                placement_id=chosen['placement_id'], **ref)
            revision = placed['revision']
            return placed['instance_id'], chosen['position_ldu']

        chassis = base['instance_id']
        self.assertFalse(await options('11209', chassis, 0))
        arches_before_wheels = await options('50745', chassis, 1)
        shifted = ([40, -24, 60], 3)
        self.assertIn(shifted, [(c['position_ldu'], c['quarter_turns']) for c in arches_before_wheels])
        # A front mudguard is initially allowed at this mounting position,
        # but the same rigid geometry must not intersect an installed tyre.
        front_before = await options('98835', chassis, 1)
        front_shifted = next(c for c in front_before if c['quarter_turns'] == 0
                             and c['position_ldu'][:2] == [-20, -32]
                             and abs(c['position_ldu'][2] + 29.975) < 0.001)
        remaining = {(x, 5, z) for x in (-54.5, 54.5) for z in (-80, 80)}
        for _ in range(4):
            rims = await options('11208', chassis, 80)
            self.assertEqual({tuple(c['position_ldu']) for c in rims}, remaining)
            # The decorated face is on local -Z. Face it out on both sides.
            outward = [c for c in rims if c['rotation_ldraw'][2] * c['position_ldu'][0] < 0]
            wheel, position = await attach(outward, 'wheel_pin_contact')
            remaining.remove(tuple(position))
            tyres = await options('11209', wheel, 0)
            self.assertTrue(all(c['position_ldu'] == position for c in tyres))
            await attach(tyres, 'tyre_seat_contact')
            self.assertFalse(await options('11209', wheel, 0))
        self.assertFalse(await options('11208', chassis, 80))

        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']},
                         {'11208': 4, '11209': 4, '65202': 1})
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 8)
        if out := os.environ.get('CITY_WHEELS_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        front_after = await call('find_placements', expected_revision=revision, part_id='98835',
                                 anchor_id=chassis, color=1, limit=64, **ref)
        self.assertTrue(front_after['candidates'])
        self.assertGreater(front_after['rejected']['collision'], 0)
        self.assertFalse(any(c['position_ldu'] == front_shifted['position_ldu']
                             and c['rotation_ldraw'] == front_shifted['rotation_ldraw']
                             for c in front_after['candidates']))

        # Moving the wheel arch toward the centre of the car fouls the tyre.
        wheel_arches = await options('50745', chassis, 1)
        self.assertNotIn(shifted, [(c['position_ldu'], c['quarter_turns']) for c in wheel_arches])
        for end, z in (('min', -80), ('max', 80)):
            pairs = await call('find_symmetric_placements', expected_revision=revision, part_id='50745',
                               anchor_id=chassis, mirror_axis='x', anchor_end=end,
                               negative_quarter_turns=[1], color=1, limit=1, **ref)
            self.assertEqual(pairs['revision'], revision)
            self.assertGreater(pairs['rejected'].get('collision', 0), 0)
            self.assertEqual(len(pairs['candidates']), 1)
            pair = pairs['candidates'][0]
            self.assertEqual([(p['position_ldu'], p['quarter_turns']) for p in pair['placements']],
                             [([-40, -24, z], 1), ([40, -24, z], 3)])
            for piece in pair['placements']:
                self.assertEqual(piece['checks']['stud_contact'], 'verified')
                self.assertEqual(piece['checks']['formblocks_overlap'], 'verified')
            before = await call('inspect_model', **ref)
            result = await call('add_placement_pair', expected_revision=revision, pair_id=pair['pair_id'], **ref)
            self.assertEqual(result['revision'], revision + 1)
            self.assertEqual(len(set(result['instance_ids'])), 2)
            revision = result['revision']
            after = await call('inspect_model', **ref)
            self.assertEqual(len(after['pieces']), len(before['pieces']) + 2)
            await call('add_placement_pair', expected_revision=revision, pair_id=pair['pair_id'],
                       expect_error='Unknown placement pair', **ref)
        exhausted = await call('find_symmetric_placements', expected_revision=revision, part_id='50745',
                               anchor_id=chassis, **ref)
        self.assertEqual(exhausted['diagnostic'], 'insufficient_inventory')
        self.assertEqual(exhausted['inventory'], {'part_id': '50745', 'required': 2, 'remaining': 0})
        inventory_rows = (await call('inspect_model', **ref))['inventory']
        self.assertEqual(next(row for row in inventory_rows if row['part_id'] == '50745'),
                         {'part_id': '50745', 'total': 4, 'used': 4, 'remaining': 0})
        assembled = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({r['part_id']: r['quantity'] for r in assembled['bom']},
                         {'11208': 4, '11209': 4, '50745': 4, '65202': 1})
        self.assertEqual(assembled['mpd'].splitlines().count('0 STEP'), 12)
        if out := os.environ.get('WHEEL_ARCHES_MPD'):
            Path(out).write_bytes(assembled['mpd'].encode())

        # A separate wheel-holder plate uses the same primitive as the chassis.
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        mount = await call('seed_part', expected_revision=0, part_id='4600', **ref)
        revision = mount['revision']
        rims = await options('11208', mount['instance_id'], 80)
        self.assertEqual({tuple(c['position_ldu']) for c in rims}, {(-34.5, 5, 0), (34.5, 5, 0)})
        await attach(rims, 'wheel_pin_contact')

        # A lower mudguard gets its sockets from the same LDraw cavity primitive.
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        plate = await call('seed_part', expected_revision=0, part_id='3020', **ref)
        revision = plate['revision']
        low_arch = await options('28326', plate['instance_id'], 1)
        await attach([c for c in low_arch if c['position_ldu'] == [0, -8, 0]], 'stud_contact')

    async def exercise_inventory_counts(self, call):
        for invalid in (-1, 1.5, True, '2'):
            await call('create_model', inventory={'3004': invalid}, expect_error='inventory')
        await call('create_model', inventory={'nonexistent': 1}, expect_error='Unsupported parts')
        empty = {'model_id': (await call('create_model', inventory={}))['model_id']}
        self.assertEqual((await call('list_parts', **empty))['result'], [])
        await call('seed_part', expected_revision=0, part_id='3020',
                   expect_error='Insufficient inventory', **empty)

        ref = {'model_id': (await call('create_model', allowed_parts=['3020', '3004'],
                                       inventory={'3020': 1, '3004': 1, '3024': 2}))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
        anchor = seed['instance_id']
        listed = (await call('list_parts', **ref))['result']
        self.assertEqual({row['part_id']: row['quantity_remaining'] for row in listed}, {'3004': 1, '3020': 0})
        before = await call('inspect_model', **ref)
        pair = await call('find_symmetric_placements', expected_revision=1, part_id='3004',
                          anchor_id=anchor, **ref)
        self.assertEqual(pair['candidates'], [])
        self.assertTrue(pair['complete'])
        self.assertEqual(pair['diagnostic'], 'insufficient_inventory')
        self.assertEqual(pair['inventory'], {'part_id': '3004', 'required': 2, 'remaining': 1})
        await call('find_placements', expected_revision=1, part_id='3024', anchor_id=anchor,
                   expect_error='not allowed', **ref)

        args = {'part_id': '3004', 'anchor_id': anchor, **ref}
        single = await call('find_placements', expected_revision=1, color=4, **args)
        self.assertTrue(single['candidates'])
        self.assertEqual(await call('inspect_model', **ref), before)
        placed = await call('add_part', expected_revision=1,
                            placement_id=single['candidates'][0]['placement_id'], **ref)
        sold_out = await call('find_placements', expected_revision=placed['revision'], color=1, **args)
        self.assertEqual(sold_out['diagnostic'], 'insufficient_inventory')
        self.assertEqual(sold_out['inventory']['remaining'], 0)
        undo = await call('undo', expected_revision=placed['revision'], **ref)
        self.assertTrue((await call('find_placements', expected_revision=undo['revision'],
                                    color=1, **args))['candidates'])
        row = next(row for row in (await call('inspect_model', **ref))['inventory'] if row['part_id'] == '3004')
        self.assertEqual(row, {'part_id': '3004', 'total': 1, 'used': 0, 'remaining': 1})

        alias = {'model_id': (await call('create_model', inventory={'3023': 1, '3024': 0}))['model_id']}
        await call('seed_part', expected_revision=0, part_id='3023b',
                   expect_error='Insufficient inventory', **alias)
        await call('seed_part', expected_revision=0, part_id='3024',
                   expect_error='Insufficient inventory', **alias)
        await call('seed_part', expected_revision=0, part_id='3023', **alias)

    async def exercise_color_inventory(self, call):
        stock = [{'part_id':'3020','color':7,'quantity':1},
                 {'part_id':'3023','color':4,'quantity':1},
                 {'part_id':'3023b','color':1,'quantity':1}]
        await call('create_model', color_inventory=stock+[{'part_id':'3023b','color':4,'quantity':1}],
                   expect_error='Duplicate canonical')
        await call('create_model', color_inventory=stock, inventory={}, expect_error='Choose inventory')
        await call('create_model', color_inventory=[{'part_id':'3020','color':4,'quantity':True}],
                   expect_error='validation error')
        ref = {'model_id':(await call('create_model', color_inventory=stock))['model_id']}
        await call('seed_part', **ref, expected_revision=0, part_id='3020', color=4,
                   expect_error='Insufficient inventory')
        seed = await call('seed_part', **ref, expected_revision=0, part_id='3020', color=7)
        rows = (await call('list_parts', **ref, query='3023', color=4, minimum_quantity=1))['result']
        self.assertEqual([(r['canonical_part_id'],r['color'],r['quantity_remaining']) for r in rows],
                         [('3023b',4,1)])
        opts = await call('find_placements', **ref, expected_revision=1, part_id='3023b', color=4,
                          anchor_id=seed['instance_id'])
        added = await call('add_part', **ref, expected_revision=1, placement_id=opts['candidates'][0]['placement_id'])
        exhausted = await call('find_placements', **ref, expected_revision=2,part_id='3023', color=4,
                               anchor_id=seed['instance_id'])
        self.assertEqual(exhausted['inventory'],{'part_id':'3023b','color':4,'required':1,'remaining':0})
        change = [{'instance_id':added['instance_id'],'color':1}]
        self.assertTrue((await call('replace_parts', **ref, expected_revision=2,changes=change))['applied'])
        state = await call('inspect_model', **ref)
        self.assertEqual(state['inventory_mode'],'color')
        self.assertEqual((await call('export_model', **ref, expected_revision=3))['inventory'],state['inventory'])
        self.assertEqual((await call('undo', **ref, expected_revision=3))['undone'],'replacement')

    async def exercise_symmetric_clearance(self, call, session):
        # Two individually valid 2x3 bricks can intersect across the mirror
        # plane. The result must exclude this pair without changing the model.
        ref = {'model_id': (await call('create_model', allowed_parts=['3020', '3002']))['model_id']}
        plate = await call('seed_part', expected_revision=0, part_id='3020', **ref)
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
        result = await session.call_tool('preview_placements', {**ref, 'expected_revision':1, 'placement_ids':[pair_id]})
        self.assertFalse(result.isError, result.content)
        data = json.loads(result.content[0].text)['candidates'][0]
        self.assertEqual(data['kind'], 'pair')
        self.assertEqual(len(data['pieces']), 2)
        self.assertEqual(result.content[1].type, 'image')

        self.assertEqual(await call('inspect_model', **ref), before)

    async def exercise_frame_mirror(self, call):
        ref = {'model_id':(await call('create_model', inventory={'3020':1,'3024':4}))['model_id']}
        base = await call('seed_part', expected_revision=0, part_id='3020', **ref)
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
        added = await call('add_placement_pair', expected_revision=revision,
                           pair_id=pairs['candidates'][0]['pair_id'], **ref)
        self.assertEqual(added['revision'], revision+1)
        after = await call('inspect_model', **ref)
        self.assertEqual(next(row['remaining'] for row in after['inventory'] if row['part_id']=='3024'),0)
        shortage = await call('find_symmetric_placements', **{**args,'expected_revision':added['revision']})
        self.assertEqual(shortage['diagnostic'], 'insufficient_inventory')

    async def exercise_rim_hubs(self, call):
        rims = {'4624': 30, '30027b': 32, '30027c': 32, '30027d': 32, '6014b': 30}
        parts = ['4600', '4489b', *rims]
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        mount = await call('seed_part', expected_revision=0, part_id='4600', **ref)
        revision = mount['revision']

        async def options(part):
            return await call('find_placements', expected_revision=revision, part_id=part,
                              anchor_id=mount['instance_id'], **ref)

        for part, x in rims.items():
            rows = (await call('list_parts', category='Wheel', query=part, **ref))['result']
            self.assertIn('wheel_pin_bore', rows[0]['connections'])
            results = await options(part)
            self.assertEqual({tuple(c['position_ldu']) for c in results['candidates']}, {(-x, 5, 0), (x, 5, 0)})

        # A known bore is useful only when the rest of the wheel clears the holder.
        large_wheel = await options('4489b')
        self.assertFalse(large_wheel['candidates'])
        self.assertGreater(large_wheel['rejected']['collision'], 0)

        for part, x in (('4624', -30), ('30027b', 32)):
            results = await options(part)
            choice = next(c for c in results['candidates'] if c['position_ldu'] == [x, 5, 0])
            self.assertEqual(choice['checks']['wheel_pin_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            placed = await call('add_part', expected_revision=revision, placement_id=choice['placement_id'], **ref)
            revision = placed['revision']

        self.assertFalse((await options('6014b'))['candidates'])
        model = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({r['part_id'] for r in model['bom']}, {'4600', '4624', '30027b'})

    async def exercise_tyre_profiles(self, call):
        parts = ['4600', '4624', '3641', '4084', '30027b', '30028b', '11209']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        mount = await call('seed_part', expected_revision=0, part_id='4600', **ref)
        revision = mount['revision']

        async def options(part, anchor, color):
            return (await call('find_placements', expected_revision=revision, part_id=part,
                               anchor_id=anchor, color=color, **ref))['candidates']

        async def attach(candidates, x, check):
            nonlocal revision
            pose = next(c for c in candidates if c['position_ldu'] == [x, 5, 0])
            self.assertEqual(pose['checks'][check], 'verified')
            self.assertEqual(pose['checks']['formblocks_overlap'], 'verified')
            result = await call('add_part', expected_revision=revision, placement_id=pose['placement_id'], **ref)
            revision = result['revision']
            return result['instance_id']

        for part in ('3641', '4084', '30028b'):
            rows = (await call('list_parts', category='Tyre', query=part, **ref))['result']
            self.assertIn('tyre_bore', rows[0]['connections'])
        self.assertFalse(await options('3641', mount['instance_id'], 0))
        compact = await attach(await options('4624', mount['instance_id'], 7), -30, 'wheel_pin_contact')
        self.assertFalse(await options('11209', compact, 0))  # Different diameter.
        self.assertFalse(await options('30028b', compact, 0))  # Same diameter, different width.
        self.assertTrue(await options('4084', compact, 0))
        await attach(await options('3641', compact, 0), -30, 'tyre_seat_contact')
        self.assertFalse(await options('3641', compact, 0))

        wider = await attach(await options('30027b', mount['instance_id'], 7), 32, 'wheel_pin_contact')
        await attach(await options('30028b', wider, 0), 32, 'tyre_seat_contact')
        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id'] for row in export['bom']}, {'4600', '4624', '3641', '30027b', '30028b'})
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 4)
        if out := os.environ.get('TYRE_PROFILES_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

    async def exercise_heavy_wheels(self, call):
        parts = ['32073', '56904', '56898', '56145', '54087', '70695', '11209']
        for rim, tyre, wrong in [('56904', '56898', '70695'), ('56145', '70695', '56898'),
                                 ('54087', '70695', '56898')]:
            ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
            shaft = await call('seed_part', expected_revision=0, part_id='32073', **ref)
            options = (await call('find_placements', expected_revision=1, part_id=rim,
                                  anchor_id=shaft['instance_id'], **ref))['candidates']
            self.assertTrue(options, rim)
            mounted = await call('add_part', expected_revision=1,
                                 placement_id=options[0]['placement_id'], **ref)
            for part in (wrong, '11209', tyre):
                rows = (await call('find_placements', expected_revision=2, part_id=part,
                                   anchor_id=mounted['instance_id'], **ref))['candidates']
                if part != tyre:
                    self.assertFalse(rows, (rim, part))
            self.assertTrue(rows, (rim, tyre))
            self.assertEqual(rows[0]['checks']['tyre_seat_contact'], 'verified')
            self.assertEqual(rows[0]['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=rows[0]['placement_id'], **ref)
            self.assertFalse((await call('find_placements', expected_revision=3, part_id=tyre,
                                         anchor_id=mounted['instance_id'], **ref))['candidates'])
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual({row['part_id'] for row in export['bom']}, {'32073', rim, tyre})
            if rim == '56145' and (out := os.environ.get('HEAVY_WHEELS_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

    async def exercise_hollow_wheel_pins(self, call):
        parts = ['39767', '7222', '4624', '30027b', '11208', '3641']
        for holder, category, y, zs, rim_x in (
            ('39767', 'Plate', 5, (0,), (41.3, 43.3, 45.8)),
            ('7222', 'Technic', 21.25, (-20, 20), (11.8, 13.8, 16.3)),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
            rows = (await call('list_parts', category=category, query=holder, **ref))['result']
            self.assertIn('wheel_pin', rows[0]['connections'])
            seed = await call('seed_part', expected_revision=0, part_id=holder, **ref)
            revision = seed['revision']

            async def options(part, anchor, color):
                return (await call('find_placements', expected_revision=revision, part_id=part,
                                   anchor_id=anchor, color=color, limit=64, **ref))['candidates']

            async def attach(candidates, check):
                nonlocal revision
                chosen = candidates[0]
                self.assertEqual(chosen['checks'][check], 'verified')
                self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
                placed = await call('add_part', expected_revision=revision,
                                    placement_id=chosen['placement_id'], **ref)
                revision = placed['revision']
                return placed['instance_id'], tuple(chosen['position_ldu'])

            mount = seed['instance_id']
            for rim, x in zip(('4624', '30027b', '11208'), rim_x):
                rims = await options(rim, mount, 7)
                self.assertEqual({tuple(c['position_ldu']) for c in rims},
                                 {(side * x, y, z) for side in (-1, 1) for z in zs})

            wheel_count = 2 * len(zs)
            for _ in range(wheel_count):
                wheel, position = await attach(await options('4624', mount, 7), 'wheel_pin_contact')
                tyres = await options('3641', wheel, 0)
                self.assertTrue(all(tuple(c['position_ldu']) == position for c in tyres))
                await attach(tyres, 'tyre_seat_contact')
            self.assertFalse(await options('4624', mount, 7))
            export = await call('export_model', expected_revision=revision, **ref)
            self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']},
                             {holder: 1, '4624': wheel_count, '3641': wheel_count})
            if holder == '7222' and (out := os.environ.get('HOLLOW_PINS_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

    async def exercise_vehicle_base(self, call):
        all_parts = (await call('create_model'))['model_id']
        for part, expected in (('24055', ['24055']), ('510', ['510']), ('10715', [])):
            rows = (await call('list_parts', model_id=all_parts, category='Vehicle', query=part))['result']
            self.assertEqual([row['part_id'] for row in rows], expected)
        await call('create_model', expect_error='Unsupported parts', allowed_parts=['10715'])
        parts = ['24055', '4624', '3641']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        base = await call('seed_part', expected_revision=0, part_id='24055', **ref)
        revision = base['revision']

        async def attach(part, anchor, check, x):
            nonlocal revision
            options = await call('find_placements', expected_revision=revision, part_id=part,
                                 anchor_id=anchor, **ref)
            choice = next(c for c in options['candidates'] if c['position_ldu'] == [x, 5, -20])
            self.assertEqual(choice['checks'][check], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            applied = await call('add_part', expected_revision=revision, placement_id=choice['placement_id'], **ref)
            revision = applied['revision']
            return applied['instance_id']

        for x in (-50, 50):
            rim = await attach('4624', base['instance_id'], 'wheel_pin_contact', x)
            await attach('3641', rim, 'tyre_seat_contact', x)
        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']}, {'24055': 1, '4624': 2, '3641': 2})

    async def exercise_vehicle_body(self, call):
        # Front mudguards with different curvature/headlights and another
        # body style are admitted by the same general category rule.
        for part in ('98835', '93587', '93597', '80567', '93591'):
            ref = {'model_id': (await call('create_model', allowed_parts=[
                '3020', part, '3024']))['model_id']}
            rows = (await call('list_parts', category='Vehicle', query=part, **ref))['result']
            self.assertEqual(len(rows), 1)
            self.assertTrue({'top_stud', 'underside_stud_socket'} <= set(rows[0]['connections']))
            self.assertNotIn('wheel_pin', rows[0]['connections'])
            seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=seed['instance_id'], limit=64, **ref)
            choice = options['candidates'][0]
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            mounted = await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            caps = await call('find_placements', expected_revision=2, part_id='3024',
                              anchor_id=mounted['instance_id'], limit=64, **ref)
            cap = next(c for c in caps['candidates'] if c['checks']['stud_contact'] == 'verified')
            self.assertEqual(cap['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=cap['placement_id'], **ref)
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual({r['part_id'] for r in export['bom']}, {'3020', part, '3024'})
            if part == '98835' and (out := os.environ.get('VEHICLE_BODY_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        # A stud-only trailer base can be an anchor even without wheel pins.
        ref = {'model_id': (await call('create_model', allowed_parts=['510', '3024']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='510', **ref)
        rows = (await call('list_parts', category='Vehicle', query='510', **ref))['result']
        self.assertEqual(rows[0]['connections'], ['top_stud'])
        choices = await call('find_placements', expected_revision=1, part_id='3024',
                             anchor_id=seed['instance_id'], limit=64, **ref)
        choice = choices['candidates'][0]
        self.assertEqual(choice['checks']['stud_contact'], 'verified')
        self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
        await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)

    async def exercise_wide_wheels(self, call):
        tyres = ['58090', '30391', '30648', '35578', '56891', '89201', '92402']
        parts = ['40687', '55981', '4600', '4624', '11208', '3641', '11209', *tyres]
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        for part, category, connection in (
            ('40687', 'Plate', 'wheel_pin'), ('55981', 'Wheel', 'wheel_pin_bore'),
            *((tyre, 'Tyre', 'tyre_bore') for tyre in tyres),
        ):
            rows = (await call('list_parts', category=category, query=part, **ref))['result']
            self.assertIn(connection, rows[0]['connections'])
        base = await call('seed_part', expected_revision=0, part_id='40687', **ref)
        revision = base['revision']

        async def options(part, anchor):
            return (await call('find_placements', expected_revision=revision, part_id=part,
                               anchor_id=anchor, limit=64, **ref))['candidates']

        async def attach(candidates, check, x):
            nonlocal revision
            choice = next(c for c in candidates if c['position_ldu'] == [x, 10, 0])
            self.assertEqual(choice['checks'][check], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            added = await call('add_part', expected_revision=revision,
                               placement_id=choice['placement_id'], **ref)
            revision = added['revision']
            return added['instance_id']

        for incompatible in ('4624', '11208'):
            self.assertFalse(await options(incompatible, base['instance_id']))
        for x in (-60, 60):
            rim = await attach(await options('55981', base['instance_id']), 'wheel_pin_contact', x)
            for tyre in tyres:
                matches = await options(tyre, rim)
                self.assertTrue(matches, tyre)
                self.assertTrue(all(c['position_ldu'] == [x, 10, 0] for c in matches))
            for incompatible in ('3641', '11209'):
                self.assertFalse(await options(incompatible, rim))
            await attach(await options('58090', rim), 'tyre_seat_contact', x)
            self.assertFalse(await options('58090', rim))
        self.assertFalse(await options('55981', base['instance_id']))
        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']},
                         {'40687': 1, '55981': 2, '58090': 2})
        if out := os.environ.get('WIDE_WHEELS_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

        # The large bore must not be offered for the smaller standard pin.
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        small = await call('seed_part', expected_revision=0, part_id='4600', **ref)
        revision = small['revision']
        self.assertFalse(await options('55981', small['instance_id']))

    async def exercise_brackets(self, call):
        # Both upward and downward brackets, plus stepped stud holders.
        cases = (
            ('73562', '3022', (0, -32, 30), '3022', (0, -16, 0), False),
            ('5712', '3623', (0, -32, 0), '3623', (0, -40, 0), False),
            ('36840', '3024', (0, -8, 0), '3070b', (0, -10, -22), True),
            ('73825', '3024', (0, -8, 0), '3069b', (0, -20, -22), True),
            ('99207', '3023', (0, -8, 0), '3068b', (0, -20, -22), True),
            ('99781', '3023', (0, -8, 0), '3069b', (0, 2, -22), True),
            ('44728', '3023', (0, -8, 0), '3068b', (0, 12, -22), True),
            ('2436a', '3023', (0, -8, 0), '2431', (0, 2, -22), True),
        )
        model = await call('create_model')
        rows = (await call('list_parts', model_id=model['model_id'], category='Bracket', limit=64))['result']
        catalog = {row['part_id']: row['connections'] for row in rows}
        for bracket, base, mount, panel, target, side in cases:
            self.assertIn('underside_stud_socket', catalog[bracket])
            self.assertIn('side_stud' if side else 'top_stud', catalog[bracket])
            ref = {'model_id': (await call('create_model', allowed_parts=[base, bracket, panel]))['model_id']}
            seed = await call('seed_part', expected_revision=0, part_id=base, color=7, **ref)
            options = await call('find_placements', expected_revision=1, part_id=bracket,
                                 anchor_id=seed['instance_id'], color=4, limit=64, **ref)
            chosen = next(c for c in options['candidates']
                          if tuple(c['position_ldu']) == mount and c['quarter_turns'] == 0)
            self.assertEqual(chosen['checks']['stud_contact'], 'verified')
            self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
            holder = await call('add_part', expected_revision=1, placement_id=chosen['placement_id'], **ref)
            options = await call('find_placements', expected_revision=2, part_id=panel,
                                 anchor_id=holder['instance_id'], color=15, limit=64,
                                 side_studs_only=side, **ref)
            chosen = next(c for c in options['candidates'] if tuple(c['position_ldu']) == target
                          and c['quarter_turns'] == (None if side else 0))
            self.assertEqual(chosen['checks']['stud_contact'], 'verified')
            self.assertEqual(chosen['checks']['side_stud_contact'], 'verified' if side else 'not_applicable')
            self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=chosen['placement_id'], **ref)
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 3)
            if bracket == '44728' and (out := os.environ.get('BRACKET_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        # The downward flange may hang over an edge, not intersect a plate.
        ref = {'model_id': (await call('create_model', allowed_parts=['3022', '99781']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='3022', **ref)
        options = await call('find_placements', expected_revision=1, part_id='99781',
                             anchor_id=seed['instance_id'], limit=64, **ref)
        locations = {(tuple(c['position_ldu']), c['quarter_turns']) for c in options['candidates']}
        self.assertIn(((0, -8, -10), 0), locations)
        self.assertNotIn(((0, -8, 10), 0), locations)
        self.assertGreater(options['rejected']['collision'], 0)

    async def exercise_wings_and_arches(self, call):
        # The centered wing uses a square 2x2 mounting cavity. The handed
        # variants also work at their recognized end sockets, including moved IDs.
        cases = (
            ('51739', '3022', (0, -8, 0), '3022', (0, -16, 0), 0),
            ('41769', '3024', (-10, -8, 30), '3710', (0, -16, 30), 1),
            ('41770', '3024', (10, -8, 30), '3710', (0, -16, 30), 1),
            ('41769a', '3024', (-10, -8, 30), '3710', (0, -16, 30), 1),
            ('41770a', '3024', (10, -8, 30), '3710', (0, -16, 30), 1),
        )
        for wing, base, mount, cap, target, turn in cases:
            ref = {'model_id': (await call('create_model', allowed_parts=[base, wing, cap]))['model_id']}
            rows = (await call('list_parts', category='Wing', **ref))['result']
            self.assertEqual([r['part_id'] for r in rows], [wing])
            self.assertIn('underside_stud_socket', rows[0]['connections'])
            seed = await call('seed_part', expected_revision=0, part_id=base, color=7, **ref)
            options = await call('find_placements', expected_revision=1, part_id=wing,
                                 anchor_id=seed['instance_id'], color=4, limit=64, **ref)
            selected = next(c for c in options['candidates']
                            if tuple(c['position_ldu']) == mount and c['quarter_turns'] == 0)
            self.assertEqual(selected['checks']['stud_contact'], 'verified')
            self.assertEqual(selected['checks']['formblocks_overlap'], 'verified')
            if wing == '51739':
                self.assertGreater(options['rejected']['collision'], 0)
            added = await call('add_part', expected_revision=1, placement_id=selected['placement_id'], **ref)
            options = await call('find_placements', expected_revision=2, part_id=cap,
                                 anchor_id=added['instance_id'], color=15, limit=64, **ref)
            selected = next(c for c in options['candidates']
                            if tuple(c['position_ldu']) == target and c['quarter_turns'] == turn)
            self.assertEqual(selected['checks']['stud_contact'], 'verified')
            self.assertEqual(selected['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=selected['placement_id'], **ref)
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 3)
            if wing == '51739' and (out := os.environ.get('WING_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        for arch, base, half_span, height in (
            ('3659', '3710', 30, 24), ('92950', '3666', 50, 24), ('3307', '3666', 50, 48),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=[base, '3005', arch]))['model_id']}
            rows = (await call('list_parts', category='Arch', **ref))['result']
            self.assertEqual([r['part_id'] for r in rows], [arch])
            self.assertIn('underside_stud_socket', rows[0]['connections'])
            seed = await call('seed_part', expected_revision=0, part_id=base, color=7, **ref)
            revision = seed['revision']

            async def options(part, anchor):
                return await call('find_placements', expected_revision=revision, part_id=part,
                                  anchor_id=anchor, limit=64, color=4, **ref)

            async def place(result, location):
                nonlocal revision
                chosen = next(c for c in result['candidates'] if tuple(c['position_ldu']) == location
                              and c['quarter_turns'] == 0)
                self.assertEqual(chosen['checks']['stud_contact'], 'verified')
                self.assertEqual(chosen['checks']['formblocks_overlap'], 'verified')
                applied = await call('add_part', expected_revision=revision, placement_id=chosen['placement_id'], **ref)
                revision = applied['revision']
                return applied['instance_id']

            pillars = [await place(await options('3005', seed['instance_id']), (x, -24, 0))
                       for x in (-half_span, half_span)]
            target = (0, -24 - height, 0)
            if arch == '3659':
                # A taller column in the opening must block this arch pose.
                obstruction = await place(await options('3005', seed['instance_id']), (-10, -24, 0))
                await place(await options('3005', obstruction), (-10, -48, 0))
                obstructed = await options(arch, pillars[0])
                self.assertGreater(obstructed['rejected']['collision'], 0)
                self.assertFalse(any(tuple(c['position_ldu']) == target and c['quarter_turns'] == 0
                                     for c in obstructed['candidates']))
                for _ in range(2):
                    revision = (await call('undo', expected_revision=revision, **ref))['revision']
            choices = await options(arch, pillars[0])
            aligned = next(c for c in choices['candidates'] if tuple(c['position_ldu']) == target
                           and c['quarter_turns'] == 0)
            self.assertEqual(set(aligned['contacts']), set(pillars))
            bridge = await place(choices, target)
            await place(await options(base, bridge), (0, target[1] - 8, 0))
            export = await call('export_model', expected_revision=revision, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 5)
            if arch == '92950' and (out := os.environ.get('ARCH_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

    async def exercise_catalog_categories(self, call):
        # Include reference-set parts and other members of the same categories.
        cases = (
            ('3940b', '3022', 'Support', 'underside_stud_socket', 'stud_contact'),
            ('19789', '3022', 'Support', 'underside_stud_socket', 'stud_contact'),
            ('58176', '4085d', 'Cylinder', 'bar', 'clip_contact'),
            ('24593', '3031', 'Cylinder', 'underside_stud_socket', 'stud_contact'),
            ('65571', '15712', 'Exhaust', 'bar', 'clip_contact'),
            ('40620', '15712', 'Exhaust', 'bar', 'clip_contact'),
            ('2435', '3024', 'Plant', 'underside_stud_socket', 'stud_contact'),
            ('32607', '3024', 'Plant', 'underside_stud_socket', 'stud_contact'),
            ('51270', '3024', 'Plant', 'underside_stud_socket', 'stud_contact'),
            ('15279', '3024', 'Plant', 'underside_stud_socket', 'stud_contact'),
        )
        for part, base, category, connection, check in cases:
            ref = {'model_id': (await call('create_model', allowed_parts=[part, base]))['model_id']}
            rows = (await call('list_parts', category=category, query=part, **ref))['result']
            self.assertIn(connection, next(row['connections'] for row in rows if row['part_id'] == part))
            anchor = await call('seed_part', expected_revision=0, part_id=base, **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=anchor['instance_id'], limit=64, **ref)
            self.assertTrue(options['candidates'], (part, options['rejected']))
            choice = options['candidates'][0]
            self.assertEqual(choice['checks'][check], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)

        # A known bar is insufficient when the cylinder collides with this clip.
        ref = {'model_id': (await call('create_model', allowed_parts=['58176', '15712']))['model_id']}
        anchor = await call('seed_part', expected_revision=0, part_id='15712', **ref)
        options = await call('find_placements', expected_revision=1, part_id='58176',
                             anchor_id=anchor['instance_id'], **ref)
        self.assertFalse(options['candidates'])
        self.assertGreater(options['rejected'].get('collision', 0), 0)
        await call('create_model', expect_error='Unsupported parts', allowed_parts=['2207'])

    async def exercise_accessories(self, call):
        all_parts = (await call('create_model'))['model_id']
        for part, category, connection in (
            ('30150', 'Container', 'underside_stud_socket'),
            ('4599b', 'Tap', 'underside_stud_socket'),
            ('90397', 'Minifig Accessory', 'underside_stud_socket'),
            *((part, 'Minifig Accessory', 'bar') for part in ('64644', '92585', '76700', '4349')),
        ):
            rows = (await call('list_parts', model_id=all_parts, category=category, query=part))['result']
            self.assertIn(connection, next(row['connections'] for row in rows if row['part_id'] == part))
        # Unsupported flexible assemblies and parts without a known connection
        # must neither enter the catalogue nor be usable through a restricted list.
        for part in ('76384', '60169', '88704'):
            rows = (await call('list_parts', model_id=all_parts, category='Minifig Accessory', query=part))['result']
            self.assertNotIn(part, [r['part_id'] for r in rows])
            await call('create_model', expect_error='Unsupported parts', allowed_parts=[part])

        # Containers, taps and surfboards all use the same stud placement path.
        for part, base, mount, turn, top in (
            ('30150', '3021', (0, -8, 0), 0, '3023'),
            ('4599b', '3024', (0, -24, 0), 0, '3070b'),
            ('90397', '3023', (0, -8, 0), 1, '3023'),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=[part, base, top]))['model_id']}
            seed = await call('seed_part', expected_revision=0, part_id=base, color=7, **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=seed['instance_id'], color=4, limit=64, **ref)
            choice = next(c for c in options['candidates']
                          if tuple(c['position_ldu']) == mount and c['quarter_turns'] == turn)
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            holder = await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            options = await call('find_placements', expected_revision=2, part_id=top,
                                 anchor_id=holder['instance_id'], color=15, limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['checks']['stud_contact'] == 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=choice['placement_id'], **ref)
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 3)

        # A normal clip on a plate accepts rigid accessory handles.
        for tool in ('64644', '92585', '76700', '4349'):
            ref = {'model_id': (await call('create_model', allowed_parts=['3024', '15712', tool]))['model_id']}
            seed = await call('seed_part', expected_revision=0, part_id='3024', color=7, **ref)
            options = await call('find_placements', expected_revision=1, part_id='15712', color=0,
                                 anchor_id=seed['instance_id'], **ref)
            choice = next(c for c in options['candidates'] if c['quarter_turns'] == 0)
            clip = await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            options = await call('find_placements', expected_revision=2, part_id=tool, color=4,
                                 anchor_id=clip['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['checks']['clip_contact'] == 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=choice['placement_id'], **ref)
            after = await call('find_placements', expected_revision=3, part_id=tool, color=4,
                               anchor_id=clip['instance_id'], limit=64, **ref)
            self.assertFalse(any(c['position_ldu'] == choice['position_ldu']
                                 and c['rotation_ldraw'] == choice['rotation_ldraw']
                                 for c in after['candidates']))
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']},
                             {'3024': 1, '15712': 1, tool: 1})
            if tool == '76700' and (out := os.environ.get('ACCESSORY_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

    async def exercise_curved_sockets(self, call):
        # Inverted slope with a non-grid bottom contour: all four inner
        # sockets must mate, not just one inferred contact.
        ref = {'model_id': (await call('create_model', allowed_parts=['3710','52501']))['model_id']}
        base = await call('seed_part', expected_revision=0, part_id='3710', **ref)
        rows = (await call('list_parts', **ref, query='52501'))['result']
        self.assertIn('underside_stud_socket',rows[0]['connections'])
        pose = await call('find_placements', **ref, expected_revision=1, part_id='52501',
                          anchor_id=base['instance_id'], position_ldu=[0,-24,0], quarter_turns=[1])
        self.assertEqual(len(pose['candidates']),1)
        candidate = pose['candidates'][0]
        diag = await call('diagnose_placement', **ref, expected_revision=1, part_id='52501',
                          position_ldu=candidate['position_ldu'], rotation_ldraw=candidate['rotation_ldraw'])
        self.assertTrue(diag['valid'])
        self.assertEqual(len(diag['evidence']['matched_connections']),4)
        await call('add_part', **ref, expected_revision=1, placement_id=candidate['placement_id'])
        self.assertEqual((await call('inspect_model',**ref))['pieces'][-1]['contacts'],[base['instance_id']])

        parts = ('25269', '25269p01', '1748', '29119', '29120')
        model = (await call('create_model'))['model_id']
        for part in parts:
            category = 'Slope' if part in ('29119', '29120') else 'Tile'
            rows = (await call('list_parts', model_id=model, category=category, query=part))['result']
            self.assertIn('underside_stud_socket',
                          next(row['connections'] for row in rows if row['part_id'] == part))

        # Quarter-round and patterned tiles can sit in all four orientations.
        for part in ('25269', '25269p01'):
            ref = {'model_id': (await call('create_model', allowed_parts=['3024', part]))['model_id']}
            base = await call('seed_part', expected_revision=0, part_id='3024', **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=base['instance_id'], limit=64, **ref)
            self.assertEqual({c['quarter_turns'] for c in options['candidates']}, {0, 1, 2, 3})
            self.assertTrue(all(tuple(c['position_ldu']) == (0, -8, 0) for c in options['candidates']))
            choice = options['candidates'][0]
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            self.assertFalse((await call('find_placements', expected_revision=2, part_id=part,
                                        anchor_id=base['instance_id'], **ref))['candidates'])
            export = await call('export_model', expected_revision=2, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 2)
            if part == '25269p01' and (out := os.environ.get('CURVED_TILE_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        # Half-round tile has two separate attachment centres.
        ref = {'model_id': (await call('create_model', allowed_parts=['3024', '1748']))['model_id']}
        base = await call('seed_part', expected_revision=0, part_id='3024', **ref)
        options = await call('find_placements', expected_revision=1, part_id='1748',
                             anchor_id=base['instance_id'], limit=64, **ref)
        self.assertEqual({tuple(c['position_ldu']) for c in options['candidates'] if c['quarter_turns'] == 0},
                         {(-10, -8, 0), (10, -8, 0)})
        await call('add_part', expected_revision=1, placement_id=options['candidates'][0]['placement_id'], **ref)

        # The mirrored slopes mount at their recessed upper socket, but
        # their lower overhang must not intersect the supporting plate.
        for part in ('29119', '29120'):
            ref = {'model_id': (await call('create_model', allowed_parts=['3022', part]))['model_id']}
            base = await call('seed_part', expected_revision=0, part_id='3022', **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=base['instance_id'], limit=64, **ref)
            self.assertGreater(options['rejected'].get('collision', 0), 0)
            self.assertEqual({tuple(c['position_ldu']) for c in options['candidates'] if c['quarter_turns'] == 0},
                             {(-10, 8, -20), (10, 8, -20)})
            choice = next(c for c in options['candidates'] if c['quarter_turns'] == 0
                          and tuple(c['position_ldu']) == (-10, 8, -20))
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            remaining = await call('find_placements', expected_revision=2, part_id=part,
                                   anchor_id=base['instance_id'], limit=64, **ref)
            self.assertFalse(any(c['position_ldu'] == choice['position_ldu']
                                 and c['quarter_turns'] == choice['quarter_turns']
                                 for c in remaining['candidates']))
            export = await call('export_model', expected_revision=2, **ref)
            self.assertEqual(sum(r['quantity'] for r in export['bom']), 2)
            if part == '29120' and (out := os.environ.get('CURVED_SLOPE_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

    async def exercise_claw_clips(self, call):
        parts = ('48729', '48729a', '48729b', '3484', '30095', '6020')
        model = (await call('create_model'))['model_id']
        for part in parts:
            rows = (await call('list_parts', model_id=model, category='Bar', query=part))['result']
            row = next(r for r in rows if r['part_id'] == part)
            self.assertTrue({'bar', 'clip'} <= set(row['connections']))
        # Both ends must work: the shaft in a regular clip, then a bar held
        # by the claw itself. Include the moved ID and all three variants.
        for claw in parts[:4]:
            ref = {'model_id': (await call('create_model', allowed_parts=[
                '3024', '15712', claw, '30374', '3705']))['model_id']}
            seed = await call('seed_part', expected_revision=0, part_id='3024', **ref)
            options = await call('find_placements', expected_revision=1, part_id='15712',
                                 anchor_id=seed['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['quarter_turns'] == 0)
            clip = await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            options = await call('find_placements', expected_revision=2, part_id=claw,
                                 anchor_id=clip['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['checks']['clip_contact'] == 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            held = await call('add_part', expected_revision=2, placement_id=choice['placement_id'], **ref)
            options = await call('find_placements', expected_revision=3, part_id='30374',
                                 anchor_id=held['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['checks']['clip_contact'] == 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=3, placement_id=choice['placement_id'], **ref)
            occupied = await call('find_placements', expected_revision=4, part_id='30374',
                                  anchor_id=held['instance_id'], limit=64, **ref)
            self.assertFalse(occupied['candidates'])
            self.assertGreater(occupied['rejected'].get('collision', 0), 0)
            incompatible = await call('find_placements', expected_revision=4, part_id='3705',
                                      anchor_id=held['instance_id'], **ref)
            self.assertFalse(incompatible['candidates'])
            export = await call('export_model', expected_revision=4, **ref)
            self.assertEqual({r['part_id']: r['quantity'] for r in export['bom']},
                             {'3024': 1, '15712': 1, claw: 1, '30374': 1})
            if claw == '48729b' and (out := os.environ.get('CLAW_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        # Independent examples of inline clips, not just the claw family.
        for part in parts[4:]:
            ref = {'model_id': (await call('create_model', allowed_parts=[part, '30374']))['model_id']}
            seed = await call('seed_part', expected_revision=0, part_id=part, **ref)
            options = await call('find_placements', expected_revision=1, part_id='30374',
                                 anchor_id=seed['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['checks']['clip_contact'] == 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)

    async def exercise_doors_windows(self, call):
        # Both left/right vehicle door families and several frame sizes.
        for part, category in (
            ('3821', 'Door'), ('3822', 'Door'),
            ('92262', 'Door'), ('92263', 'Door'),
            ('60596', 'Door'), ('60594', 'Window'),
            ('60598', 'Window'), ('4132', 'Window'), ('60806', 'Window'),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=[
                '3020', part, '3024']))['model_id']}
            rows = (await call('list_parts', category=category, query=part, **ref))['result']
            row = next(r for r in rows if r['part_id'] == part)
            self.assertTrue({'top_stud', 'underside_stud_socket'} <= set(row['connections']))
            seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
            options = await call('find_placements', expected_revision=1, part_id=part,
                                 anchor_id=seed['instance_id'], limit=64, **ref)
            choice = next(c for c in options['candidates'] if c['quarter_turns'] == 0)
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            placed = await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            repeated = await call('find_placements', expected_revision=2, part_id=part,
                                  anchor_id=seed['instance_id'], limit=64, **ref)
            self.assertFalse(any(c['position_ldu'] == choice['position_ldu']
                                 and c['rotation_ldraw'] == choice['rotation_ldraw']
                                 for c in repeated['candidates']))
            self.assertGreater(repeated['rejected']['collision'], 0)
            caps = await call('find_placements', expected_revision=2, part_id='3024',
                              anchor_id=placed['instance_id'], limit=64, **ref)
            cap = next(c for c in caps['candidates'] if c['checks']['stud_contact'] == 'verified')
            self.assertEqual(cap['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=2, placement_id=cap['placement_id'], **ref)
            export = await call('export_model', expected_revision=3, **ref)
            self.assertEqual({r['part_id'] for r in export['bom']}, {'3020', part, '3024'})
            if part == '60594' and (out := os.environ.get('DOOR_WINDOW_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        # An opening pane is not supported merely because a frame is.
        await call('create_model', expect_error='Unsupported parts', allowed_parts=['86210'])

    async def exercise_part_ids(self, call):
        # LDraw alias plus exact external keywords on ordinary, printed and
        # clip-equipped pieces. No per-part routing is used by the engine.
        for requested, canonical, category in (
            ('99563', '99563', 'Tile'),
            ('3010pb332', '3010p76', 'Brick'),
            ('bricklink:3010pb332', '3010p76', 'Brick'),
            ('30237b', '95820', 'Brick'),
            ('4085d', '60897', 'Plate'),
            ('98138pb055', '98138p87', 'Tile'),
        ):
            ref = {'model_id': (await call('create_model', allowed_parts=[
                '3020', requested]))['model_id']}
            rows = (await call('list_parts', category=category, query=requested, **ref))['result']
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['part_id'], rows[0]['ldraw_id']), (requested, canonical))
            seed = await call('seed_part', expected_revision=0, part_id='3020', **ref)
            if canonical != requested:
                await call('find_placements', expect_error='not allowed', expected_revision=1,
                           part_id=canonical, anchor_id=seed['instance_id'], **ref)
            candidates = await call('find_placements', expected_revision=1, part_id=requested,
                                    anchor_id=seed['instance_id'], limit=64, **ref)
            choice = candidates['candidates'][0]
            self.assertEqual(choice['checks']['stud_contact'], 'verified')
            self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
            await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
            model = await call('inspect_model', **ref)
            self.assertEqual((model['pieces'][-1]['part_id'], model['pieces'][-1]['ldraw_id']),
                             (requested, canonical))
            export = await call('export_model', expected_revision=2, **ref)
            self.assertEqual({row['part_id'] for row in export['bom']}, {'3020', canonical})
            self.assertIn(f' {canonical}.dat', export['mpd'])
            if requested == '3010pb332' and (out := os.environ.get('PART_IDS_MPD')):
                Path(out).write_bytes(export['mpd'].encode())

        all_parts = (await call('create_model'))['model_id']
        for requested, target in (('bricklink:3660', '3660b'), ('rebrickable:64567', '64567a'),
                                  ('3023', '3023')):
            rows = (await call('list_parts', model_id=all_parts, query=requested))['result']
            self.assertEqual([(r['part_id'], r['ldraw_id']) for r in rows], [(requested, target)])
        # Native LDraw 3660 points to an obsolete part and must not be silently
        # substituted. BrickLink 64567 has two explicit matches. No guessing
        # for an absent pattern or an unsupported mechanical family.
        for part in ('3660', '64567', 'bricklink:64567', '15068pb439',
                     'bricklink:60603', '../../3001'):
            await call('create_model', expect_error='Unsupported parts', allowed_parts=[part])

        # Explicit source selection can resolve a native-number conflict,
        # and the canonical LDraw file is exported even for the seed.
        ref = {'model_id': (await call('create_model', allowed_parts=[
            'bricklink:3660', '3024']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='bricklink:3660', **ref)
        options = await call('find_placements', expected_revision=1, part_id='3024',
                             anchor_id=seed['instance_id'], limit=64, **ref)
        choice = options['candidates'][0]
        self.assertEqual(choice['checks']['stud_contact'], 'verified')
        await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)
        export = await call('export_model', expected_revision=2, **ref)
        self.assertEqual({r['part_id'] for r in export['bom']}, {'3660b', '3024'})

    async def exercise_side_studs(self, call):
        parts = ['65202', '30414', '87609', '3069b', '3023', '3070b']
        ref = {'model_id': (await call('create_model', allowed_parts=parts))['model_id']}
        for part, category in (('30414', 'Brick'), ('87609', 'Plate')):
            rows = (await call('list_parts', category=category, query=part, **ref))['result']
            self.assertEqual(len(rows), 1)
            self.assertIn('side_stud', rows[0]['connections'])
        base = await call('seed_part', expected_revision=0, part_id='65202', color=0, **ref)
        revision = base['revision']

        async def options(part, anchor, color, *, side_only=False, limit=64):
            return await call('find_placements', expected_revision=revision, part_id=part,
                              anchor_id=anchor, color=color, limit=limit, side_studs_only=side_only, **ref)

        async def add(candidate, anchor, *, side=False):
            nonlocal revision
            self.assertIn(anchor, candidate['contacts'])
            self.assertEqual(candidate['checks']['stud_contact'], 'verified')
            self.assertEqual(candidate['checks']['side_stud_contact'], 'verified' if side else 'not_applicable')
            self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
            piece = await call('add_part', expected_revision=revision, placement_id=candidate['placement_id'], **ref)
            revision = piece['revision']
            return piece['instance_id']

        chassis = base['instance_id']
        self.assertFalse((await options('3069b', chassis, 1, side_only=True))['candidates'])
        for part, mount_position, turn, detail, detail_position in (
            ('87609', [-50, -16, -20], 1, '3069b', [-68, -10, 0]),
            ('30414', [50, -8, 0], 3, '3023', [68, 2, 0]),
        ):
            mounts = await options(part, chassis, 15)
            upright = next(c for c in mounts['candidates']
                           if c['position_ldu'] == mount_position and c['quarter_turns'] == turn)
            mount = await add(upright, chassis)
            choices = await options(detail, mount, 1, side_only=True, limit=20)
            self.assertTrue(all(c['checks']['side_stud_contact'] == 'verified' for c in choices['candidates']))
            sideways = next(c for c in choices['candidates'] if c['position_ldu'] == detail_position)
            self.assertIsNone(sideways['quarter_turns'])
            panel = await add(sideways, mount, side=True)
            after = await options(detail, mount, 1, side_only=True)
            self.assertGreater(after['rejected']['collision'], 0)
            self.assertFalse(any(c['position_ldu'] == sideways['position_ldu']
                                 and c['rotation_ldraw'] == sideways['rotation_ldraw']
                                 for c in after['candidates']))
            if detail == '3023':
                # Attach a tile to the now-horizontal top studs of a standard plate.
                tiles = await options('3070b', panel, 14)
                tile = next(c for c in tiles['candidates'] if c['position_ldu'][0] == 76)
                await add(tile, panel, side=True)

        model = await call('inspect_model', **ref)
        self.assertEqual(sum(p['checks']['side_stud_contact'] == 'verified' for p in model['pieces']), 3)
        export = await call('export_model', expected_revision=revision, **ref)
        self.assertEqual({row['part_id'] for row in export['bom']}, set(parts))
        self.assertEqual(export['mpd'].splitlines().count('0 STEP'), 5)
        if out := os.environ.get('SIDE_STUDS_MPD'):
            Path(out).write_bytes(export['mpd'].encode())

    async def exercise_geometric_catalog(self, call):
        # A finite collection contains a 1x2 plate, small plate, brick,
        # side-stud brick, tile and wheel. No knowledge of IDs is required
        # when searching. The bounds are measured, not inferred from names.
        ref = {'model_id': (await call('create_model', inventory={
            '3023': 2, '3024': 1, '3020': 3, '3004': 4,
            '30414': 2, '3070b': 2, '11208': 2,
        }))['model_id']}

        async def search(**kwargs):
            return (await call('list_parts', **ref, **kwargs))['result']

        args = {'category': 'Plate', 'min_size_ldu': [20, 12, 20],
                'max_size_ldu': [20, 12, 40],
                'required_connections': ['top_stud', 'underside_stud_socket']}
        rows = await search(**args)
        self.assertEqual([r['part_id'] for r in rows], ['3023', '3024'])
        self.assertEqual(rows[0]['size_ldu'], [40, 12, 20])
        self.assertEqual(await search(**args, limit=1, offset=1), rows[1:])
        self.assertEqual(await search(**args, allow_horizontal_rotation=False), rows[1:])
        self.assertEqual(await search(**args, minimum_quantity=2), rows[:1])
        self.assertEqual([r['part_id'] for r in await search(required_connections=['side_stud'])], ['30414'])
        self.assertEqual([r['part_id'] for r in await search(required_connections=['wheel_pin_bore'])], ['11208'])
        self.assertEqual(await search(required_connections=['side_stud', 'wheel_pin_bore']), [])
        self.assertEqual([r['part_id'] for r in await search(category='Tile', max_size_ldu=[20, 8, 20])], ['3070b'])
        state = await call('inspect_model', **ref)
        self.assertEqual(state['revision'], 0)
        seed = await call('seed_part', expected_revision=0, part_id=rows[0]['part_id'], **ref)
        self.assertEqual(await search(**args, minimum_quantity=2), [])
        await call('undo', expected_revision=seed['revision'], **ref)
        self.assertEqual(await search(**args, minimum_quantity=2), rows[:1])

        # An unlimited model still supports geometry and quantity filtering
        # without requiring a finite stock declaration or an exact part ID.
        unlimited = (await call('create_model'))['model_id']
        result = (await call('list_parts', model_id=unlimited, category='Plate',
                             query='1 x 2', min_size_ldu=[40, 12, 20], max_size_ldu=[40, 12, 20],
                             required_connections=['top_stud'], minimum_quantity=100, limit=1))['result']
        self.assertEqual(len(result), 1)
        self.assertNotIn('quantity_remaining', result[0])
        await call('list_parts', min_size_ldu=[-1, 0, 0], expect_error='Size must', **ref)
        await call('list_parts', min_size_ldu=[40, 12, 20], max_size_ldu=[20, 12, 20],
                   expect_error='Minimum size', **ref)
        await call('list_parts', minimum_quantity=0, expect_error='minimum_quantity', **ref)

    async def exercise_catalog(self, call, model_id):
        # These choices were absent from the eight-part pilot.
        for part_id, category in (('3002', 'Brick'), ('3010', 'Brick'), ('3021', 'Plate'),
                                  ('4286', 'Slope'), ('3070b', 'Tile')):
            rows = (await call('list_parts', model_id=model_id, category=category, query=part_id))['result']
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['part_id'], rows[0]['category']), (part_id, category))
            self.assertIn('underside_stud_socket', rows[0]['connections'])
        first = (await call('list_parts', model_id=model_id, category='Plate', query='2 x 3', limit=1))['result']
        second = (await call('list_parts', model_id=model_id, category='Plate', query='2 x 3', limit=1, offset=1))['result']
        self.assertEqual((len(first), len(second)), (1, 1))
        self.assertNotEqual(first[0]['part_id'], second[0]['part_id'])
        await call('create_model', expect_error='Unsupported parts', allowed_parts=['does_not_exist'])
        await call('seed_part', expect_error='unsupported', model_id=model_id,
                   expected_revision=0, part_id='does_not_exist')
        base = await call('seed_part', model_id=model_id, expected_revision=0, part_id='3021')
        options = await call('find_placements', model_id=model_id, expected_revision=1,
                             part_id='3002', anchor_id=base['instance_id'])
        self.assertTrue(options['candidates'])
        placed = await call('add_part', model_id=model_id, expected_revision=1,
                            placement_id=options['candidates'][0]['placement_id'])
        result = await call('export_model', model_id=model_id, expected_revision=placed['revision'])
        self.assertEqual([row['part_id'] for row in result['bom']], ['3002', '3021'])


if __name__ == '__main__':
    unittest.main()

