"""Visual selection, transparent previews and validated transform alternatives."""
import asyncio
from base64 import b64decode
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from lego_engine.thumbnail import rasterize
from test_thumbnail import read_png


class VisualPixelsTest(unittest.TestCase):
    def test_translucent_nearest_surface_and_depth(self):
        triangle = [[5,5,0],[35,5,0],[5,35,0]]
        front = np.array(triangle,dtype=float); front[:,2]=2
        back = np.array(triangle,dtype=float); back[:,2]=-2
        colors=np.array([[200,0,0],[0,0,200]],dtype=np.uint8)
        alpha=np.array([128,255],dtype=np.uint8)
        pixels=rasterize(np.stack([front,back]),colors,40,40,alpha=alpha)
        np.testing.assert_array_equal(pixels[10,10],[100,0,100])
        np.testing.assert_array_equal(pixels,rasterize(np.stack([back,front]),colors[::-1],40,40,alpha=alpha[::-1]))
        pixels=rasterize(np.stack([back,front]),colors,40,40,alpha=alpha)
        np.testing.assert_array_equal(pixels[10,10],[0,0,200])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class VisualMcpTest(unittest.TestCase):
    def test_visual_feedback_over_mcp(self):
        asyncio.run(self.exercise())

    async def exercise(self):
        with TemporaryDirectory() as cache:
            params=StdioServerParameters(command=sys.executable,args=['-m','lego_engine.mcp_server',
                '--ldraw',str(Path(os.environ['LDRAW_ROOT']).resolve()),'--cache',cache],
                env={'PYTHONPATH':os.environ['PYTHONPATH']})
            async with stdio_client(params) as (read,write), ClientSession(read,write) as session:
                await session.initialize()
                async def call(name, error=None, **args):
                    result=await session.call_tool(name,args)
                    if error:
                        self.assertTrue(result.isError,result.content)
                        self.assertIn(error,result.content[0].text)
                        return
                    self.assertFalse(result.isError,result.content)
                    return result.structuredContent if result.structuredContent is not None else result.content
                slope=await call('preview_part',part_id='52501',quarter_turns=[0],views=['bottom'],
                                 show_connectors=True)
                connectors=json.loads(slope[0].text)['connectors_local_ldu']
                self.assertEqual({tuple(c['position_ldu']) for c in connectors if c['kind']=='anti_stud'},
                                 {(0,24,z) for z in (-30,-10,10,30)})
                matrix=[1,0,0,0,0,-1,0,1,0]
                part_preview=await call('preview_part',part_id='3024',rotations_ldraw=[matrix],
                                        views=['top'],show_connectors=True)
                orientation=json.loads(part_preview[0].text)['orientations'][0]
                self.assertEqual(orientation['rotation_ldraw'],matrix)
                self.assertIsNone(orientation['quarter_turns'])
                self.assertEqual(orientation['number'],1)
                ref={'model_id':(await call('create_model',allowed_parts=['3020','3024']))['model_id']}
                seed=await call('seed_part',**ref,expected_revision=0,part_id='3020',include_change_summary=True)
                anchor=seed['instance_id']
                self.assertEqual(seed['change_summary']['added'][0]['instance_id'],anchor)
                await call('set_model_frame',**ref,expected_revision=1,forward='-z',up='-y',right='+x')
                options=await call('find_placements',**ref,expected_revision=2,part_id='3024',color=36,
                                   position_ldu=[10,-8,10],quarter_turns=[0])
                pose=options['candidates'][0]
                candidate=await call('preview_placements',**ref,expected_revision=2,
                   placement_ids=[pose['placement_id']],views=['top','front'],
                   selection={'hide_instance_ids':[anchor],'show_connectors':True})
                metadata=json.loads(candidate[0].text)
                self.assertEqual(len(candidate),3)
                self.assertEqual(metadata['candidates'][0]['visual_selection']['visible_count'],1)
                self.assertTrue(metadata['candidates'][0]['visual_selection']['connector_markers'])
                added=await call('add_part',**ref,expected_revision=2,placement_id=pose['placement_id'],
                                 include_change_summary=True)
                part=added['instance_id']
                self.assertEqual(added['change_summary']['added'][0]['position_ldu'],[10,-8,10])
                args={**ref,'expected_revision':3}
                before=await call('inspect_model',**args)
                selection={'highlight_recent':1,'hide_instance_ids':[anchor],'show_connectors':True}
                image=await call('preview_model',**args,views=['top','front'],selection=selection)
                meta=json.loads(image[0].text)
                self.assertEqual(meta['labels'],[{'number':1,'instance_id':part,'part_id':'3024','color':36}])
                self.assertEqual(meta['visible_count'],1)
                self.assertTrue(meta['connector_markers'])
                for entry in image[1:]:
                    pixels=read_png(b64decode(entry.data))
                    self.assertLessEqual(pixels.shape[0],400)
                    self.assertLessEqual(pixels.shape[1],640)
                    self.assertTrue(np.any(np.all(pixels==[20,245,230],axis=2)))
                    self.assertTrue(np.any(np.all(pixels==[35,47,56],axis=2)))
                large=await call('preview_model',**args,view='front',large=True)
                pixels=read_png(b64decode(large[1].data))
                width=json.loads(large[0].text)['images'][0]['width']
                self.assertEqual(pixels.shape[1],width)
                # Cut to the model: far more pixels per stud than the ordinary picture.
                self.assertGreater(width,640)
                self.assertLessEqual(max(pixels.shape[:2]),1200)
                scoped=await call('inspect_model',**args,instance_ids=[part],limit=1,include_geometry=True)
                self.assertEqual(scoped['selection']['total_matches'],1)
                self.assertEqual(scoped['pieces'][0]['instance_id'],part)
                region=await call('inspect_model',**args,bounds_ldu=[[100,100,100],[120,120,120]])
                self.assertEqual(region['selection']['total_matches'],0)
                bad=await call('diagnose_placement',**args,part_id='3024',position_ldu=[10,-8,10])
                self.assertIn('collision',bad['reasons'])
                transforms=[[{'instance_id':part,'translate_frame_ldu':[-20,0,0]}],
                            [{'instance_id':part,'translate_frame_ldu':[0,30,0]}]]
                response=await call('preview_transforms',**args,alternatives=transforms,views=['top'])
                meta=json.loads(response[0].text)
                self.assertEqual([a['rendered'] for a in meta['alternatives']],[True,False])
                dry=await call('transform_parts',**args,changes=transforms[0],dry_run=True)
                self.assertEqual(meta['alternatives'][0]['changes'],dry['changes'])
                self.assertEqual(len(response),2)
                self.assertEqual(await call('inspect_model',**args),before)
                await call('preview_model',**args,selection={'hide_instance_ids':['unknown']},error='Unknown visual instance')
                await call('preview_model',**ref,expected_revision=2,selection=selection,error='Stale revision')
                committed=await call('transform_parts',**args,changes=transforms[0])
                self.assertEqual(committed['changes'][0]['position_ldu'],dry['changes'][0]['position_ldu'])
