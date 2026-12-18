"""Finite stock per canonical part and explicit physical LDraw color."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.part_transform import PartReplacement


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ColorInventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.rows = [
            {'part_id':'3020','color':7,'quantity':1},
            {'part_id':'3023','color':4,'quantity':1},
            {'part_id':'3023b','color':1,'quantity':1},
            {'part_id':'3024','color':4,'quantity':2},
        ]

    def test_strict_schema_and_alias_duplicates(self):
        for row in [
            {'part_id':'3023','color':16,'quantity':1},
            {'part_id':'3023','color':24,'quantity':1},
            {'part_id':'3023','color':999999,'quantity':1},
            {'part_id':'3023','color':4,'quantity':True},
            {'part_id':'3023','color':4,'quantity':-1},
            {'part_id':'3023','color':'4','quantity':1},
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.e.create_model(color_inventory=[row])
        with self.assertRaisesRegex(ValueError,'Duplicate canonical'):
            self.e.create_model(color_inventory=[self.rows[1], {**self.rows[1],'part_id':'3023b'}])
        with self.assertRaisesRegex(ValueError,'Duplicate canonical'):
            self.e.create_model(color_inventory=[self.rows[1], {**self.rows[1],'part_id':'bricklink:3023'}])
        with self.assertRaisesRegex(ValueError,'Choose inventory'):
            self.e.create_model(inventory={},color_inventory=[])
        empty = self.e.create_model(color_inventory=[])['model_id']
        self.assertEqual(self.e.list_parts(empty),[])
        with self.assertRaisesRegex(ValueError,'Insufficient inventory'):
            self.e.seed_part(empty,0,'3020',7)

    def test_stock_aliases_atomic_swap_undo_and_snapshot(self):
        e = self.e
        model = e.create_model(color_inventory=self.rows)['model_id']
        with self.assertRaisesRegex(ValueError,'Insufficient inventory'):
            e.seed_part(model,0,'3020',4)
        anchor = e.seed_part(model,0,'3020',7)['instance_id']
        rows = e.list_parts(model,query='3023',color=4,minimum_quantity=1)
        self.assertEqual([(r['canonical_part_id'],r['color'],r['quantity_remaining']) for r in rows],
                         [('3023b',4,1)])
        self.assertEqual(e.list_parts(model,query='3023',minimum_quantity=2),[])
        opts = e.find_placements(model,1,'3023b',color=15,anchor_id=anchor)
        self.assertEqual(opts['inventory'],{'part_id':'3023b','color':15,'required':1,'remaining':0})
        pair = e.find_symmetric_placements(model,1,'3023b',anchor,color=4)
        self.assertEqual(pair['inventory']['required'],2)
        ids = []
        for revision,part,color in [(1,'3023',4),(2,'3023b',1)]:
            candidates = e.find_placements(model,revision,part,color=color,anchor_id=anchor)['candidates']
            self.assertTrue(candidates)
            ids.append(e.add_part(model,revision,candidates[0]['placement_id'])['instance_id'])
        before = e.inspect_model(model)
        depleted = e.find_placements(model,3,'bricklink:3023',color=4,anchor_id=anchor)
        self.assertEqual(depleted['inventory']['remaining'],0)
        invalid = e.replace_parts(model,3,[PartReplacement(instance_id=ids[0],color=1)])
        self.assertFalse(invalid['valid'])
        self.assertEqual(invalid['diagnostic']['color'],1)
        self.assertEqual(e.inspect_model(model),before)
        changes = [PartReplacement(instance_id=ids[0],color=1),PartReplacement(instance_id=ids[1],color=4)]
        self.assertTrue(e.replace_parts(model,3,changes,dry_run=True)['valid'])
        self.assertEqual(e.inspect_model(model),before)
        self.assertTrue(e.replace_parts(model,3,changes)['applied'])
        exported = e.export_model(model,4)
        self.assertEqual(exported['inventory_mode'],'color')
        self.assertEqual([(r['part_id'],r['color'],r['quantity']) for r in exported['bom'] if r['part_id']=='3023b'],
                         [('3023b',1,1),('3023b',4,1)])
        clone = e.duplicate_model(model,4)['model_id']
        self.assertEqual(e.inspect_model(clone)['inventory'],exported['inventory'])
        # Simulate serialization/restore, including replacement undo history.
        snapshot = json.loads(json.dumps(e._snapshot(e._model(model))))
        e.models[model] = e._restore(None,4,snapshot)
        self.assertEqual(e.undo(model,4)['undone'],'replacement')
        self.assertEqual(e.inspect_model(model),{**before,'revision':5})
        e.undo(model,5)
        self.assertEqual(e.list_parts(model,query='3023',color=1)[0]['quantity_remaining'],1)
        # Reuse a clean anchor for symmetry rather than depending on remaining plate geometry.
        clean = e.create_model(color_inventory=self.rows)['model_id']
        base = e.seed_part(clean,0,'3020',7)['instance_id']
        pair = e.find_symmetric_placements(clean,1,'3024',base,color=4)
        self.assertTrue(pair['candidates'])
        e.add_placement_pair(clean,1,pair['candidates'][0]['pair_id'])
        self.assertEqual(e.list_parts(clean,query='3024',color=4)[0]['quantity_remaining'],0)
        e.undo(clean,2)
        self.assertEqual(e.list_parts(clean,query='3024',color=4)[0]['quantity_remaining'],1)

    def test_legacy_snapshot_exact_ids_and_colors(self):
        e = self.e
        model = e.create_model(inventory={'3020':1,'3023':1})['model_id']
        anchor = e.seed_part(model,0,'3020',7)['instance_id']
        snapshot = json.loads(json.dumps(e._snapshot(e._model(model))))
        self.assertNotIn('color_inventory',snapshot)
        e.models[model] = e._restore(None,1,snapshot)
        self.assertEqual(e.find_placements(model,1,'3023b',color=4,anchor_id=anchor)['diagnostic'],'insufficient_inventory')
        opts = e.find_placements(model,1,'3023',color=4,anchor_id=anchor)
        e.add_part(model,1,opts['candidates'][0]['placement_id'])
        self.assertEqual(e.find_placements(model,2,'3023',color=1,anchor_id=anchor)['diagnostic'],'insufficient_inventory')
