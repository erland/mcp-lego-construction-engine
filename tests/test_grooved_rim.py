"""A rim whose grooves take the tyre's beads keeps its seat at the tyre's radius."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import city_wheels
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class GroovedRimTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_tyre_mounts_on_its_official_rim(self):
        for part in ('49294', '56907'):
            seat = self.mechanics.wheel_profile(part)
            self.assertEqual((seat.radius, seat.half_width, seat.lip_start), (70, 42, 38), part)
        for first, second in (('49294', '56907'), ('56907', '49294')):
            with self.subTest(first=first):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                engine.build_step(model, 0, [{'ref': 'a', 'part_id': first, 'color': 0}], dry_run=False)
                found = engine.find_placements(model, 1, second, color=0)['candidates']
                self.assertTrue(found)
                engine.add_part(model, 1, found[0]['placement_id'])

    def test_only_a_centred_tyre_that_fills_the_grooves_moves_the_seat(self):
        root = self.mechanics.root / 'parts'
        rim = city_wheels.radial_seat(root / '49294.dat', is_tyre=False)
        tyre = self.mechanics.wheel_profile('56907')
        self.assertIsNotNone(city_wheels.grooved_rim_seat(rim, tyre, 0))
        self.assertIsNone(city_wheels.grooved_rim_seat(rim, tyre, 2))
        # A tyre that does not reach into these grooves proves nothing.
        other = city_wheels.RadialSeat(rim.radius, rim.half_width - 1, rim.lip_start - 1)
        self.assertIsNone(city_wheels.grooved_rim_seat(other, tyre, 0))


if __name__ == '__main__':
    unittest.main()
