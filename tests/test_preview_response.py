"""Standard MCP image blocks and explicit server-side delivery metadata."""
from base64 import b64decode
import json
import os
import unittest

from mcp_test_support import MCPScenarioTestCase, mcp_scenario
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
            'preview_placements','preview_placement_diagnosis','preview_build_steps','preview_transforms','preview_submodel_transform'})
        for name in names:
            self.assertIn('content_items', tools[name].description)
            self.assertIn('image_count', tools[name].description)

        m = (await call('create_model', inventory={'3020':1,'3024':2}))['model_id']
        anchor = (await call('seed_part', model_id=m, expected_revision=0, part_id='3020'))['instance_id']
        ref = dict(model_id=m, expected_revision=1)
        before = await call('inspect_model', model_id=m)
        for views in (None, ['isometric','top']):
            args = ref if views is None else {**ref,'views':views}
            self.assert_preview(await session.call_tool('preview_model', args), 1 if views is None else 2)
        self.assert_preview(await session.call_tool('preview_part', {'part_id':'3024'}), 1)
        self.assert_preview(await session.call_tool('preview_catalog_parts', {'model_id':m,'query':'no-such-part'}), 0)
        self.assert_preview(await session.call_tool('preview_catalog_parts', {'model_id':m,'query':'3024'}), 1)
        found = await call('find_placements', **ref, part_id='3024', anchor_id=anchor,
                           position_ldu=[10,-8,10], quarter_turns=[0])
        self.assert_preview(await session.call_tool('preview_placements', {**ref,
            'placement_ids':[found['candidates'][0]['placement_id']], 'views':['isometric','top']}), 2)
        self.assert_preview(await session.call_tool('preview_build_steps', {**ref,'alternatives':[[
            {'ref':'top','part_id':'3024','position_ldu':[10,-8,10],'anchor_id':anchor}]]}), 1)
        self.assertEqual(await call('inspect_model', model_id=m), before)
