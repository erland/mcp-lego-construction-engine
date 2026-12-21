"""Legacy LDraw aliases may corroborate different moulds, not exact identity."""
from copy import deepcopy
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.legacy_variants import legacy_variant_reference, variant_profile
from lego_engine.part_identity import resolve_inventory
from lego_engine.rebrickable_catalog import import_catalog
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class LegacyVariantTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(1,'Blue','0055BF','False'),(2,'Red','C91A09','False')],
            parts=[
                ('60470b','Plate Special 1 x 2 with Clips Horizontal [Open O Clips]',1,'Plastic'),
                ('60470a','Plate Special 1 x 2 with Clips Horizontal [Thick U-Clips]',1,'Plastic'),
                ('15207','Panel 1 x 4 x 1 with Rounded Corners [Thin Wall]',1,'Plastic'),
                ('43337','Panel 1 x 4 x 1 with Rounded Corners [Thick Wall]',1,'Plastic'),
                ('3626c','Minifig Head [Plain] [Hollow Stud]',1,'Plastic'),
                ('3626b','Minifig Head [Plain] [Blocked Open Stud]',1,'Plastic'),
                ('printed-head','Minifig Head with Print',1,'Plastic'),
                ('3024','Plate 1 x 1',1,'Plastic')],
            sets=[('42-1','Legacy variants',2025,1,5)],
            inventories=[(1,1,'42-1')],
            inventory_parts=[(1,'60470b',1,1,'False'),(1,'15207',1,2,'False'),
                             (1,'printed-head',1,1,'False'),(1,'3024',1,1,'False')],
            elements=[('100','60470b',1,'49563'),('101','60470b',2,'60470'),
                      ('102','15207',1,'15207'),('103','15207',1,'999999901'),
                      ('104','15207',2,'43337'),('105','3626c',2,'3626'),
                      ('106','printed-head',1,'999999902'),('107','3024',1,'3024')],
            inventory_minifigs=[], inventory_sets=[],
            part_relationships=[('M','60470b','60470a'),('M','15207','43337'),
                                ('M','3626c','3626b'),('P','printed-head','3626c')])
        import_catalog(self.root,self.database)
        self.e=Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),self.root/'cache'))

    def resolve(self, **kwargs):
        return resolve_inventory(self.e,database=self.database,**kwargs)

    def test_set_and_parent_from_legacy_alias(self):
        self.assertFalse(self.resolve(set_number='42',allow_mold_references=False)['complete'])
        r=self.resolve(set_number='42',allow_mold_references=True)
        self.assertTrue(r['complete'],r)
        rows={x['part_id']:x for x in r['rows']}
        self.assertEqual(rows['3024']['status'],'resolved')
        for source,target,old in [('60470b','60470b','60470a'),('15207','15207','30413'),
                                  ('printed-head','3626c','3626b')]:
            row=rows['rebrickable:'+source]
            self.assertEqual(row['status'],'resolved_approximate')
            evidence=row['mechanical_reference']
            self.assertEqual(evidence['ldraw_id'],target)
            if source=='printed-head':
                self.assertEqual(evidence['rendered_decoration'],'omitted')
                evidence=evidence['parent_legacy_resolution']
            self.assertEqual(evidence['method'],'rebrickable_legacy_variant_reference')
            self.assertEqual(evidence['legacy_ldraw_targets'],[old])
        model=self.e.create_model(color_inventory=r['color_inventory'],allow_mold_references=True,
                                  catalog_database=self.database)['model_id']
        self.e.seed_part(model,0,'rebrickable:60470b',1)
        exported=self.e.export_model(model,1)
        self.assertIn('60470b.dat',exported['mpd'])
        self.assertNotIn('60470a.dat',exported['mpd'])
        self.assertEqual(exported['bom'][0]['part_id'],'rebrickable:60470b')

    def test_exact_row_not_reassigned(self):
        # Even with an available legacy rule, a previously resolved row
        # keeps its strict result. This step only handles missing identities.
        for element in ('101','102'):
            inp=[dict(source='element',id=element,quantity=1)]
            a=self.resolve(rows=inp,allow_mold_references=False)
            b=self.resolve(rows=inp,allow_mold_references=True)
            self.assertTrue(a['complete'],a)
            self.assertEqual(a['color_inventory'],b['color_inventory'])
            self.assertEqual(b['rows'][0]['status'],'resolved')
        r=self.resolve(rows=[dict(source='element',id='100',quantity=1)],allow_mold_references=True)
        self.assertEqual(r['color_inventory'][0]['part_id'],'rebrickable:60470b')

    def test_conflicting_native_or_missing_corroboration_rejected(self):
        m=self.e.mechanics
        data={'name':'Panel 1 x 4 x 1 with Rounded Corners [Thin Wall]',
              'part_cat_id':1,'design_ids':['43337','15207'],
              'mold_relations':[dict(id='43337',name='Panel 1 x 4 x 1 with Rounded Corners [Thick Wall]',
                                     part_cat_id=1,direction='child_to_parent')]}
        self.assertIsNotNone(legacy_variant_reference(m,'15207',data))
        for changes in ({'design_ids':['30413','15207']}, {'design_ids':['43337','15207','3004']},
                        {'mold_relations':[]}, {'name':'Panel 1 x 4 x 1 with Rounded Corners [Thick Wall]'},
                        {'name':'Panel 1 x 4 x 2 with Rounded Corners [Thin Wall]'}):
            self.assertIsNone(legacy_variant_reference(m,'15207',{**data,**changes}),changes)
        incorrect=deepcopy(data)
        incorrect['mold_relations'][0]['name']='Panel 1 x 4 x 1 with Rounded Corners [Thin Wall]'
        self.assertIsNone(legacy_variant_reference(m,'15207',incorrect))
        with patch.dict(m.external_ids,{('rebrickable','15207'):{'30413'}}):
            self.assertIsNone(legacy_variant_reference(m,'15207',data))
        # Unrecognized features, counts and families are not normalized away.
        self.assertIsNone(variant_profile('Plate 1 x 2 with 3 Clips Horizontal (Thick C-Clips)'))
        self.assertIsNone(variant_profile('Minifig Head with Hollow Stud and Side Hole'))
