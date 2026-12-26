import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from lego_engine import mold_inventory
from lego_engine.element_catalog import ldraw_color
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'LDRAW_ROOT is not set')
class TechnicPrimitivesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.data.name))

    @classmethod
    def tearDownClass(cls):
        cls.data.cleanup()

    def kinds(self, part):
        return Counter(c.kind for c in self.mechanics.info(part).connectors)

    def places(self, base, part):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, base, 4)
        return len(engine.find_placements(model, 1, part, 1)['candidates'])

    def test_holes_and_pins_drawn_from_other_primitives(self):
        for part, holes in (('32013', 1), ('32016', 2), ('32034', 2), ('4019', 1), ('6589', 1)):
            self.assertEqual(self.kinds(part)['axle_hole'], holes, part)
        for part, lengths in (('61332', [20, 20]), ('42924', [20, 40])):
            pins = [c for c in self.mechanics.info(part).connectors if c.kind == 'pin_friction']
            self.assertEqual(sorted(c.length for c in pins), lengths, part)
        # A part FormBlocks already reads gets nothing added.
        self.assertEqual(self.kinds('3705'), Counter(axle=1))
        self.assertEqual(self.kinds('2780'), Counter(pin_friction=2))

    def test_gears_connectors_and_pins_mount(self):
        for base, part in (('3705', '3647'), ('3705', '10928'), ('3705', '32270'), ('3705', '4019'),
                           ('3705', '32013'), ('32524', '61332'), ('32524', '42924')):
            self.assertTrue(self.places(base, part), f'{part} on {base}')

    def test_half_pin_and_sand_tyre_mount(self):
        # 61184 has no pin primitive; the tyre takes its seat from the rim it is assembled with.
        for base, part in (('32524', '61184'), ('56145', '61481'), ('61481', '56145')):
            self.assertTrue(self.places(base, part), f'{part} on {base}')
        self.assertEqual(self.kinds('61481'), Counter(tyre_bore=1))

    def test_previous_mold_stands_in_as_an_approximation(self):
        for part, earlier in (('49151', '18352'), ('65746', '48496')):
            reference = mold_inventory._previous_mold(self.mechanics, part)
            self.assertEqual((reference['ldraw_id'], reference['method']), (earlier, 'reviewed_previous_mold'))
        self.assertIsNone(mold_inventory._previous_mold(self.mechanics, '3001'))

    def test_pearl_titanium_is_ldraw_87(self):
        entry = {'color_name': 'Pearl Titanium', 'is_trans': 'False'}
        self.assertEqual(ldraw_color(self.mechanics, entry)[0], 87)

    def test_notched_axle_is_one_axle_in_an_axle_hole(self):
        axles = [c for c in self.mechanics.info('32062').connectors if c.kind == 'axle']
        self.assertEqual([c.length for c in axles], [40])
        self.assertIsNotNone(axles[0].ref)
        for base in ('32140', '6538a'):
            self.assertTrue(self.places(base, '32062'), base)

    def test_pins_enter_the_centre_hole_of_an_angle_connector(self):
        # The voxelizer closes this pin hole with a thin disc.
        for pin in ('61332', '2780', '3673'):
            self.assertTrue(self.places('32034', pin), pin)

    def test_pin_collar_sits_in_the_recess_of_the_hole(self):
        for part in ('24014', '41666', '32090'):
            self.assertTrue(self.places(part, '2780'), part)

    def test_search_offers_the_angled_axle_hole_both_ways(self):
        # No quarter turn lines an axle up with the angled hole of an angle connector.
        for base, part in (('32015', '32062'), ('32016', '32062'), ('32192', '32062'), ('32062', '32015')):
            engine = Engine(self.mechanics)
            model = engine.create_model()['model_id']
            engine.seed_part(model, 0, base, 4)
            rows = engine.find_placements(model, 1, part, 4)['candidates']
            self.assertTrue(any(.01 < abs(v) < .99 for row in rows for v in row['rotation_ldraw']), f'{part} on {base}')

    def test_axle_hole_does_not_excuse_an_offset_axle(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '3705', 4)
        turned = [0, 0, 1, 0, 1, 0, -1, 0, 0]  # The gear's hole along the axle.
        def valid(position):
            return engine.diagnose_placement(model, 1, '3647', 1, position_ldu=position,
                                             rotation_ldraw=turned)['valid']
        self.assertTrue(valid([0, 0, 0]))
        self.assertFalse(valid([0, 4, 0]))
        self.assertFalse(valid([0, 0, 4]))


if __name__ == '__main__':
    unittest.main()
