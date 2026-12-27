"""Standard MCP image blocks and explicit server-side delivery metadata."""
from base64 import b64decode
import json
import os
import unittest

from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first
from test_thumbnail import read_png


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PreviewResponseTest(MCPScenarioTestCase):
    def assert_preview(self, result, count):
        self.assertFalse(result.isError, result)
        self.assertIsNone(result.structuredContent)
        self.assertEqual([b.type for b in result.content], ['text'] + ['image']*count)
        metadata = json.loads(result.content[0].text)
        self.assertEqual(metadata['image_count'], count)
        self.assertEqual(metadata['image_mime_type'], 'image/png' if count else None)
        for i, block in enumerate(result.content[1:]):
            self.assertEqual(block.mimeType, 'image/png')
            pixels = read_png(b64decode(block.data))
            dims = metadata['images'][i] if 'images' in metadata else metadata
            self.assertEqual(pixels.shape[:2], (dims['height'], dims['width']))
        return metadata

    @mcp_scenario
    async def test_preview_delivery_contract(self, call, session, ldraw):
        tools = {t.name:t for t in (await session.list_tools()).tools}
        names = {name for name in tools if name.startswith('preview_')}
        self.assertEqual(names, {'preview_model','preview_catalog_parts','preview_part',
            'preview_changes'})
        for name in names:
            self.assertIn('content_items', tools[name].description)
            self.assertIn('image_count', tools[name].description)

        m = (await call('create_model', inventory={'3020':1,'3024':2}))['model_id']
        anchor = (await seed_first(call, model_id=m, expected_revision=0, part_id='3020'))['instance_id']
        ref = dict(model_id=m, expected_revision=1)
        before = await call('inspect_model', model_id=m)
        for views in (None, ['isometric','top']):
            args = ref if views is None else {**ref,'views':views}
            self.assert_preview(await session.call_tool('preview_model', args), 1 if views is None else 2)
        free = await session.call_tool('preview_model', {**ref,'camera':{'azimuth_deg':35}})
        self.assert_preview(free, 1)
        self.assertEqual(free.structuredContent['camera'] if free.structuredContent else
                         __import__('json').loads(free.content[0].text)['camera'],
                         {'azimuth_deg':35,'elevation_deg':25})
        await call('preview_model', expect_error='Give a camera or a view', **ref, view='top',
                   camera={'azimuth_deg':0})
        self.assert_preview(await session.call_tool('preview_part', {'part_id':'3024'}), 1)
        self.assert_preview(await session.call_tool('preview_catalog_parts', {'model_id':m,'query':'no-such-part'}), 0)
        self.assert_preview(await session.call_tool('preview_catalog_parts', {'model_id':m,'query':'3024'}), 1)
        found = await call('find_placements', **ref, part_id='3024', anchor_id=anchor,
                           position_ldu=[10,-8,10], quarter_turns=[0])
        self.assert_preview(await session.call_tool('preview_changes', {**ref,
            'placement_ids':[found['candidates'][0]['placement_id']], 'views':['isometric','top']}), 2)
        picked = [found['candidates'][0]['placement_id']]
        move = [[{'instance_id':anchor,'rotate_y_deg':90}]]
        for wrong in ({}, {'placement_ids':picked,'alternatives':move}, {'submodel_id':'group'},
                      {'alternatives':move,'dim_existing_parts':False}):
            await call('preview_changes', expect_error='Error executing tool preview_changes', **ref, **wrong)
        for wrong in ({}, {'submodel_id':'group'}, {'changes':move[0],'submodel_id':'group'}):
            await call('transform_parts', expect_error='Give changes, or submodel_id', **ref, **wrong)
        self.assertEqual(await call('inspect_model', model_id=m), before)
