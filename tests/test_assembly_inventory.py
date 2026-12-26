"""Rebrickable physical-colour assemblies retain stock and intended colours."""
import os
from pathlib import Path
import sqlite3
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory
from lego_engine.rebrickable_catalog import import_catalog
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class AssemblyInventoryTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(0,'Black','000000','False'),(272,'Dark Blue','000080','False'),
                    (71,'Light Bluish Gray','A0A5A9','False'),(4,'Red','C91A09','False')],
            part_categories=[(1,'Transportation - Land'),(2,'Minifig Lower Body'),(3,'Plates')],
            parts=[('3829c01','Steering Stand 1 x 2 with Black Steering Wheel',1,'Plastic'),
                   ('970c05','Hips and Dark Blue Legs',2,'Plastic'),
                   ('970c03','Hips and Black Legs',2,'Plastic'),
                   ('other','Unrelated assembly',1,'Plastic'),
                   ('3020','Plate 2 x 4',3,'Plastic')],
            sets=[('42-1','Assembly fixture',2025,1,3)],
            inventories=[(1,1,'42-1')],
            inventory_parts=[(1,'3829c01',71,1,'False'),(1,'970c05',272,1,'False'),
                             (1,'3020',4,1,'False')],
            elements=[('100','3829c01',71,'73081'),('101','970c05',272,'73200'),
                      ('102','970c03',0,'73200'),('103','970c05',4,'73200'),
                      ('104','other',71,'73081'),('105','3020',4,'3020')],
            inventory_minifigs=[], inventory_sets=[], part_relationships=[])
        import_catalog(self.root,self.database)
        self.e=Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),self.root/'cache'))

    def resolve(self, **kwargs):
        return resolve_inventory(self.e,database=self.database,**kwargs)

    def test_set_stock_placement_and_export(self):
        self.assertFalse(self.resolve(set_number='42',allow_mold_references=False)['complete'])
        result=self.resolve(set_number='42',allow_mold_references=True)
        self.assertTrue(result['complete'],result)
        rows={r['part_id']:r for r in result['rows']}
        wheel=rows['rebrickable:3829c01']['mechanical_reference']
        legs=rows['rebrickable:970c05']['mechanical_reference']
        self.assertEqual(wheel['ldraw_id'],'3829c01')
        self.assertEqual(legs['ldraw_id'],'73200b-f1')
        self.assertEqual(legs['required_ldraw_color'],272)
        self.assertEqual({x['ldraw_color'] for x in wheel['component_colors']},{0,16})
        self.assertEqual({x['ldraw_color'] for x in legs['component_colors']},{16})
        with self.assertRaises(ValueError):
            self.e.create_model(color_inventory=result['color_inventory'],catalog_database=self.database,allow_mold_references=False)
        for part,color,target in [('rebrickable:3829c01',71,'3829c01'),('rebrickable:970c05',272,'73200b-f1')]:
            model=self.e.create_model(color_inventory=result['color_inventory'],allow_mold_references=True,
                                      catalog_database=self.database)['model_id']
            anchor=self.e.seed_part(model,0,'3020',4)['instance_id']
            options=self.e.find_placements(model,1,part,color,anchor_id=anchor)
            self.assertTrue(options['candidates'],options)
            self.e.add_part(model,1,options['candidates'][0]['placement_id'])
            export=self.e.export_model(model,2)
            self.assertIn(f'1 {color} ',export['mpd'])
            self.assertIn(target+'.dat',export['mpd'])
            self.assertTrue(export['geometry_approximate'])
            self.assertIn(part,{x['part_id'] for x in export['bom']})

    def test_an_approximate_part_can_be_given_connector_requirements(self):
        result=self.resolve(set_number='42',allow_mold_references=True)
        model=self.e.create_model(color_inventory=result['color_inventory'],allow_mold_references=True,
                                  catalog_database=self.database)['model_id']
        anchor=self.e.seed_part(model,0,'3020',4)['instance_id']
        plate,=self.e.inspect_model(model,include_connectors=True)['pieces']
        stud=next(c for c in plate['connectors'] if c['kind']=='stud')
        requirement={'target_instance_id':anchor,'target_connector_id':stud['connector_id'],
                     'target_profile_version':stud['profile_version']}
        options=self.e.find_placements(model,1,'rebrickable:3829c01',71,connector_requirements=[requirement])
        self.assertTrue(options['candidates'],options)
        self.assertTrue(options['geometry_approximate'])
        self.assertTrue(options['candidates'][0]['connector_requirements']['satisfied'])
        self.e.add_part(model,1,options['candidates'][0]['placement_id'])

    def test_element_manual_and_wrong_color_rejected(self):
        for row in (dict(source='element',id='101',quantity=1),
                    dict(source='rebrickable',id='970c05',color=272,quantity=1)):
            r=self.resolve(rows=[row],allow_mold_references=True)
            self.assertTrue(r['complete'],r)
            self.assertEqual(r['color_inventory'][0]['part_id'],'rebrickable:970c05')
        for row in (dict(source='element',id='103',quantity=1),
                    dict(source='element',id='104',quantity=1),
                    dict(source='rebrickable',id='970c05',color=4,quantity=1)):
            r=self.resolve(rows=[row],allow_mold_references=True)
            self.assertFalse(r['complete'],r)
            if row['id'] != '104':
                self.assertEqual(r['rows'][0]['status'],'assembly_color_conflict')
        with self.assertRaisesRegex(ValueError,'Unsupported assembly color'):
            self.e.create_model(color_inventory=[dict(part_id='rebrickable:970c05',color=4,quantity=1)],
                allow_mold_references=True,catalog_database=self.database)

    def test_missing_sibling_and_conflicting_design_rejected(self):
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE elements SET design_id='12345' WHERE part_num='970c03'")
            db.execute("INSERT INTO elements VALUES ('106','3829c01',4,'3020')")
        r=self.resolve(set_number='42',allow_mold_references=True)
        self.assertFalse(r['complete'],r)
        self.assertEqual({x['input']['id'] for x in r['rows'] if x['status']=='unsupported_part'},
                         {'970c05','3829c01'})
        for part,color in [('rebrickable:970c05',272),('rebrickable:3829c01',71)]:
            with self.assertRaises(ValueError):
                self.e.create_model(color_inventory=[dict(part_id=part,color=color,quantity=1)],
                    allow_mold_references=True,catalog_database=self.database)
