"""Mounting a draft with on: a sideways section on side studs, or on studs."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.submodel_mount import preview_rows
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelMountTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.engine = e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(temporary.name)))
        self.model = e.create_model()['model_id']
        built = e.build_step(self.model, 0, [{'ref': 'a', 'part_id': '87087', 'color': 4}], dry_run=False)
        self.anchor = built['parts'][0]['instance_id']
        self.draft = e.create_submodel(self.model, 1)['model_id']
        built = e.build_step(self.draft, 0, [
            {'ref': 'base', 'part_id': '3024', 'color': 15},
            {'ref': 'top', 'part_id': '98138', 'color': 14, 'on': {'ref': 'base'}}], dry_run=False)
        self.base, self.top = (row['instance_id'] for row in built['parts'])

    def request(self, **on):
        return {'submodel_id': self.draft, 'submodel_revision': 1,
                'on': {'instance_id': self.anchor, 'own_instance_id': self.base, **on}}

    def test_on_a_side_stud(self):
        e = self.engine
        tried = e.build_step(self.model, 1, submodel=self.request(connector='c3'))
        self.assertTrue(tried['valid'], tried)
        self.assertEqual((tried['applied'], tried['seat']['own_connector'], tried['seat']['angle_deg']),
                         (False, 'c1', 0))
        self.assertEqual(len(e.inspect_model(self.model)['pieces']), 1)
        done = e.build_step(self.model, 1, submodel=self.request(connector='c3'), dry_run=False)
        self.assertEqual((done['applied'], done['revision'], len(done['instance_ids'])), (True, 2, 2))
        pieces = e.inspect_model(self.model)['pieces']
        # The draft lies on its side: each layer further out from the side stud.
        self.assertEqual([p['position_ldu'] for p in pieces[1:]], [(0, 10, -18), (0, 10, -26)])
        self.assertTrue(all(p['submodel_id'] == done['submodel_id'] for p in pieces[1:]))

    def test_on_a_stud_and_refusals(self):
        e = self.engine
        done = e.build_step(self.model, 1, submodel=self.request(stud=[0, 0]), dry_run=False)
        self.assertTrue(done['applied'], done)
        refused = e.build_step(self.model, 2, submodel=self.request(stud=[0, 0]))
        self.assertEqual((refused['valid'], refused['diagnostic']['reason']), (False, 'collision'))
        base, rows, result = preview_rows(e, self.model, 2, self.request(stud=[0, 0]))
        self.assertEqual([row.get('refused') for row in rows], ['collision', 'collision'])
        self.assertFalse(result['valid'])
        wrong = e.build_step(self.model, 2, submodel=self.request(connector='c9'))
        self.assertEqual(wrong['diagnostic']['reason'], 'no_such_seat')
        with self.assertRaisesRegex(ValueError, 'exactly one of parts'):
            e.build_step(self.model, 2)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelMountMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_pictured_then_mounted(self, call, session, ldraw):
        model = (await call('create_model'))['model_id']
        await seed_first(call, model_id=model, expected_revision=0, part_id='87087')
        anchor = (await call('inspect_model', model_id=model))['pieces'][0]['instance_id']
        draft = (await call('create_submodel', model_id=model, expected_revision=1))['model_id']
        await seed_first(call, model_id=draft, expected_revision=0, part_id='3024')
        base = (await call('inspect_model', model_id=draft))['pieces'][0]['instance_id']
        mount = {'submodel_id': draft, 'submodel_revision': 1,
                 'on': {'instance_id': anchor, 'own_instance_id': base, 'connector': 'c3'}}
        ref = {'model_id': model, 'expected_revision': 1}
        picture = await session.call_tool('preview_changes', {**ref, 'mount': mount})
        self.assertEqual([block.type for block in picture.content], ['text', 'image'])
        self.assertTrue(json.loads(picture.content[0].text)['valid'])
        done = await call('build_step', **ref, submodel=mount, dry_run=False)
        self.assertEqual((done['applied'], done['piece_count']), (True, 1))
