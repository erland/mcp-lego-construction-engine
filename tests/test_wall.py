"""Build and export a low wall using the actual local MCP transport."""
from base64 import b64decode
import json
import numpy as np
from test_thumbnail import read_png
import hashlib
import math
import os
from pathlib import Path
import unittest

from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


class WallTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_build_wall_through_mcp(self, call, session, ldraw):
        empty = (await call('create_model', allowed_parts=[]))['model_id']
        self.assertEqual((await call('list_parts', model_id=empty))['result'], [])
        await call('preview_model', expect_error='Modellen har inga delar', model_id=empty, expected_revision=0)
        model = await call('create_model', allowed_parts=['3034', '3004', '3023'])
        ref = {'model_id': model['model_id']}
        self.assertEqual([p['part_id'] for p in (await call('list_parts', query='brick', **ref))['result']], ['3004'])
        await seed_first(call, expect_error='not allowed', expected_revision=0, part_id='3001', **ref)
        base = await seed_first(call, expected_revision=0, part_id='3034', color=7, **ref)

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


if __name__ == '__main__':
    unittest.main()
