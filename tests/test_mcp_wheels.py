"""Wheel and tyre assemblies through MCP."""
import os
from pathlib import Path

from mcp_test_support import MCPScenarioTestCase, mcp_scenario


class WheelMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_city_wheels(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_rim_hubs(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_tyre_profiles(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_heavy_wheels(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_hollow_wheel_pins(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_wide_wheels(self, call, session, ldraw):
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

