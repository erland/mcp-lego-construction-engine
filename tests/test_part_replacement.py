"""Atomic replacements using actual LDraw parts and the MCP contract."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.part_transform import PartReplacement


class PartReplacementTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def setUp(self):
        self.engine = Engine(self.mechanics)
        stock = {'3031':1, '3023':1, '3710':1, '3069b':1, '3004':1, '3024':1}
        self.model = self.engine.create_model(allowed_parts=list(stock), inventory=stock,
            owner='owner')['model_id']
        self.base = self.engine.seed_part(self.model, 0, '3031', owner='owner')['instance_id']
        self.middle = self.mount('3023', 1, (0,-8,10), self.base)
        self.top = self.mount('3710', 2, (0,-16,10), self.middle)

    def mount(self, part, revision, xyz, anchor):
        options = self.engine.find_placements(self.model, revision, part, anchor_id=anchor,
            placement_filter=PlacementFilter(position_ldu=xyz, quarter_turns=[0]), owner='owner')
        self.assertEqual(len(options['candidates']), 1, options)
        return self.engine.add_part(self.model, revision, options['candidates'][0]['placement_id'],
                                    owner='owner')['instance_id']

    def state(self):
        return self.engine.inspect_model(self.model, include_geometry=True, owner='owner')

    def replace(self, *changes, revision=3, dry_run=False, owner='owner'):
        return self.engine.replace_parts(self.model, revision, [PartReplacement(**c) for c in changes],
                                         dry_run=dry_run, owner=owner)

    def test_batch_net_inventory_and_existing_support(self):
        before = self.state()
        export = self.engine.export_model(self.model, 3, owner='owner')
        pending = self.engine.find_placements(self.model, 3, '3024', anchor_id=self.base, owner='owner')['candidates'][0]
        changes = ({'instance_id':self.middle,'part_id':'3710','color':4},
                   {'instance_id':self.top,'part_id':'3023'})
        dry = self.replace(*changes, dry_run=True)
        self.assertTrue(dry['valid'], dry)
        self.assertFalse(dry['applied'])
        self.assertEqual(self.state(), before)
        self.engine.placement_preview_snapshot(self.model, 3, [pending['placement_id']], owner='owner')
        applied = self.replace(*changes)
        self.assertTrue(applied['applied'], applied)
        self.assertEqual(applied['revision'], 4)
        self.assertEqual(applied['changes'], dry['changes'])
        state = self.state()
        self.assertEqual(state['inventory'], before['inventory'])
        for a,b in zip(state['pieces'],before['pieces']):
            for field in ('instance_id','position_ldu','rotation_ldraw'):
                self.assertEqual(a[field],b[field])
        self.assertEqual(state['pieces'][1]['part_id'], '3710')
        self.assertEqual(state['pieces'][1]['color'], 4)
        self.assertEqual(state['pieces'][2]['part_id'], '3023')
        self.assertIn(self.middle,state['pieces'][2]['contacts'])
        self.assertNotEqual(self.engine.export_model(self.model,4,owner='owner')['sha256'], export['sha256'])
        with self.assertRaisesRegex(ValueError,'Unknown placement'):
            self.engine.add_part(self.model,4,pending['placement_id'],owner='owner')
        with self.assertRaisesRegex(ValueError,'Stale revision'):
            self.replace(*changes)
        undo = self.engine.undo(self.model,4,owner='owner')
        self.assertEqual(undo['undone'],'replacement')
        self.assertEqual(undo['instance_ids'],[self.middle,self.top])
        self.assertEqual(self.state(),{**before,'revision':5})

    def test_single_replacement_under_unselected_part(self):
        self.model = self.engine.create_model(inventory={'3031':1,'3023':2,'3710':1},
                                              owner='owner')['model_id']
        self.base = self.engine.seed_part(self.model,0,'3031',owner='owner')['instance_id']
        self.middle = self.mount('3023',1,(0,-8,10),self.base)
        self.top = self.mount('3023',2,(0,-16,10),self.middle)
        before = self.state()
        result = self.replace({'instance_id':self.middle,'part_id':'3710'})
        self.assertTrue(result['applied'],result)
        self.assertEqual(self.state()['pieces'][2],before['pieces'][2])
        self.assertEqual(self.state()['pieces'][1]['part_id'],'3710')
        self.assertEqual(self.engine.undo(self.model,4,owner='owner')['instance_ids'],[self.middle])
        self.assertEqual(self.state(),{**before,'revision':5})

    def test_invalid_and_color_only(self):
        before = self.state()
        shortage = self.replace({'instance_id':self.middle,'part_id':'3710'})
        self.assertEqual(shortage['diagnostic']['reason'],'insufficient_inventory')
        invalid = self.replace({'instance_id':self.middle,'part_id':'3069b'})
        self.assertFalse(invalid['valid'], invalid)
        self.assertEqual(invalid['diagnostic']['instance_id'],self.top)
        self.assertFalse(invalid['diagnostic']['selected'])
        invalid = self.replace({'instance_id':self.middle,'part_id':'3004'})
        self.assertFalse(invalid['valid'], invalid)
        self.assertEqual(self.state(),before)
        with self.assertRaisesRegex(ValueError,'Unknown model'):
            self.replace({'instance_id':self.middle,'color':4}, owner='other')
        with self.assertRaisesRegex(ValueError,'distinct instance IDs'):
            self.replace(*[{'instance_id':self.middle,'color':4}]*2)
        with self.assertRaisesRegex(ValueError,'Unknown replacement instance'):
            self.replace({'instance_id':'missing','color':4})
        with self.assertRaisesRegex(ValueError,'not allowed'):
            self.replace({'instance_id':self.middle,'part_id':'3001'})
        with self.assertRaisesRegex(ValueError,'invalid LDraw part color'):
            self.replace({'instance_id':self.middle,'color':24})
        noop = self.replace({'instance_id':self.middle,'color':before['pieces'][1]['color']})
        self.assertTrue(noop['valid'])
        self.assertFalse(noop['applied'])
        self.assertEqual(self.state(),before)
        self.assertTrue(self.replace({'instance_id':self.middle,'color':0})['applied'])
        changed = self.state()
        self.assertEqual(changed['pieces'][1],{**before['pieces'][1],'color':0})
        self.assertEqual(changed['pieces'][2],before['pieces'][2])
        self.assertEqual(self.engine.undo(self.model,4,owner='owner')['instance_ids'],[self.middle])
        self.assertEqual(self.state(),{**before,'revision':5})
