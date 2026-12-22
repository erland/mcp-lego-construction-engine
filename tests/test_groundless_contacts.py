"""The editor's virtual baseplate is not part of an engine model."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose, SpatialHash
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, ROTATIONS


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class GroundlessContactsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_partial_overhang_accepts_multiple_bottom_plates(self):
        e = Engine(self.mechanics)
        model = e.create_model()['model_id']
        e.seed_part(model, 0, '4282')
        options = e.find_placements(model, 1, '3795', placement_filter=PlacementFilter(
            position_ldu=(160, -8, 0), quarter_turns=[1]))
        self.assertEqual(len(options['candidates']), 1, options)
        anchor = e.add_part(model, 1, options['candidates'][0]['placement_id'])['instance_id']

        for revision, position in [(2, (170, 0, 0)), (3, (170, 0, 40))]:
            exact = e.diagnose_placement(model, revision, '3023b', position_ldu=position,
                                        rotation_ldraw=ROTATIONS[1], anchor_id=anchor)
            self.assertTrue(exact['valid'], exact)
            contacts = exact['evidence']['matched_connections']
            self.assertEqual(len(contacts), 2)
            self.assertEqual({c['instance_id'] for c in contacts}, {anchor})
            self.assertEqual({tuple(c['existing_position_ldu']) for c in contacts},
                             {(170, 0, position[2] - 10), (170, 0, position[2] + 10)})
            found = e.find_placements(model, revision, '3023b', anchor_id=anchor,
                placement_filter=PlacementFilter(position_ldu=position, quarter_turns=[1]))
            self.assertEqual(len(found['candidates']), 1, found)
            e.add_part(model, revision, found['candidates'][0]['placement_id'])

        # The occupied row and a previously mounted plate still collide.
        for position in [(150, 0, 0), (170, 0, 0)]:
            rejected = e.diagnose_placement(model, 4, '3023b', position_ldu=position,
                                           rotation_ldraw=ROTATIONS[1], anchor_id=anchor)
            self.assertFalse(rejected['valid'], rejected)
            self.assertIn('collision', rejected['reasons'])

    def test_physical_contacts_are_independent_of_world_height(self):
        for y in (-40, 0, 40):
            with self.subTest(y=y):
                index = SpatialHash()
                index.put(self.mechanics.placed('anchor', 0, '3795', Pose(
                    ROTATIONS[0], (0, y - 8, 0))))
                evidence = {}
                accepted = self.mechanics.check('3023b', Pose(ROTATIONS[0], (0, y, 10)),
                                                index, evidence=evidence)
                self.assertEqual(accepted, (('anchor',), 'verified', ('stud',), ()))
                self.assertEqual(len(evidence['matched_connections']), 2)
                # A floating part must never attach to virtual ground alone.
                self.assertEqual(self.mechanics.check('3023b', Pose(ROTATIONS[0], (100, y, 10)),
                                                       index)[0], ())


if __name__ == '__main__':
    unittest.main()
