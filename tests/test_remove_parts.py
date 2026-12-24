"""Removing any part, only while everything else still holds together."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import manual_build
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RemovePartsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(directory.name)))

    def add(self, model, part, position, anchor=None, color=4):
        revision = self.engine.inspect_model(model, owner='a')['revision']
        found = self.engine.find_placements(model, revision, part, color, anchor_id=anchor, owner='a',
                                            placement_filter=PlacementFilter(position_ldu=position))
        return self.engine.add_part(model, revision, found['candidates'][0]['placement_id'],
                                    owner='a')['instance_id']

    def ids(self, model):
        return [p['instance_id'] for p in self.engine.inspect_model(model, owner='a')['pieces']]

    def test_tower_is_taken_apart_from_the_top(self):
        model = self.engine.create_model(inventory={'3001': 3}, owner='a')['model_id']
        bottom = self.engine.seed_part(model, 0, '3001', color=4, owner='a')['instance_id']
        middle = self.add(model, '3001', (0, -24, 0))
        top = self.add(model, '3001', (0, -48, 0))
        with self.assertRaisesRegex(ValueError, '3001 skulle hamna i luften'):
            manual_build.remove(self.engine, model, 3, middle, owner='a')
        self.assertEqual(self.ids(model), [bottom, middle, top])
        manual_build.remove(self.engine, model, 3, top, owner='a')
        self.assertEqual(self.ids(model), [bottom, middle])
        self.assertEqual(self.engine.model_details(model, owner='a')['inventory'][0]['remaining'], 1)
        self.assertEqual(self.engine.undo(model, 4, owner='a')['undone'], 'removal')
        self.assertEqual(self.ids(model), [bottom, middle, top])
        with self.assertRaisesRegex(ValueError, 'Stale'):
            manual_build.remove(self.engine, model, 4, top, owner='a')
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            manual_build.remove(self.engine, model, 5, top, owner='b')

    def test_a_later_part_can_keep_the_rest_together(self):
        # Two towers on a plate, joined by a brick on top: the plate can go.
        model = self.engine.create_model(owner='a')['model_id']
        plate = self.engine.seed_part(model, 0, '3795', color=4, owner='a')['instance_id']
        left = self.add(model, '3005', (-50, -24, 10), plate)
        right = self.add(model, '3005', (-10, -24, 10), plate)
        bridge = self.add(model, '3622', (-30, -48, 10))
        manual_build.remove(self.engine, model, 4, plate, owner='a')
        self.assertEqual(self.ids(model), [left, bridge, right])

    def test_recolour(self):
        model = self.engine.create_model(color_inventory=[
            {'part_id': '3001', 'color': 4, 'quantity': 1},
            {'part_id': '3001', 'color': 1, 'quantity': 1}], owner='a')['model_id']
        brick = self.engine.seed_part(model, 0, '3001', color=4, owner='a')['instance_id']
        with self.assertRaisesRegex(ValueError, 'inte kvar'):
            manual_build.recolour(self.engine, model, 1, brick, 14, owner='a')
        manual_build.recolour(self.engine, model, 1, brick, 1, owner='a')
        self.assertEqual(self.engine.inspect_model(model, owner='a')['pieces'][0]['color'], 1)


if __name__ == '__main__':
    unittest.main()
