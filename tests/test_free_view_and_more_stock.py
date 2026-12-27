"""A free camera direction, and copying a revision with more pieces."""
import os
from pathlib import Path
import tempfile
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.thumbnail import camera_angles, camera_axes
from test_model_history import SnapshotRepository


class CameraTest(unittest.TestCase):
    def test_free_angles_agree_with_the_named_sides(self):
        frame = ModelFrame(forward='-z', up='-y', right='+x')
        for name, azimuth, elevation in [('front', 0, 0), ('right', 90, 0), ('back', 180, 0),
                                         ('left', -90, 0), ('above', 0, 90), ('below', 0, -90)]:
            with self.subTest(name):
                wanted = camera_axes(frame.view(name))[2]
                got = camera_axes(camera_angles(frame, azimuth, elevation))[2]
                self.assertLess(max(abs(a-b) for a, b in zip(wanted, got)), 1e-9)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MoreStockTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(temporary.name)),
                             storage=SnapshotRepository())

    def test_extended_stock_keeps_what_was_there(self):
        model_id = self.engine.create_model(
            color_inventory=[{'part_id': '3024', 'color': 4, 'quantity': 1}])['model_id']
        rules = self.engine._inventory_rules
        model = self.engine._registry.get(model_id, 0)
        colored, references, allowed = rules.extended(model, [
            {'part_id': '3024', 'color': 4, 'quantity': 2}, {'part_id': '3023', 'color': 1, 'quantity': 1}])
        self.assertEqual(colored, {('3024', 4): 3, ('3023b', 1): 1})
        self.assertEqual((references, allowed), ({}, None))
        self.assertEqual(model.color_inventory, {('3024', 4): 1})
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            rules.extended(model, [{'part_id': 'no-such-part', 'color': 4, 'quantity': 1}])
        unlimited = self.engine._registry.get(self.engine.create_model()['model_id'], 0)
        with self.assertRaisesRegex(ValueError, 'color_inventory'):
            rules.extended(unlimited, [{'part_id': '3024', 'color': 4, 'quantity': 1}])

    def test_a_copy_with_more_pieces_can_be_built_further(self):
        source = self.engine.create_model(
            color_inventory=[{'part_id': '3024', 'color': 4, 'quantity': 1}])['model_id']
        self.engine.seed_part(source, 0, '3024', 4)
        copy = self.engine.copy_revision(source, 1, add_inventory=[{'part_id': '3024', 'color': 4, 'quantity': 1}])
        built = self.engine.build_step(copy['model_id'], 0, [{'ref': 'a', 'part_id': '3024', 'color': 4,
                                                             'position_ldu': [0, -8, 0]}], dry_run=False)
        self.assertTrue(built['applied'], built)
        self.assertEqual(len(self.engine.inspect_model(copy['model_id'])['pieces']), 2)
        refused = self.engine.build_step(source, 1, [{'ref': 'a', 'part_id': '3024', 'color': 4,
                                                      'position_ldu': [0, -8, 0]}])
        self.assertEqual(refused['diagnostic']['reason'], 'insufficient_inventory')
