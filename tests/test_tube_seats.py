import os
import tempfile
import unittest
from pathlib import Path

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.tube_seats import SOURCE, augment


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

    def test_part_without_tubes_is_unchanged(self):
        info = self.mechanics.info('3070b')
        self.assertIs(augment(self.mechanics.root, self.mechanics.service, info), info)


if __name__ == '__main__':
    unittest.main()
