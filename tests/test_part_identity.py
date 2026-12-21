"""Catalog-backed resolution and explicit import completeness."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_identity import resolve_inventory, element_mapping


def ref(source, identifier, color=None, quantity=1):
    return {'source':source,'id':identifier,'color':color,'quantity':quantity}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PartIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name)))

    def test_curated_element_mapping_importable(self):
        rows = [ref('element', e['element_id'], quantity=i+1) for i,e in enumerate(element_mapping()['entries'])]
        result = resolve_inventory(self.engine, rows)
        self.assertTrue(result['complete'],result)
        self.assertEqual(len(result['color_inventory']),11)
        # Match source-grounded ID, actual LDraw color, and exact quantity.
        self.assertEqual(result['color_inventory'][0],{'part_id':'3004','color':19,'quantity':1})
        self.assertEqual(result['color_inventory'][6],{'part_id':'3023b','color':15,'quantity':7})
        self.assertEqual(result['color_inventory'][-1],{'part_id':'11477','color':0,'quantity':11})
        self.assertTrue(all(r['element_evidence']['source'].startswith('https://') for r in result['rows']))
        model = self.engine.create_model(color_inventory=result['color_inventory'])['model_id']
        self.assertEqual(len(self.engine.inspect_model(model)['inventory']),11)

    def test_known_source_aliases_and_no_double_count(self):
        result = resolve_inventory(self.engine,[ref('ldraw','3023.dat',4,2),
            ref('design','3023',1),ref('bricklink','3010pb332',15),ref('rebrickable','64567',0)])
        self.assertTrue(result['complete'],result)
        self.assertEqual([r['part_id'] for r in result['color_inventory']],
                         ['3023b','3023b','3010p76','64567a'])
        dup = resolve_inventory(self.engine,[ref('element','302301'),ref('ldraw','3023b',15)])
        self.assertFalse(dup['complete'])
        self.assertIsNone(dup['color_inventory'])
        self.assertEqual([r['status'] for r in dup['rows']],['duplicate_combination']*2)

    def test_failure_does_not_guess_or_import_partial(self):
        rows = [ref('bricklink','64567',4),ref('design','39498',4),ref('ldraw','86210',4),
                ref('element','999999999'),ref('ldraw','../../3004',4),
                ref('ldraw','3004'),ref('element','4109995',4),ref('design','3004',24),
                ref('ldraw','3004',4)]
        before = self.engine.list_models()
        result = resolve_inventory(self.engine,rows,allow_mold_references=False,allow_partial_inventory=False)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['color_inventory'])
        self.assertEqual([r['status'] for r in result['rows']],
                         ['ambiguous_id','ambiguous_id','unsupported_part','unknown_id','unknown_id',
                          'missing_color','color_conflict','invalid_color','resolved'])
        self.assertEqual(result['rows'][0]['candidates'],['23306','64567a'])
        self.assertEqual(result['rows'][1]['candidates'],['38541p01','38541p02'])
        self.assertEqual(self.engine.list_models(),before)
