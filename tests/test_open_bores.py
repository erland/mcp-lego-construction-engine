"""Shafts reaching into empty space that the solid model fills, as in rim 15038."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine import open_bores
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

ALONG_Z = (0, 0, 1, 0, 1, 0, -1, 0, 0)  # An axle, drawn along X, turned to lie along Z.


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class OpenBores(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def start(self, part, **options):
        engine = Engine(self.mechanics)
        model = engine.create_model(owner='alice')['model_id']
        engine.seed_part(model, 0, part, owner='alice', **options)
        return engine, model

    def test_an_axle_goes_through_the_centre_hole_of_the_rim(self):
        engine, model = self.start('15038')
        fits = lambda position: engine.diagnose_placement(
            model, 1, '3705', position_ldu=position, rotation_ldraw=ALONG_Z, owner='alice')['valid']
        self.assertTrue(fits([0, 0, 0]))
        self.assertFalse(fits([0, 10, 0]))  # Off the hole it meets the rim's face.

    def test_the_rim_goes_on_its_hub_with_the_drive_axle_in_place(self):
        engine, model = self.start('92909', pose=Pose.from_ldraw((-120, 60, 100), ALONG_Z))
        engine.build_step(model, 1, [{'ref': 'axle', 'part_id': '3706', 'color': 4,
                                      'position_ldu': [-60, 60, 100]}], dry_run=False, owner='alice')
        hub = engine.inspect_model(model, owner='alice')['pieces'][0]['instance_id']
        found = engine.find_placements(model, 2, '15038', anchor_id=hub, owner='alice')['candidates']
        self.assertIn((-137.0, 60.0, 100.0), {tuple(c['position_ldu']) for c in found})
        engine.add_part(model, 2, found[0]['placement_id'], owner='alice')
        self.assertTrue(engine.find_placements(model, 3, '44771', owner='alice')['candidates'])

    def test_only_a_mouth_with_nothing_beyond_it_is_open(self):
        hole = next(c for c in self.mechanics.info('15038').connectors if c.kind == 'axle_hole')
        self.assertEqual(open_bores.open_ends(self.mechanics.service, '15038.dat', hole, 6.5), (1, -1))
        angled = self.mechanics.info('32013')  # One of its holes has the part itself on both sides.
        self.assertIn((), [open_bores.open_ends(self.mechanics.service, angled.name, c, 6.5)
                           for c in angled.connectors if c.kind in ('axle_hole', 'pin_hole')])


if __name__ == '__main__':
    unittest.main()
