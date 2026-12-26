"""Gears whose teeth interleave, side by side and at right angles."""
import os
from pathlib import Path
import tempfile
import unittest

from lego_engine import gear_mesh
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.placement_validation import PlacementFilter

# Turns a part whose axle runs along Z so that it runs along Y or X.
ALONG_Y = (1, 0, 0, 0, 0, 1, 0, -1, 0)
ALONG_Z = (1, 0, 0, 0, 1, 0, 0, 0, 1)
AXLE_ALONG_Y = (0, -1, 0, 1, 0, 0, 0, 0, 1)
AXLE_ALONG_Z = (0, 0, -1, 0, 1, 0, 1, 0, 0)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class GearMeshTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = tempfile.TemporaryDirectory()
        cls.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.cache.name)))

    @classmethod
    def tearDownClass(cls):
        cls.cache.cleanup()

    def setUp(self):
        self.model = self.engine.create_model()['model_id']
        self.revision = 0

    def diagnose(self, part, position, rotation):
        return self.engine.diagnose_placement(self.model, self.revision, part, 0,
                                              position_ldu=position, rotation_ldraw=rotation)

    def add(self, part, position, rotation):
        found = self.engine.find_placements(self.model, self.revision, part, 0, placement_filter=PlacementFilter(
            position_ldu=list(position), rotation_ldraw=rotation))
        self.assertTrue(found['candidates'], (part, position, self.diagnose(part, position, rotation)['reasons']))
        self.revision = self.engine.add_part(self.model, self.revision,
                                             found['candidates'][0]['placement_id'])['revision']

    def test_bevel_gears_at_right_angles_in_a_toggle_joint(self):
        self.revision = self.engine.seed_part(self.model, 0, '48496', 71)['revision']
        self.add('32062', (0, 0, 0), AXLE_ALONG_Y)
        self.add('3705', (0, -30, 0), AXLE_ALONG_Z)
        self.add('6589', (0, -17, 0), ALONG_Y)
        self.add('6589', (0, -30, 14), ALONG_Z)
        self.assertEqual(len(self.engine.inspect_model(self.model)['pieces']), 5)

    def test_spur_gears_mesh_only_at_their_pitch_distance(self):
        self.revision = self.engine.seed_part(self.model, 0, '32524', 71)['revision']  # holes along Y at Z
        for z in (-40, -20, 20):
            self.add('4519', (0, -10, z), AXLE_ALONG_Y)
        self.add('3647', (0, -20, -40), ALONG_Y)
        # One stud apart is exactly two 8 tooth radii.
        self.add('3647', (0, -20, -20), ALONG_Y)
        # A 24 tooth gear two studs from an 8 tooth one.
        self.add('2471', (0, -20, 20), ALONG_Y)
        # Two 24 tooth gears need three studs, so two is a clash.
        self.assertIn('collision', self.diagnose('2471', (0, -20, -20), ALONG_Y)['reasons'])

    def test_the_rule_needs_crossing_axles_and_matching_distances(self):
        def gear(centre, axis, radius, worm=False):
            return gear_mesh.Wheel(centre, axis, radius, (-5, 5), worm)

        first = gear((0, 0, 0), (0, 0, 1), 10)
        self.assertTrue(gear_mesh.in_mesh(first, gear((20, 0, 0), (0, 0, 1), 10)))
        self.assertFalse(gear_mesh.in_mesh(first, gear((17, 0, 0), (0, 0, 1), 10)))
        self.assertFalse(gear_mesh.in_mesh(first, gear((20, 0, 30), (0, 0, 1), 10)))
        bevel = gear((0, 0, 15), (0, 0, 1), 15)
        self.assertTrue(gear_mesh.in_mesh(bevel, gear((0, -15, 0), (0, 1, 0), 15)))
        self.assertFalse(gear_mesh.in_mesh(bevel, gear((8, -15, 0), (0, 1, 0), 15)))
        self.assertFalse(gear_mesh.in_mesh(bevel, gear((0, -30, 0), (0, 1, 0), 15)))
        # A worm along X under a 24 tooth wheel: the axles pass, they do not cross.
        worm = gear((0, 0, 0), (1, 0, 0), 10, worm=True)
        self.assertTrue(gear_mesh.in_mesh(worm, gear((0, -40, 0), (0, 0, 1), 30)))
        self.assertFalse(gear_mesh.in_mesh(worm, gear((0, -35, 0), (0, 0, 1), 30)))
        self.assertFalse(gear_mesh.in_mesh(worm, gear((0, -40, 0), (1, 0, 0), 30)))
        rack = gear_mesh.Rack((0, 0, 0), (1, 0, 0), (0, -1, 0), (0, 0, 1), (-40, 40), (-10, 10), 3.5)
        self.assertTrue(gear_mesh.in_mesh(rack, gear((0, -13.5, 0), (0, 0, 1), 10)))
        self.assertFalse(gear_mesh.in_mesh(rack, gear((0, -8, 0), (0, 0, 1), 10)))
        self.assertFalse(gear_mesh.in_mesh(rack, gear((0, -13.5, 30), (0, 0, 1), 10)))
        self.assertFalse(gear_mesh.in_mesh(rack, gear((0, -13.5, 0), (1, 0, 0), 10)))

    def test_recorded_holes_of_the_old_gears(self):
        for part, axle, pin in (('3648a', 3, 4), ('3648b', 1, 4), ('6542a', 0, 1)):
            kinds = [c.kind for c in self.engine.mechanics.info(part).connectors]
            self.assertEqual((kinds.count('axle_hole'), kinds.count('pin_hole')), (axle, pin), part)


if __name__ == '__main__':
    unittest.main()
