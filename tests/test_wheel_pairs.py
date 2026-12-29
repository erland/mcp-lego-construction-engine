"""Wheels and tyres that an official LDraw assembly puts together."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class WheelPairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def placements(self, rim, tyre):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'rim', 'part_id': rim, 'color': 0}], dry_run=False)
        found = engine.find_placements(model, 1, tyre, color=0)['candidates']
        if found:
            engine.add_part(model, 1, found[0]['placement_id'])
        return found

    def test_pairs_whose_seats_do_not_fit_mount_where_ldraw_puts_them(self):
        # Seats read differently, not read at all, and a tyre set off the rim's middle.
        for rim, tyre, offset in (('56145', '44309', 0), ('2695', '2696', 0), ('37383', '23799', 26.4)):
            with self.subTest(rim=rim):
                found = self.placements(rim, tyre)
                self.assertTrue(found)
                for candidate in found:
                    self.assertAlmostEqual(sum(v * v for v in candidate['position_ldu'])**.5, offset, 2)

    def test_printed_rim_takes_the_tyres_of_its_mould(self):
        self.assertTrue(self.placements('37383p01', '23799'))

    def test_a_tyre_of_another_pair_is_refused(self):
        for rim, tyre in (('2695', '44309'), ('56145', '2696'), ('49294', '2696')):
            with self.subTest(rim=rim, tyre=tyre):
                self.assertEqual(self.placements(rim, tyre), [])

    def test_only_the_official_pose_is_accepted(self):
        def stands(tyre, position, rim='56145'):
            return self.mechanics.official_wheel_pose(
                f'{tyre}.dat', Pose.from_ldraw(position, IDENTITY), f'{rim}.dat', Pose.from_ldraw((0, 0, 0), IDENTITY))
        self.assertTrue(stands('44309', (0, 0, 0)))
        self.assertFalse(stands('44309', (0, 0, 4)))
        self.assertFalse(stands('44309', (4, 0, 0)))
        self.assertFalse(stands('2696', (0, 0, 0)))


if __name__ == '__main__':
    unittest.main()
