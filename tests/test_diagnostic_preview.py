"""Visual diagnostics use the original exact-pose evidence and do not mutate."""
from base64 import b64decode
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from lego_engine.diagnostic_preview import render_diagnosis, _scene, CANDIDATE, UNCERTAIN
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.preview import HEADER, VERTEX, PreviewUnavailable
from lego_engine.thumbnail import rasterize
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first
from test_thumbnail import read_png


class DiagnosticXRayTest(unittest.TestCase):
    def test_occluded_candidate_is_visible_only_in_xray_mode(self):
        triangles = np.array([[[1,1,2],[9,1,2],[1,9,2]],
                              [[1,1,0],[9,1,0],[1,9,0]]], dtype=np.float32)
        colors = np.array([[230,40,40],[35,155,245]], dtype=np.uint8)
        alpha = np.array([255,145], dtype=np.uint8)
        normal = rasterize(triangles,colors,12,12,alpha=alpha)
        xray = rasterize(triangles,colors,12,12,alpha=alpha,xray_translucent=True)
        np.testing.assert_array_equal(normal[2,2],colors[0])
        self.assertGreater(xray[2,2,2],normal[2,2,2])
        self.assertGreater(xray[2,2,0],colors[1,0])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DiagnosticPreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_snapshot_and_approximate_style(self):
        e = Engine(self.mechanics)
        m = e.create_model(allowed_parts=['3020','3024'])['model_id']
        anchor = e.seed_part(m,0,'3020')['instance_id']
        e.find_placements(m,1,'3024')
        before = e.inspect_model(m)
        candidates = dict(e._model(m,1).candidates)
        args = dict(position_ldu=(-10,0,-10), diagnostic_blocker_budget=8)
        get = self.mechanics.solids.get
        name = self.mechanics.info('3024').name
        with patch.object(self.mechanics.solids,'get',side_effect=lambda n:None if n==name else get(n)):
            diagnosis, base, part = e.placement_diagnosis_snapshot(m,1,'3024',**args)
        self.assertIn('collision_unknown', diagnosis['reasons'])
        info, images = render_diagnosis(e,base,diagnosis,part,['top'])
        self.assertEqual(info['tiles'][0]['labels'][1]['kind'],'approximate_or_unknown_geometry')
        self.assertEqual(info['tiles'][0]['highlighted_instance_ids'],[anchor])
        self.assertTrue(images['top'].startswith(b'\x89PNG'))
        scene = _scene(e,base,{**diagnosis,'ldraw_id':part,'instance_id':'diagnostic-candidate'},diagnosis)
        colors = np.frombuffer(scene[0],dtype=VERTEX,offset=HEADER.size)['color']
        self.assertTrue(np.any(np.all(colors==CANDIDATE,axis=1)))
        self.assertTrue(np.any(np.all(colors==UNCERTAIN,axis=1)))
        self.assertEqual(e.inspect_model(m),before)
        self.assertEqual(e._model(m,1).candidates,candidates)
        with self.assertRaises(ValueError):
            e.placement_diagnosis_snapshot(m,0,'3024',**args)
        with self.assertRaises(PreviewUnavailable):
            render_diagnosis(e,base,diagnosis,None,['top'])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DiagnosticPreviewMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_rejection_occupied_connector_alternatives_and_error(self, call, session, ldraw):
        m = (await call('create_model',inventory={'3020':1,'3024':3}))['model_id']
        a = (await seed_first(call, model_id=m,expected_revision=0,part_id='3020'))['instance_id']
        ref = dict(model_id=m,expected_revision=1,part_id='3024')
        pos = [-10,-8,-10]
        exact = await call('diagnose_placement',**ref,position_ldu=pos)
        index = exact['evidence']['matched_connections'][0]['existing_connector_index']
        target = (await call('inspect_model',model_id=m,include_connectors=True))['pieces'][0]
        connector = next(c for c in target['connectors'] if c['connector_id']==f'c{index+1}')
        req = [{'target_instance_id':a,'target_connector_id':connector['connector_id'],
                'target_profile_version':connector['profile_version']}]
        found = await call('find_placements',**ref,position_ldu=pos,quarter_turns=[0])
        b = (await call('add_part',model_id=m,expected_revision=1,
                        placement_id=found['candidates'][0]['placement_id']))['instance_id']
        ref['expected_revision'] = 2
        before = await call('inspect_model',model_id=m)
        args = dict(**ref,position_ldu=pos,diagnostic_blocker_budget=8,suggestion_radius_ldu=40)
        plain = await call('diagnose_placement',**args)
        result = await session.call_tool('diagnose_placement',{**args,'views':['top','isometric']})
        self.assertFalse(result.isError,result)
        meta = json.loads(result.content[0].text)
        self.assertEqual(meta['diagnosis'],plain)
        self.assertFalse(plain['valid'])
        self.assertEqual(meta['image_count'],2)
        self.assertIn(b,meta['tiles'][0]['highlighted_instance_ids'])
        self.assertTrue(any(x['kind']=='solid_overlap_blocker' for x in meta['tiles'][0]['labels']))
        self.assertGreater(len(meta['tiles']),1)
        self.assertTrue(all(t['valid'] for t in meta['tiles'][1:]))
        self.assertIn('shared_frame_scene_bounds',meta)
        for block, dims in zip(result.content[1:],meta['images']):
            self.assertEqual(block.mimeType,'image/png')
            rgb = read_png(b64decode(block.data))
            self.assertEqual(rgb.shape[:2],(dims['height'],dims['width']))
        occupied = await session.call_tool('diagnose_placement',{
            **args,'views':['isometric'],'connector_requirements':req,'max_alternatives':0})
        self.assertFalse(occupied.isError,occupied)
        labels = json.loads(occupied.content[0].text)['tiles'][0]['labels']
        self.assertTrue(any(x['kind']=='connector_observation' and x['evidence']['occupancy']=='occupied'
                            for x in labels))
        valid = await session.call_tool('diagnose_placement',{
            **ref,'views':['isometric'],'position_ldu':plain['suggestions'][0]['position_ldu'],
            'rotation_ldraw':plain['suggestions'][0]['rotation_ldraw']})
        self.assertFalse(valid.isError, valid)
        validmeta = json.loads(valid.content[0].text)
        self.assertTrue(validmeta['diagnosis']['valid'])
        self.assertTrue(any(x['kind']=='matched_connection' for x in validmeta['tiles'][0]['labels']))
        unknown = await session.call_tool('diagnose_placement',{
            **args,'views':['isometric'],'part_id':'no-such-part'})
        self.assertFalse(unknown.isError,unknown)
        failed = json.loads(unknown.content[0].text)
        self.assertFalse(failed['preview_available'])
        self.assertEqual(failed['image_count'],0)
        self.assertTrue(failed['preview_error'])
        self.assertIn('diagnosis',failed)
        self.assertEqual(await call('inspect_model',model_id=m),before)
