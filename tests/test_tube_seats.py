import os
import tempfile
import unittest
from pathlib import Path

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.tube_seats import PIN_SOURCE, SOURCE, augment


class TubeSeatTests(unittest.TestCase):
    """Seats beside an underside tube above the lowest plane of a part."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.folder.name))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def seats(self, part):
        return {c.position for c in self.mechanics.info(part).connectors if c.source == SOURCE}

    def test_mudguard_has_the_four_seats_under_its_studs(self):
        self.assertEqual(self.seats('98835'), {(x, 8, z) for x in (-10, 10) for z in (-20, 0)})

    def test_plates_mount_under_the_mudguard(self):
        engine = Engine(self.mechanics)
        for plate, position, contacts in (('3023', (0, 8, 0), 2), ('3022', (0, 8, -10), 4)):
            with self.subTest(plate=plate):
                model = engine.create_model(['98835', plate])['model_id']
                revision = engine.seed_part(model, 0, '98835')['revision']
                found = engine.diagnose_placement(model, revision, plate, position_ldu=position)
                self.assertTrue(found['valid'], found.get('reasons'))
                self.assertEqual(len(found['evidence']['matched_connections']), contacts)
                shifted = (position[0] + 4, position[1], position[2])
                self.assertFalse(engine.diagnose_placement(
                    model, revision, plate, position_ldu=shifted)['valid'])

    def test_pins_give_seats_under_the_studs_and_in_the_front_corners(self):
        found = {c.position for c in self.mechanics.info('52031').connectors if c.source == PIN_SOURCE}
        self.assertEqual(found, {(x, 8, 0) for x in (-30, -10, 10, 30)}
                                | {(-50, 16, -60), (50, 16, -60)})

    def test_plates_mount_on_pin_seats(self):
        engine = Engine(self.mechanics)
        model = engine.create_model(['52031', '3710', '3024'])['model_id']
        revision = engine.seed_part(model, 0, '52031')['revision']
        for plate, position, contacts in (('3710', (0, 8, 0), 4), ('3024', (50, 16, -60), 1),
                                          ('3024', (-50, 16, -60), 1)):
            with self.subTest(position=position):
                found = engine.diagnose_placement(model, revision, plate, position_ldu=position)
                self.assertTrue(found['valid'], found.get('reasons'))
                self.assertEqual(len(found['evidence']['matched_connections']), contacts)
        # One rib alone does not grip a stud in the row without pins.
        self.assertFalse(engine.diagnose_placement(
            model, revision, '3024', position_ldu=(10, 8, -20))['valid'])

    def test_voxel_seam_does_not_block_parts_under_the_studs(self):
        engine = Engine(self.mechanics)
        model = engine.create_model(['61484', '3710', '3020', '3795'])['model_id']
        revision = engine.seed_part(model, 0, '61484')['revision']
        for plate, position in (('3710', (0, 8, 0)), ('3020', (0, 8, -10))):
            with self.subTest(plate=plate):
                found = engine.diagnose_placement(model, revision, plate, position_ldu=position)
                self.assertTrue(found['valid'], found.get('reasons'))
                self.assertEqual(len(found['evidence']['matched_connections']), 4)
        # Six studs wide does not fit between the side walls.
        self.assertFalse(engine.diagnose_placement(
            model, revision, '3795', position_ldu=(0, 8, -10))['valid'])

    def test_part_without_tubes_is_unchanged(self):
        info = self.mechanics.info('3070b')
        self.assertIs(augment(self.mechanics.root, self.mechanics.service, info), info)


if __name__ == '__main__':
    unittest.main()
