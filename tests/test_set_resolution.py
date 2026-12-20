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
                   ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic')],
            sets=[('42-1','Root',2025,1,10),('43-1','Child',2025,1,1),
                  ('44-1','Mold',2025,1,1),('45-1','Unmapped',2025,1,1),('46-1','Ambiguous',2025,1,1)],
            inventories=[(1,1,'42-1'),(2,2,'42-1'),(3,1,'43-1'),(4,1,'fig-1'),
                         (5,1,'44-1'),(6,1,'45-1'),(7,1,'46-1')],
            inventory_parts=[(1,'alpha',1,99,'False'),(2,'alpha',1,2,'False'),
                             (2,'alpha',1,1,'True'),(2,'alpha',2,3,'False'),
                             (3,'alpha',2,1,'False'),(4,'beta',1,1,'False'),
                             (5,'67688',2,1,'False'),(6,'alpha',3,1,'False'),(7,'alpha',4,1,'False')],
            elements=[('100','alpha',1,'3023'),('101','alpha',2,'3023'),
                      ('102','beta',1,'3023'),('103','alpha',3,'3023'),('104','alpha',4,'3023'),('105','alpha',4,'3020')],
            part_relationships=[('M','67688','4488')])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), self.root/'cache'))

    def resolve(self, set_number, **kwargs):
        return resolve_inventory(self.e,set_number=set_number,database=self.database,**kwargs)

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
        self.assertFalse(self.resolve('44')['complete'])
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
                    bad = await session.call_tool('resolve_inventory',{'set_number':'42','rows':[]})
                    self.assertTrue(bad.isError)
        asyncio.run(run())
