"""Opt-in model-specific mould geometry, physical stock and persistence."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.part_transform import PartReplacement
from lego_engine.rebrickable_catalog import import_catalog
from lego_engine.visual_feedback import select_scene
from test_set_inventory import FixtureMixin
from mcp_test_support import seed_first


SOURCE = 'rebrickable:67688'
SECOND = 'rebrickable:second-mold'


def stock(part, quantity=1, color=4):
    return {'part_id': part, 'quantity': quantity, 'color': color}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MoldInventoryTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(parts=[
            ('67688','Plate Special 2 x 2 with Wheel Holder with Widened Center Pin',1,'Plastic'),
            ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('21445','Plate Special 1 x 2 with Wheel Holder, Single Slit',1,'Plastic'),
            ('second-mold','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('conflict','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('chain','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('exact','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
            ('small-mold','Plate 1 x 1',1,'Plastic'),
            ('3024','Plate 1 x 1',1,'Plastic'),
            ('64872','Technic Steering Arm 5.5 x 2 with Towball Socket Rounded, Chamfered [Reinforced]',1,'Plastic'),
            ('65452','Technic Steering Ball Joint Large Open with C-Shape Pivot Frame [Reinforced]',1,'Plastic'),
        ], elements=[('100','exact',1,'3004')], inventory_parts=[(2,'67688',1,1,'False')], inventory_minifigs=[], inventory_sets=[],
            part_relationships=[('M','67688','4488'),('M','4488','second-mold'),
                ('M','conflict','4488'),('M','conflict','21445'),('M','chain','second-mold'),
                ('M','exact','4488'),('M','small-mold','3024')])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), self.root/'cache'))

    def create(self, rows, **kwargs):
        return self.e.create_model(color_inventory=rows, allow_mold_references=True,
                                   catalog_database=self.database, **kwargs)['model_id']

    def test_reviewed_previous_mould_under_another_name(self):
        rows = [dict(source='rebrickable',id='64872',color=72,quantity=8)]
        self.assertFalse(resolve_inventory(self.e,rows,allow_mold_references=False)['complete'])
        result = resolve_inventory(self.e,rows,database=self.database)
        reference = result['rows'][0]['mechanical_reference']
        self.assertEqual((reference['method'],reference['ldraw_id']),('reviewed_previous_mold','57515'))
        self.create(result['color_inventory'])

    def test_reinforced_ball_joint_uses_the_earlier_mould(self):
        rows = [dict(source='rebrickable',id='65452',color=71,quantity=1)]
        result = resolve_inventory(self.e,rows,database=self.database)
        self.assertEqual(result['rows'][0]['mechanical_reference']['ldraw_id'],'92910')

    def test_explicit_opt_in_and_conservative_candidates(self):
        rows = [dict(source='rebrickable',id='67688',color=4,quantity=2)]
        exact = resolve_inventory(self.e, rows,allow_mold_references=False)
        self.assertFalse(exact['complete'])
        result = resolve_inventory(self.e, rows, allow_mold_references=True, database=self.database)
        self.assertTrue(result['complete'])
        self.assertTrue(result['allow_mold_references'])
        self.assertEqual(result['rows'][0]['status'],'resolved_approximate')
        self.assertEqual(result['color_inventory'],[stock(SOURCE,2)])
        with self.assertRaisesRegex(ValueError,'Unsupported parts'):
            self.e.create_model(color_inventory=result['color_inventory'],allow_mold_references=False)
        for bad in ('conflict','chain','exact','unknown'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'Unsupported parts'):
                self.create([stock('rebrickable:'+bad)])
        with self.assertRaisesRegex(ValueError,'Duplicate canonical'):
            self.create([stock(SOURCE),stock(SOURCE)])
        with self.assertRaisesRegex(ValueError,'finite color_inventory'):
            self.e.create_model(allow_mold_references=True)
        invalid = resolve_inventory(self.e,[{**rows[0],'color':16}],allow_mold_references=True,database=self.database)
        self.assertFalse(invalid['complete'])
        self.assertIsNone(invalid['color_inventory'])

    def test_stock_geometry_replacement_persistence_and_export(self):
        e = self.e
        model = self.create([stock('3031',color=7), stock(SOURCE), stock(SECOND), stock('4488',0)],owner='alice')
        def inventory():
            return {r['part_id']:r['remaining'] for r in e.model_details(model,owner='alice')['inventory']}
        rows = e.list_parts(model,query='67688',owner='alice')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['part_id'],SOURCE)
        self.assertEqual(rows[0]['ldraw_id'],'4488')
        self.assertTrue(rows[0]['geometry_approximate'])
        anchor = e.seed_part(model,0,'3031',7,owner='alice')['instance_id']
        options = e.find_placements(model,1,SOURCE,4,anchor_id=anchor,owner='alice')
        self.assertTrue(options['candidates'],options)
        self.assertEqual(options['validation_basis'],'related_geometry_for_approximate_parts')
        candidate = options['candidates'][0]
        preview = e.placement_preview_snapshot(model,1,[candidate['placement_id']],owner='alice')
        self.assertEqual(preview[1][0]['pieces'][0]['ldraw_id'],'4488')
        instance = e.add_part(model,1,candidate['placement_id'],owner='alice')['instance_id']
        self.assertEqual(inventory()[SOURCE],0)
        self.assertEqual(inventory()[SECOND],1)
        self.assertEqual(inventory()['4488'],0)
        shortage = e.find_placements(model,2,SOURCE,4,owner='alice')
        self.assertEqual(shortage['diagnostic'],'insufficient_inventory')
        inspected = e.inspect_model(model,owner='alice',include_geometry=True)
        self.assertEqual(inspected['pieces'][1]['part_id'],SOURCE)
        self.assertEqual(inspected['pieces'][1]['ldraw_id'],'4488')
        mesh, meta, *_ = select_scene(e,inspected,highlight_ids=[instance],show_connectors=True)
        self.assertTrue(meta['geometry_approximate'])
        self.assertTrue(meta['connector_markers'])
        # Same geometry must not share physical inventory. Replace, restore and undo.
        changed = e.replace_parts(model,2,[PartReplacement(instance_id=instance,part_id=SECOND)],owner='alice')
        self.assertTrue(changed['applied'],changed)
        self.assertEqual(inventory()[SECOND],0)
        self.assertEqual(inventory()[SOURCE],1)
        snapshot = json.loads(json.dumps(e._snapshot(e._model(model,owner='alice'))))
        self.database.unlink()
        e.models[model] = e._restore('alice',3,snapshot)
        export = e.export_model(model,3,owner='alice')
        self.assertIn('0 !LEGO_ENGINE MOLD_REFERENCE rebrickable:second-mold 4488 APPROXIMATE',export['mpd'])
        self.assertIn('4488.dat',export['mpd'])
        self.assertTrue(export['geometry_approximate'])
        self.assertEqual(export['bom'][1]['part_id'],SECOND)
        self.assertEqual(export['bom'][1]['mechanical_reference']['source_id'],'second-mold')
        clone = e.duplicate_model(model,3,owner='alice')['model_id']
        self.assertEqual(e.export_model(clone,0,owner='alice')['bom'],export['bom'])
        self.assertEqual(e.undo(model,3,owner='alice')['undone'],'replacement')
        self.assertEqual(inventory()[SOURCE],0)
        self.assertEqual(inventory()[SECOND],1)
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            e.inspect_model(model,owner='bob')
        ordinary = e.create_model(color_inventory=[stock('4488')])['model_id']
        with self.assertRaisesRegex(ValueError,'unsupported'):
            e.seed_part(ordinary,0,SOURCE,4)

    def test_symmetric_mount_and_diagnostics_use_reference(self):
        e = self.e
        physical = 'rebrickable:small-mold'
        model = self.create([stock('3020',color=7),stock(physical,2)])
        anchor = e.seed_part(model,0,'3020',7)['instance_id']
        pair = e.find_symmetric_placements(model,1,physical,anchor,color=4)
        self.assertTrue(pair['candidates'],pair)
        self.assertTrue(pair['geometry_approximate'])
        candidate = pair['candidates'][0]
        pose = candidate['placements'][0]
        diagnostic = e.diagnose_placement(model,1,physical,color=4,
            position_ldu=pose['position_ldu'],rotation_ldraw=pose['rotation_ldraw'],anchor_id=anchor)
        self.assertTrue(diagnostic['valid'],diagnostic)
        self.assertTrue(diagnostic['geometry_approximate'])
        placed = e.add_placement_pair(model,1,candidate['pair_id'])
        self.assertEqual(len(placed['instance_ids']),2)
        self.assertEqual(e.list_parts(model,query='small-mold')[0]['quantity_remaining'],0)
        self.assertEqual(e.export_model(model,2)['bom'][1]['quantity'],2)

    def test_mcp_roundtrip(self):
        async def run():
            env = dict(os.environ,REBRICKABLE_CATALOG_PATH=str(self.database))
            params = StdioServerParameters(command=sys.executable,args=['-m','lego_engine.mcp_server','--ldraw',os.environ['LDRAW_ROOT'],'--cache',str(self.root/'mcp-cache')],env=env)
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    async def call(name,args):
                        result = await session.call_tool(name,args)
                        self.assertFalse(result.isError,result)
                        return result.structuredContent
                    resolution=await call('resolve_inventory',{'rows':[{'source':'rebrickable','id':'67688',
                        'color':4,'quantity':1}], 'allow_mold_references':True})
                    self.assertTrue(resolution['complete'],resolution)
                    created=await call('create_model',{'color_inventory':resolution['color_inventory'],
                        'allow_mold_references':resolution['allow_mold_references']})
                    model=created['model_id']
                    seed=await call('build_step',{'model_id':model,'expected_revision':0,'dry_run':False,
                        'parts':[{'ref':'seed','part_id':SOURCE,'color':4}]})
                    self.assertTrue(seed['parts'][0]['geometry_approximate'])
                    self.assertTrue(seed['model_uses_mold_references'])
                    image = await session.call_tool('preview_part',{'model_id':model,'part_id':SOURCE,
                        'color':4,'quarter_turns':[0]})
                    self.assertFalse(image.isError,image)
                    info = json.loads(image.content[0].text)
                    self.assertTrue(info['geometry_approximate'])
                    self.assertEqual(info['part_id'],SOURCE)
                    self.assertEqual(info['ldraw_id'],'4488')
                    result=await call('export_model',{'model_id':model,'expected_revision':1})
                    self.assertEqual(result['bom'][0]['part_id'],SOURCE)
                    self.assertIn('4488.dat',result['mpd'])
        asyncio.run(run())
