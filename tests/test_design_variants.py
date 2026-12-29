"""CSV-backed same-part design variants retain separate physical stock."""
import os
from pathlib import Path
import unittest

from lego_engine.design_variants import design_variant_reference
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.rebrickable_catalog import import_catalog
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DesignVariantTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(1,'Blue','0055BF','False'),(2,'Red','C91A09','False')],
            parts=[('3024','Plate 1 x 1',1,'Plastic'),('3020','Plate 2 x 4',1,'Plastic'),
                   ('another','Plate',1,'Plastic'),
                   ('15038','Wheel 56 x 34',1,'Plastic')],
            sets=[('42-1','Partial designs',2025,1,3),
                  ('43-1','Conflict across colors',2025,1,1),
                  ('44-1','No native identity',2025,1,1)],
            inventories=[(1,1,'42-1'),(2,1,'43-1'),(3,1,'44-1')],
            inventory_parts=[(1,'3024',1,2,'False'),(1,'3024',2,1,'False'),
                             (2,'3020',1,1,'False'),(3,'another',1,1,'False')],
            elements=[('100','3024',1,'999999901'),('101','3024',1,'3024'),
                      ('102','3024',2,'999999902'),
                      ('103','3020',1,'999999903'),('104','3020',1,'3020'),
                      ('105','3020',2,'3004'),
                      ('106','another',1,'999999904'),('107','another',1,'3024')],
            inventory_minifigs=[], inventory_sets=[], part_relationships=[])
        import_catalog(self.root,self.database)
        self.e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),self.root/'cache'))

    def resolve(self, number, **kwargs):
        return resolve_inventory(self.e,set_number=number,database=self.database,**kwargs)

    def test_strict_vs_approximate_set_and_model(self):
        self.assertFalse(self.resolve('42',allow_mold_references=False)['complete'])
        r = self.resolve('42',allow_mold_references=True)
        self.assertTrue(r['complete'],r)
        self.assertEqual([x['status'] for x in r['rows']],['resolved_approximate']*2)
        self.assertEqual(r['color_inventory'],[
            dict(part_id='rebrickable:3024',color=1,quantity=2),
            dict(part_id='rebrickable:3024',color=4,quantity=1)])
        for row in r['rows']:
            evidence = row['mechanical_reference']
            self.assertEqual(evidence['method'],'rebrickable_design_variant_reference')
            self.assertEqual(evidence['missing_design_ids'],['999999901','999999902'])
            self.assertEqual(evidence['geometry_equivalence'],'not_verified')
        with self.assertRaises(ValueError):
            self.e.create_model(color_inventory=r['color_inventory'],catalog_database=self.database,allow_mold_references=False)
        model = self.e.create_model(color_inventory=r['color_inventory'],
            allow_mold_references=True,catalog_database=self.database)['model_id']
        seeded = self.e.seed_part(model,0,'rebrickable:3024',1)
        self.assertTrue(seeded['geometry_approximate'])
        exported = self.e.export_model(model,1)
        self.assertIn('3024.dat',exported['mpd'])
        self.assertEqual(exported['bom'][0]['part_id'],'rebrickable:3024')

    def test_colliding_duplo_number_does_not_block_the_part(self):
        # Design number 4892, of the red rim, is a Duplo sink in LDraw.
        reference = design_variant_reference(self.e.mechanics,'15038',['15038','4892','51150'])
        self.assertEqual((reference['ldraw_id'],reference['missing_design_ids']),
                         ('15038',['4892','51150']))
        self.assertIsNone(design_variant_reference(self.e.mechanics,'15038',['15038','3004','51150']))

    def test_element_without_design_geometry(self):
        r = resolve_inventory(self.e,[dict(source='element',id='102',quantity=1)],
                              database=self.database,allow_mold_references=True)
        self.assertTrue(r['complete'],r)
        self.assertEqual(r['rows'][0]['status'],'resolved_approximate')
        self.assertEqual(r['color_inventory'],[dict(part_id='rebrickable:3024',color=4,quantity=1)])

    def test_conflict_and_unlinked_native_geometry_rejected(self):
        for number, identifier in [('43','3020'),('44','another')]:
            with self.subTest(number=number):
                r = self.resolve(number,allow_mold_references=True)
                self.assertFalse(r['complete'])
                self.assertIsNone(r['color_inventory'])
                with self.assertRaises(ValueError):
                    self.e.create_model(color_inventory=[dict(part_id='rebrickable:'+identifier,color=1,quantity=1)],
                        allow_mold_references=True,catalog_database=self.database)
