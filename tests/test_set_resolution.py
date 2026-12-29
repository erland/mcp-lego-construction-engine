"""Finite stock from local sets, shared element identity, and MCP compatibility."""
import asyncio
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from lego_engine.coverage import analyze_coverage
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.part_references import csv_part_candidates, REVIEWED_REBRICKABLE
from lego_engine.rebrickable_catalog import import_catalog
from lego_engine.set_inventory import fetch_set_inventory
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SetResolutionTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(1,'Blue','0055BF','False'),(2,'Red','C91A09','False'),
                    (3,'Imaginary','ABCDEF','False'),(4,'White','FFFFFF','False')],
            parts=[('alpha','Plate',1,'Plastic'),('beta','Plate',1,'Plastic'),
                   ('67688','Plate Special 2 x 2 with Wheel Holder with Widened Center Pin',1,'Plastic'),
                   ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic'),
                   ('3005','Brick 1 x 1',1,'Plastic'),
                   ('3070b','Tile 1 x 1 with Groove',1,'Plastic')],
            sets=[('42-1','Root',2025,1,10),('43-1','Child',2025,1,1),
                  ('44-1','Mold',2025,1,1),('45-1','Unmapped',2025,1,1),('46-1','Ambiguous',2025,1,1),('47-1','Mixed',2025,1,6),('48-1','Tile',2025,1,2)],
            inventories=[(1,1,'42-1'),(2,2,'42-1'),(3,1,'43-1'),(4,1,'fig-1'),
                         (5,1,'44-1'),(6,1,'45-1'),(7,1,'46-1'),(8,1,'47-1'),(9,1,'48-1')],
            inventory_parts=[(1,'alpha',1,99,'False'),(2,'alpha',1,2,'False'),
                             (2,'alpha',1,1,'True'),(2,'alpha',2,3,'False'),
                             (3,'alpha',2,1,'False'),(4,'beta',1,1,'False'),
                             (5,'67688',2,1,'False'),(6,'alpha',3,1,'False'),(7,'alpha',4,1,'False'),(8,'alpha',1,2,'False'),(8,'67688',2,3,'False'),(8,'alpha',3,1,'False'),(9,'3070b',1,2,'False')],
            elements=[('100','alpha',1,'3023'),('101','alpha',2,'3023'),
                      ('102','beta',1,'3023'),('103','alpha',3,'3023'),('104','alpha',4,'3023'),('105','alpha',4,'3020'),
                      ('106','3005',1,'3005'),('107','3070b',1,'3070')],
            part_relationships=[('M','67688','4488'),('M','3070b','3070a'),('A','3005','3024')])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), self.root/'cache'))

    def resolve(self, set_number, **kwargs):
        return resolve_inventory(self.e,set_number=set_number,database=self.database,**kwargs)

    def test_parts_csv_and_design_numbers(self):
        listed = resolve_inventory(self.e,[dict(source='rebrickable',id='3005',color=4,quantity=2)],
                                   database=self.database)
        self.assertEqual(listed['color_inventory'],[dict(part_id='3005',color=4,quantity=2)])
        self.assertEqual(listed['rows'][0]['design_number_evidence'],'3005')
        text = 'Part,Color,Quantity,Is Spare\n3005,1,2,False\n3005,1,1,False\n3005,2,4,True\n3005,3,5,False\n'
        result = resolve_inventory(self.e,csv=text,database=self.database)
        self.assertEqual(result['color_inventory'],[dict(part_id='3005',color=1,quantity=3)])
        self.assertEqual(result['csv_summary'],{'lines':3,'quantity':8,'spare_quantity_skipped':4})
        self.assertEqual(result['inventory_summary']['omitted_quantity'],5)
        self.assertEqual(result['omitted_rows'][0]['color_name'],'Imaginary')
        self.assertNotIn('rows',result)
        spares = resolve_inventory(self.e,csv=text,include_spares=True,database=self.database)
        self.assertEqual(spares['inventory_summary']['accepted_quantity'],7)
        with self.assertRaisesRegex(ValueError,'header'):
            resolve_inventory(self.e,csv='a,b\n1,2',database=self.database)
        with self.assertRaisesRegex(ValueError,'exactly one'):
            resolve_inventory(self.e,csv=text,set_number='42',database=self.database)

    def candidates(self, part_num, *design_ids):
        raw, _, ambiguous = csv_part_candidates(self.e.mechanics,
                                                {'part_num':part_num,'related_design_ids':list(design_ids)})
        return raw, ambiguous

    def test_obsolete_design_file_does_not_rival_the_named_part(self):
        self.assertEqual(self.candidates('61409','61409'),(['61409b'],False))
        self.assertEqual(self.candidates('28974','28974'),(['28974a'],False))
        # Reviewed: design 32005 is the other link, not obsolete.
        self.assertEqual(self.candidates('32005a','32005'),(['2739a'],False))
        # Reviewed: of the soft shocks, the name states the black piston rod.
        self.assertEqual(self.candidates('89953c01','76138'),(['89953p01'],False))
        # Two current files still need a choice.
        with patch.dict(REVIEWED_REBRICKABLE):
            del REVIEWED_REBRICKABLE['89953c01']
            raw, ambiguous = self.candidates('89953c01','76138')
        self.assertTrue(ambiguous)
        self.assertIn('76138',raw)

    def test_set_keeps_its_mould_letter_which_also_serves_the_other(self):
        catalog = patch.dict(os.environ,{'REBRICKABLE_CATALOG_PATH':str(self.database)})
        catalog.start()
        self.addCleanup(catalog.stop)
        result = self.resolve('48')
        self.assertEqual(result['color_inventory'],[dict(part_id='3070b',color=1,quantity=2)])
        model = self.e.create_model(color_inventory=result['color_inventory'])['model_id']
        swap = {'requested':'3070a','used':'3070b','relation':'mould_variant'}
        built = self.e.build_step(model,0,[{'ref':'a','part_id':'3070a','color':1}])
        self.assertEqual((built['parts'][0]['part_id'],built['parts'][0]['substituted_part']),('3070b',swap))
        # Another colour or an unrelated part is not taken.
        other = self.e.build_step(model,0,[{'ref':'a','part_id':'3070a','color':4}])
        self.assertEqual(other['diagnostic']['reason'],'insufficient_inventory')
        self.assertNotIn('in_stock_instead',other['diagnostic'])
        self.e.seed_part(model,0,'3070b',1)
        found = self.e.find_placements(model,1,'3070a',1)
        self.assertEqual(found['substituted_part'],swap)
        self.assertEqual(self.e.diagnose_placement(model,1,'3070a',1,position_ldu=(0,-8,0))['substituted_part'],swap)
        # With both mounted there is nothing left to take.
        empty = self.e.create_model(color_inventory=[dict(part_id='3070b',color=1,quantity=1)])['model_id']
        self.e.seed_part(empty,0,'3070b',1)
        self.assertEqual(self.e.find_placements(empty,1,'3070a',1)['diagnostic'],'insufficient_inventory')

    def test_alternates_come_from_the_catalog_relations(self):
        with patch.dict(os.environ,{'REBRICKABLE_CATALOG_PATH':str(self.database)}):
            model = self.e.create_model(color_inventory=[dict(part_id='3005',color=1,quantity=1)])['model_id']
            refused = self.e.build_step(model,0,[{'ref':'a','part_id':'3024','color':1}])
            self.assertEqual([r['relation'] for r in refused['diagnostic']['in_stock_instead']],['alternate_part'])
            # A shared number prefix alone relates nothing.
            other = self.e.build_step(model,0,[{'ref':'a','part_id':'3004','color':1}])
            self.assertNotIn('in_stock_instead',other['diagnostic'])

    def test_a_wheel_with_tyre_names_its_parts(self):
        model = self.e.create_model(color_inventory=[dict(part_id='11208',color=0,quantity=1),
                                                     dict(part_id='11209',color=0,quantity=1)])['model_id']
        refused = self.e.build_step(model,0,[{'ref':'a','part_id':'11208c01','color':0}])
        self.assertEqual([(r['part_id'],r['relation']) for r in refused['diagnostic']['in_stock_instead']],
                         [('11208','component_of_assembly'),('11209','component_of_assembly')])

    def test_exact_stock_nested_minifig_and_aliases(self):
        result = self.resolve('42')
        self.assertTrue(result['complete'],result)
        part = self.e.mechanics.canonical_part_id('3023')
        self.assertEqual(result['color_inventory'],[dict(part_id=part,color=1,quantity=4),
                                                   dict(part_id=part,color=4,quantity=5)])
        self.assertEqual(len(result['rows']),3)
        self.assertEqual(result['set_inventory']['excluded_spare_quantity'],1)
        self.assertEqual(self.resolve('42',include_spares=True)['color_inventory'][0]['quantity'],5)
        model = self.e.create_model(color_inventory=result['color_inventory'])['model_id']
        self.assertEqual(len(self.e.inspect_model(model)['inventory']),2)
        old = fetch_set_inventory('42',database=self.database)
        self.assertEqual(sum(r['quantity'] for r in old['rows']),9)

    def test_explicit_mold_and_failure(self):
        self.assertFalse(self.resolve('44',allow_mold_references=False)['complete'])
        r = self.resolve('44',allow_mold_references=True)
        self.assertTrue(r['complete'],r)
        self.assertEqual(r['color_inventory'],[dict(part_id='rebrickable:67688',color=4,quantity=1)])
        self.e.create_model(color_inventory=r['color_inventory'],allow_mold_references=True,
                            catalog_database=self.database)
        with patch('lego_engine.mold_inventory.resolve_mold_references',return_value={
                'rebrickable:67688':{'catalog_imported_at':'other_snapshot'}}):
            changed = self.resolve('44',allow_mold_references=True)
        self.assertEqual(changed['rows'][0]['status'],'catalog_changed')
        self.assertIsNone(changed['color_inventory'])
        bad = self.resolve('45')
        self.assertEqual(bad['rows'][0]['status'],'unmapped_set_color')
        self.assertIsNone(bad['color_inventory'])
        ambiguous = self.resolve('46',allow_mold_references=True)
        self.assertEqual(ambiguous['rows'][0]['status'],'ambiguous_id')
        self.assertIsNone(ambiguous['color_inventory'])
        for kwargs in ({},{'rows':[], 'set_number':'42'},{'rows':[], 'include_spares':True}):
            with self.assertRaises(ValueError):
                resolve_inventory(self.e,database=self.database,**kwargs)

    def test_default_partial_stock_and_strict_switches(self):
        r = self.resolve('47')
        self.assertFalse(r['complete'])
        self.assertTrue(r['ready_to_create'])
        self.assertTrue(r['partial_inventory'])
        self.assertTrue(r['allow_mold_references'])
        self.assertEqual(r['inventory_summary'],dict(requested_rows=3,accepted_rows=2,
            omitted_rows=1,requested_quantity=6,accepted_quantity=5,omitted_quantity=1))
        self.assertEqual(r['omitted_rows'][0]['status'],'unmapped_set_color')
        self.assertEqual(r['omitted_rows'][0]['input']['quantity'],1)
        self.assertEqual(r['omitted_rows'][0]['color_id'],3)
        model = self.e.create_model(color_inventory=r['color_inventory'],
            catalog_database=self.database)['model_id']
        self.assertEqual(sum(x['remaining'] for x in self.e.model_details(model)['inventory']),5)
        self.e.seed_part(model,0,'rebrickable:67688',4)
        self.assertIsNone(self.resolve('47',allow_partial_inventory=False)['color_inventory'])
        exact = self.resolve('47',allow_mold_references=False)
        self.assertEqual(exact['inventory_summary']['accepted_quantity'],2)
        self.assertTrue(exact['ready_to_create'])
        strict = self.resolve('47',allow_partial_inventory=False,allow_mold_references=False)
        self.assertFalse(strict['ready_to_create'])
        self.assertIsNone(strict['color_inventory'])
        with patch('lego_engine.mold_inventory.resolve_mold_references',return_value={
                'rebrickable:67688':{'catalog_imported_at':'other_snapshot'}}):
            changed = self.resolve('47')
        self.assertFalse(changed['ready_to_create'])
        self.assertIsNone(changed['color_inventory'])

    def test_partial_manual_offline_and_empty_stock(self):
        exact = dict(source='ldraw',id='3024',color=4,quantity=2)
        missing = dict(source='rebrickable',id='not-found',color=4,quantity=3)
        r = resolve_inventory(self.e,[exact,missing],database=self.root/'absent.db')
        self.assertTrue(r['ready_to_create'])
        self.assertEqual(r['approximation_catalog_status'],'unavailable')
        self.assertEqual(r['inventory_summary']['omitted_quantity'],3)
        self.assertFalse(resolve_inventory(self.e,[missing],database=self.database)['ready_to_create'])
        self.assertFalse(resolve_inventory(self.e,[dict(exact,quantity=0),missing],
            database=self.database)['ready_to_create'])
        other = dict(source='ldraw',id='3023',color=1,quantity=1)
        duplicate = resolve_inventory(self.e,[exact,exact,other],database=self.database)
        self.assertEqual(duplicate['inventory_summary']['accepted_quantity'],1)
        self.assertEqual([x['status'] for x in duplicate['omitted_rows']],['duplicate_combination']*2)

    def test_element_coverage_uses_csv_identification(self):
        row = dict(source='element',id='101',quantity=2)
        resolved = resolve_inventory(self.e,[row],database=self.database)
        coverage = analyze_coverage(self.e.mechanics,[row],database=self.database)
        self.assertEqual(coverage['parts'][0]['part_id'],resolved['color_inventory'][0]['part_id'])
        self.assertEqual(coverage['element_catalog_status'],'available')

    def test_mcp_set_resolution_and_create(self):
        async def run():
            params = StdioServerParameters(command=sys.executable,
                args=['-m','lego_engine.mcp_server','--ldraw',os.environ['LDRAW_ROOT'],
                      '--cache',str(self.root/'mcp-cache')],
                env=dict(os.environ,REBRICKABLE_CATALOG_PATH=str(self.database)))
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    result = await session.call_tool('resolve_inventory',{'set_number':'42'})
                    self.assertFalse(result.isError,result)
                    stock = result.structuredContent
                    self.assertTrue(stock['complete'],stock)
                    created = await session.call_tool('create_model',{'color_inventory':stock['color_inventory']})
                    self.assertFalse(created.isError,created)
                    partial = await session.call_tool('resolve_inventory',{'set_number':'47'})
                    self.assertFalse(partial.isError,partial)
                    stock = partial.structuredContent
                    self.assertTrue(stock['ready_to_create'],stock)
                    self.assertFalse(stock['complete'])
                    created = await session.call_tool('create_model',{'color_inventory':stock['color_inventory']})
                    self.assertFalse(created.isError,created)
                    bad = await session.call_tool('resolve_inventory',{'set_number':'42','rows':[]})
                    self.assertTrue(bad.isError)
        asyncio.run(run())
