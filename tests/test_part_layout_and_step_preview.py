"""A part's cells without pictures, a picture of a build step, and short answers."""
import json
import os
from pathlib import Path
import unittest

from lego_engine.mcp_tools.inspection import compact_piece
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class LayoutAndStepPreviewTest(MCPScenarioTestCase):
    async def layout(self, session, part):
        result = await session.call_tool('preview_part', {'part_id': part, 'images': False})
        self.assertEqual([block.type for block in result.content], ['text'])
        return json.loads(result.content[0].text)['layout']

    @mcp_scenario
    async def test_cells_and_side_studs_in_build_step_words(self, call, session, ldraw):
        brick = await self.layout(session, '87087')
        self.assertEqual(brick['top_studs'], [[0, 0, 0]])
        self.assertEqual(brick['underside_sockets'], [[0, 0, -24]])
        self.assertEqual(brick['other_connectors'],
                         [{'connector': 'c3', 'kind': 'stud', 'points': 'forward', 'position': [0, -10, 10]}])
        self.assertEqual(brick['bounds']['max'][1], 4)
        plate = await self.layout(session, '3020')
        self.assertEqual(len(plate['top_studs']), 8)
        self.assertIn([3, 1, 0], plate['top_studs'])

    @mcp_scenario
    async def test_a_step_is_drawn_without_being_built(self, call, session, ldraw):
        model = (await call('create_model', inventory={'3020': 1, '3024': 2}))['model_id']
        await seed_first(call, model_id=model, expected_revision=0, part_id='3020')
        ref = {'model_id': model, 'expected_revision': 1}
        parts = [{'ref': 'good', 'part_id': '3024', 'on': {'instance_id': None, 'stud': [0, 0]}}]
        anchor = (await call('inspect_model', model_id=model))['pieces'][0]['instance_id']
        parts[0]['on']['instance_id'] = anchor
        inside = {'ref': 'bad', 'part_id': '3024', 'position_ldu': [0, 0, 0]}
        result = await session.call_tool('preview_changes', {**ref, 'parts': [*parts, inside]})
        self.assertFalse(result.isError, result)
        self.assertEqual([block.type for block in result.content], ['text', 'image'])
        info = json.loads(result.content[0].text)
        self.assertFalse(info['valid'])
        self.assertEqual([(row['ref'], 'refused' in row) for row in info['labels']],
                         [('bad', True), ('good', False)])
        self.assertEqual(len((await call('inspect_model', model_id=model))['pieces']), 1)
        short = (await call('inspect_model', model_id=model, compact=True))['pieces'][0]
        self.assertNotIn('contacts', short)
        self.assertNotIn('rotation_ldraw', short)
        await call('preview_changes', expect_error='Give exactly one of parts', **ref)


class CompactPieceTest(unittest.TestCase):
    def test_a_tilted_piece_keeps_its_matrix(self):
        row = {'instance_id': 'a', 'part_id': '3024', 'color': 4, 'position_ldu': (0, 0, 0),
               'quarter_turns': None, 'rotation_ldraw': (0,) * 9, 'contacts': ['b']}
        self.assertIn('rotation_ldraw', compact_piece(row))
        self.assertNotIn('contacts', compact_piece(row))
