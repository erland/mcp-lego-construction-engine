"""The record that scripts/catalog-connectors.py compares against."""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import unittest

script = Path(__file__).resolve().parent.parent / 'scripts' / 'catalog-connectors.py'
spec = spec_from_file_location('catalog_connectors', script)
catalog = module_from_spec(spec)
spec.loader.exec_module(catalog)


class CatalogRecordTests(unittest.TestCase):
    rows = {'3024': ['anti_stud grid 0,1,0 0,8,0', 'stud stud.dat 0,-1,0 0,0,0'], '2': []}

    def test_record_round_trips(self):
        self.assertEqual(catalog.read(catalog.write(self.rows)), self.rows)

    def test_every_kind_of_difference_is_reported(self):
        after = {'3024': ['anti_stud grid 0,1,0 0,8,10', 'stud stud.dat 0,-1,0 0,0,0'], 'new': []}
        changes = catalog.compare(self.rows, after)
        self.assertEqual(changes['3024'], (['anti_stud grid 0,1,0 0,8,10'], ['anti_stud grid 0,1,0 0,8,0']))
        self.assertEqual(set(changes), {'3024', '2', 'new'})
        self.assertEqual(catalog.compare(self.rows, self.rows), {})

    def test_shards_cover_every_part_once(self):
        for part in ('3024', '98835', '52031', 'x'):
            with self.subTest(part=part):
                self.assertEqual(sum(catalog.in_shard(part, (n, 4)) for n in range(1, 5)), 1)

    @unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
    def test_added_seats_are_tried_with_a_plate(self):
        catalog.start()
        seats = catalog.seats(catalog.describe('52031')[1])
        self.assertIn((50, 16, -60), seats)
        self.assertEqual(catalog.mount(('52031', [(50, 16, -60), (10, 8, -20)])),
                         ('52031', ['mounted', 'no_free_contact']))


if __name__ == '__main__':
    unittest.main()
