"""Printed part identity remains separate from its undecorated reference."""
import json
import os
from pathlib import Path
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.rebrickable_catalog import import_catalog
from lego_engine.visual_feedback import select_scene, reference_preview_notice
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PrintInventoryTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        ids = ['print-a','print-b','multi','chain','cycle-a','cycle-b','no-evidence',
               'parent-conflict','known','other-color-known','bare','3024','3023','3020']
        self.write_fixture(
            colors=[(1,'Blue','0055BF','False'),(2,'Red','C91A09','False')],
            parts=[(i,'Plate 1 x 1',1,'Plastic') for i in ids],
            sets=[('42-1','Printed fixture',2025,1,4)],
            inventories=[(1,1,'42-1')],
            inventory_parts=[(1,'print-a',1,2,'False'),(1,'print-b',1,1,'False'),
                             (1,'3024',1,1,'False')],
            elements=[('100','print-a',1,'999999901'),('101','print-a',1,'999999902'),
                      ('102','print-b',1,'999999903'),('103','3024',1,'3024'),
                      ('104','3023',1,'3023'),('105','3020',1,'3020'),('106','3020',2,'3004'),
                      ('107','known',1,'3023'),('108','other-color-known',2,'3023'),
                      ('109','other-color-known',1,'999999904')],
            inventory_minifigs=[], inventory_sets=[],
            part_relationships=[('P','print-a','3024'),('P','print-b','3024'),
                ('P','multi','3024'),('P','multi','3023'),('P','chain','print-a'),
                ('P','cycle-a','cycle-b'),('P','cycle-b','cycle-a'),
                ('P','no-evidence','bare'),('P','parent-conflict','3020'),
                ('P','known','3024'),('P','other-color-known','3024')])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),self.root/'cache'))

    def resolve(self, **kwargs):
        return resolve_inventory(self.e,database=self.database,**kwargs)

    def test_set_stock_export_and_persistence(self):
        self.assertFalse(self.resolve(set_number='42',allow_mold_references=False)['complete'])
        r = self.resolve(set_number='42',allow_mold_references=True)
        self.assertTrue(r['complete'],r)
        rows = {x['part_id']:x for x in r['rows']}
        self.assertEqual(rows['3024']['status'],'resolved')
        for part in ('print-a','print-b'):
            evidence=rows['rebrickable:'+part]['mechanical_reference']
            self.assertEqual(evidence['method'],'rebrickable_print_parent')
            self.assertEqual(evidence['rendered_decoration'],'omitted')
            self.assertEqual(evidence['geometry_equivalence'],'not_verified')
            self.assertEqual(evidence['parent_id'],'3024')
        with self.assertRaises(ValueError):
            self.e.create_model(color_inventory=r['color_inventory'],catalog_database=self.database,allow_mold_references=False)
        model=self.e.create_model(color_inventory=r['color_inventory'],allow_mold_references=True,
                                  catalog_database=self.database)['model_id']
        self.e.seed_part(model,0,'rebrickable:print-a',1)
        options=self.e.find_placements(model,1,'rebrickable:print-b',1)
        self.assertTrue(options['candidates'],options)
        self.e.add_part(model,1,options['candidates'][0]['placement_id'])
        stock={x['part_id']:x['remaining'] for x in self.e.model_details(model)['inventory']}
        self.assertEqual(stock,{'3024':1,'rebrickable:print-a':1,'rebrickable:print-b':0})
        inspected=self.e.inspect_model(model)
        _, meta, *_=select_scene(self.e,inspected)
        for notice in (meta,reference_preview_notice(inspected['pieces'])):
            self.assertTrue(notice['geometry_approximate'])
            self.assertEqual(notice['rendered_decoration'],'omitted')
            self.assertEqual(notice['decoration_omitted_count'],2)
        snapshot=json.loads(json.dumps(self.e._snapshot(self.e._model(model))))
        self.database.unlink()
        self.e.models[model]=self.e._restore(None,2,snapshot)
        export=self.e.export_model(model,2)
        self.assertTrue(export['geometry_approximate'])
        self.assertIn('PRINT_REFERENCE rebrickable:print-a 3024 APPROXIMATE DECORATION_OMITTED',export['mpd'])
        self.assertEqual({x['part_id'] for x in export['bom']},{'rebrickable:print-a','rebrickable:print-b'})
        self.assertEqual(export['mpd'].count('3024.dat'),2)

    def test_element_and_manual_import(self):
        for row in (dict(source='element',id='100',quantity=2),
                    dict(source='rebrickable',id='print-b',color=1,quantity=2)):
            with self.subTest(row=row):
                r=self.resolve(rows=[row],allow_mold_references=True)
                self.assertTrue(r['complete'],r)
                self.assertEqual(r['rows'][0]['status'],'resolved_approximate')
                self.assertEqual(r['color_inventory'][0]['quantity'],2)

    def test_conflicts_exact_and_chains_not_substituted(self):
        for identifier in ('multi','chain','cycle-a','cycle-b','no-evidence','parent-conflict','other-color-known'):
            with self.subTest(identifier=identifier):
                r=self.resolve(rows=[dict(source='rebrickable',id=identifier,color=1,quantity=1)],
                               allow_mold_references=True)
                self.assertFalse(r['complete'],r)
                with self.assertRaises(ValueError):
                    self.e.create_model(color_inventory=[dict(part_id='rebrickable:'+identifier,color=1,quantity=1)],
                        allow_mold_references=True,catalog_database=self.database)
        exact=self.resolve(rows=[dict(source='element',id='107',quantity=1)],allow_mold_references=True)
        self.assertEqual(exact['rows'][0]['status'],'resolved')
        strict=self.resolve(rows=[dict(source='element',id='107',quantity=1)],allow_mold_references=False)
        self.assertEqual(exact['color_inventory'],strict['color_inventory'])
        self.assertEqual(exact['color_inventory'][0]['part_id'],self.e.mechanics.canonical_part_id('3023'))
        with self.assertRaises(ValueError):
            self.e.create_model(color_inventory=[dict(part_id='rebrickable:known',color=1,quantity=1)],
                allow_mold_references=True,catalog_database=self.database)
