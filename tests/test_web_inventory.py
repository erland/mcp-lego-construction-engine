"""The portal's single parts table: one row per part and color."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lego_engine import web_inventory
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


class WebInventoryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(directory.name)))

    def build(self, **options):
        model = self.engine.create_model(owner='a', **options)['model_id']
        self.engine.seed_part(model, 0, '3020', color=4, owner='a')
        return model

    def rows(self, model, **options):
        return {(r['number'], r['color']): (r['used'], r['remaining'])
                for r in web_inventory.lots(self.engine, model, owner='a', **options)}

    def test_color_stock_lists_mounted_and_remaining_lots(self):
        model = self.build(color_inventory=[{'part_id': '3020', 'color': 4, 'quantity': 1},
                                            {'part_id': '3024', 'color': 14, 'quantity': 3}])
        self.assertEqual(self.rows(model), {('3020', 4): (1, 0), ('3024', 14): (0, 3)})
        html = web_inventory.table(web_inventory.lots(self.engine, model, owner='a'), stock=True)
        self.assertIn('data-used="0" data-remaining="3"', html)
        self.assertIn('value="remaining"', html)

    def test_part_stock_and_unlimited(self):
        self.assertEqual(self.rows(self.build(inventory={'3020': 2, '3024': 1})),
                         {('3020', None): (1, 1), ('3024', None): (0, 1)})
        model = self.build()
        self.assertEqual(self.rows(model), {('3020', 4): (1, None)})
        html = web_inventory.table(web_inventory.lots(self.engine, model, owner='a'), stock=False)
        self.assertNotIn('Kvar', html)
        self.assertIn('Red', html)

    def test_selected_instances_and_other_owner(self):
        model = self.build(inventory={'3020': 2})
        self.assertEqual(self.rows(model, instance_ids=set()), {})
        with self.assertRaises(ValueError):
            web_inventory.lots(self.engine, model, owner='b')

    def test_approximate_geometry_is_marked_in_the_row(self):
        row = {'number': '1<2', 'name': 'x', 'color': 4, 'color_name': 'Red', 'hex': '#B40000',
               'image_id': '3020.dat', 'reference': '3020.dat', 'used': 1, 'total': None, 'remaining': None}
        html = web_inventory.table([row], stock=False)
        self.assertIn('<strong>1&lt;2</strong> ≈', html)
        self.assertIn('LDraw-referens: 3020.dat', html)
