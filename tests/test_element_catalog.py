"""Regression for source-specific offline LEGO element resolution."""
import asyncio
import os
import sys
from pathlib import Path
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.rebrickable_catalog import import_catalog
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ElementCatalogTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(0,'Black','05131D','False'),(41,'Trans-Light Blue','AEEFEC','True'),
                    (1062,'Vibrant Yellow','EBD800','False'),(1000,'Imaginary','ABCDEF','False'),
                    (4,'Red','C91A09','False')],
            parts=[('alpha','Plate',1,'Plastic'),('beta','Plate',1,'Plastic'),
                   ('67688','Plate Special 2 x 2 with Wheel Holder with Widened Center Pin',1,'Plastic'),
                   ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic')],
            elements=[('100','alpha',0,'3023'),('101','alpha',41,'3023'),
                      ('102','alpha',1062,'3023'),('103','alpha',1000,'3023'),
                      ('104','alpha',0,''),('105','alpha',0,'3023'),('105','beta',0,'3020'),
                      ('106','beta',0,'999999999'),('107','67688',4,''),
                      ('108','alpha',4,'3020')],
            inventory_parts=[(2,'alpha',0,1,'False')], inventory_minifigs=[], inventory_sets=[],
            part_relationships=[('M','67688','4488')])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), self.root/'cache'))

    def resolve(self, *ids, **kwargs):
        return resolve_inventory(self.e,[dict(source='element',id=i,quantity=2) for i in ids],
                                 database=self.database,**kwargs)

    def test_csv_element_and_color_mapping(self):
        result = self.resolve('100','101','102')
        self.assertTrue(result['complete'],result)
        self.assertEqual(result['element_catalog_status'],'available')
        self.assertEqual([x['color'] for x in result['color_inventory']],[0,43,368])
        self.assertTrue(all(x['part_id']==self.e.mechanics.canonical_part_id('3023') for x in result['color_inventory']))
        self.assertEqual(result['rows'][2]['element_evidence']['color_id'],1062)
        related = self.resolve('104')
        self.assertTrue(related['complete'],related)
        self.assertEqual(related['rows'][0]['element_evidence']['related_design_ids'],['3023'])

    def test_fail_closed_and_curated_fallback(self):
        result = self.resolve('100','103','105','106','not-found',allow_mold_references=False,allow_partial_inventory=False)
        self.assertEqual([r['status'] for r in result['rows']],
                         ['resolved','unmapped_element_color','ambiguous_id','unresolved_element_part','unknown_id'])
        self.assertIsNone(result['color_inventory'])
        conflict = resolve_inventory(self.e,[dict(source='element',id='100',quantity=1,color=4)],
                                     database=self.database,allow_mold_references=True)
        self.assertEqual(conflict['rows'][0]['status'],'color_conflict')
        fallback = self.resolve('302301')
        self.assertTrue(fallback['complete'],fallback)
        offline = resolve_inventory(self.e,[dict(source='element',id='302301',quantity=1)],
                                    database=self.root/'missing.sqlite3')
        self.assertTrue(offline['complete'],offline)
        self.assertEqual(offline['element_catalog_status'],'unavailable')

    def test_element_mold_requires_opt_in(self):
        self.assertFalse(self.resolve('107',allow_mold_references=False)['complete'])
        result = self.resolve('107',allow_mold_references=True)
        self.assertTrue(result['complete'],result)
        self.assertEqual(result['rows'][0]['status'],'resolved_approximate')
        self.assertEqual(result['color_inventory'],[dict(part_id='rebrickable:67688',color=4,quantity=2)])
        self.e.create_model(color_inventory=result['color_inventory'], allow_mold_references=True,
                            catalog_database=self.database)

    def test_mcp_finite_inventory(self):
        async def run():
            params = StdioServerParameters(command=sys.executable,
                args=['-m','lego_engine.mcp_server','--ldraw',os.environ['LDRAW_ROOT'],
                      '--cache',str(self.root/'mcp-cache')],
                env=dict(os.environ,REBRICKABLE_CATALOG_PATH=str(self.database)))
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    result = await session.call_tool('resolve_inventory',
                        {'rows':[dict(source='element',id='101',quantity=2)]})
                    self.assertFalse(result.isError,result)
                    stock = result.structuredContent
                    self.assertTrue(stock['complete'],stock)
                    self.assertEqual(stock['color_inventory'],[dict(part_id=self.e.mechanics.canonical_part_id('3023'),color=43,quantity=2)])
                    created = await session.call_tool('create_model',{'color_inventory':stock['color_inventory']})
                    self.assertFalse(created.isError,created)
        asyncio.run(run())
