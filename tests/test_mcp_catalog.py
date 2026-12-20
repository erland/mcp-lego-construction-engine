"""Catalog queries, physical inventory and previews through the real MCP transport."""
from base64 import b64decode
import json
import numpy as np
from test_thumbnail import read_png
import os
from pathlib import Path

from mcp_test_support import MCPScenarioTestCase, mcp_scenario


class CatalogMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_part_preview(self, call, session, ldraw):
        model_id = (await call('create_model'))['model_id']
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


    @mcp_scenario
    async def test_identity_import(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_catalog(self, call, session, ldraw):
        model_id = (await call('create_model'))['model_id']
        self.assertIn('3001', [p['part_id'] for p in (await call('list_parts', model_id=model_id, query='3001'))['result']])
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


    @mcp_scenario
    async def test_geometric_catalog(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_part_ids(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_catalog_categories(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_inventory_counts(self, call, session, ldraw):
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


    @mcp_scenario
    async def test_color_inventory(self, call, session, ldraw):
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

