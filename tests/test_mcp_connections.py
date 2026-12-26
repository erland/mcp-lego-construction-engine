"""Connector families, hinges, clips and side studs through MCP."""
import os
from pathlib import Path

from mcp_test_support import MCPScenarioTestCase, mcp_scenario


class ConnectionMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_axles(self, call, session, ldraw):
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
            # The ends are taken. A wheel still fits on the bare stretch beside the brick.
            further = (await options('3482c01', axle_id))['candidates']
            self.assertTrue(all(abs(c['position_ldu'][2] - center) <= 30 for c in further), further[:2])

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


    @mcp_scenario
    async def test_pins(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_clips(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_hinges(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_wheel_bar_families(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_side_studs(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_accessories(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_claw_clips(self, call, session, ldraw):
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

