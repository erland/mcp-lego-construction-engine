"""Vehicle bodywork, brackets and shaped parts through MCP."""
from base64 import b64decode
import json
import numpy as np
from test_thumbnail import read_png
import os
from pathlib import Path

from mcp_test_support import MCPScenarioTestCase, mcp_scenario


class BodyworkMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_targeted_60312(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_bodywork(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_roof_bridge(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_engine_scoop(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_vehicle_base(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_vehicle_body(self, call, session, ldraw):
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

        # A trailer base without wheel pins can be an anchor through its studs.
        ref = {'model_id': (await call('create_model', allowed_parts=['510', '3024']))['model_id']}
        seed = await call('seed_part', expected_revision=0, part_id='510', **ref)
        rows = (await call('list_parts', category='Vehicle', query='510', **ref))['result']
        self.assertEqual(rows[0]['connections'], ['top_stud', 'underside_stud_socket'])
        choices = await call('find_placements', expected_revision=1, part_id='3024',
                             anchor_id=seed['instance_id'], limit=64, **ref)
        choice = choices['candidates'][0]
        self.assertEqual(choice['checks']['stud_contact'], 'verified')
        self.assertEqual(choice['checks']['formblocks_overlap'], 'verified')
        await call('add_part', expected_revision=1, placement_id=choice['placement_id'], **ref)


    @mcp_scenario
    async def test_brackets(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_wings_and_arches(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_curved_sockets(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_doors_windows(self, call, session, ldraw):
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

