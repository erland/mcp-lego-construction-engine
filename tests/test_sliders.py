"""Declared sliding joints: a rack carries what hangs on it, within its travel."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

# A towball pin turned so that its local +X points down, into a pin hole.
DOWN = [0, -1, 0, 1, 0, 0, 0, 0, 1]


def rack(low=-20, high=20, axis=(1, 0, 0)):
    return {'axis_ldraw': list(axis), 'min_ldu': low, 'max_ldu': high}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class Sliders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        """A rack with a towball pin in each end hole."""
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        self.e.seed_part(self.m, 0, '87761')
        step = self.e.build_step(self.m, 1, [
            {'ref': name, 'part_id': '6628', 'color': 0, 'position_ldu': [x, -10, 0],
             'rotation_ldraw': DOWN} for name, x in (('left', -60), ('right', 60))], dry_run=False)
        self.assertTrue(step['valid'], step)
        self.rack, self.left, self.right = self.ids()

    def ids(self):
        return [p['instance_id'] for p in self.e.inspect_model(self.m)['pieces']]

    def revision(self):
        return self.e.inspect_model(self.m)['revision']

    def declare(self, fixed=(), **travel):
        return self.e.set_mechanism(self.m, self.revision(), fixed, [{'instance_id': self.rack, **rack(**travel)}])

    def slide(self, amount, **options):
        return self.e.swing_parts(self.m, self.revision(), self.rack, slide_ldu=amount, **options)

    def positions(self):
        return [p['position_ldu'][0] for p in self.e.inspect_model(self.m)['pieces']]

    def test_the_rack_carries_its_balls_within_its_travel_and_undo_returns_it(self):
        self.declare()
        moved = self.slide(15)
        self.assertEqual((moved['applied'], moved['offset_ldu'], moved['carried_instance_ids']),
                         (True, 15.0, [self.left, self.right]), moved)
        self.assertEqual(self.positions(), [15, -45, 75])
        self.assertEqual(self.e.inspect_model(self.m)['mechanism']['sliders'][0]['offset_ldu'], 15.0)
        refused = self.slide(10)
        self.assertEqual((refused['diagnostic']['reason'], refused['diagnostic']['offset_ldu']),
                         ('beyond_travel', 15.0))
        self.assertTrue(self.slide(-35, dry_run=True)['valid'])
        # Declaring the same slider again keeps its zero point; a new travel moves it.
        self.declare()
        self.assertEqual(self.e.inspect_model(self.m)['mechanism']['sliders'][0]['offset_ldu'], 15.0)
        self.e.undo(self.m, self.revision())
        self.assertEqual(self.positions(), [0, -60, 60])
        self.declare(low=-5)
        self.assertEqual(self.e.inspect_model(self.m)['mechanism']['sliders'][0]['offset_ldu'], 0.0)

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, 'on_instance_id'):
            self.e.swing_parts(self.m, self.revision(), self.rack)
        self.assertEqual(self.slide(5)['diagnostic']['reason'], 'not_a_slider')
        self.declare(fixed=[self.left])
        held = self.e.swing_parts(self.m, self.revision(), self.rack, slide_ldu=5)
        # The rack may rub the fixed pin, but the pin in its hole then stays behind.
        self.assertEqual(held['diagnostic']['reason'], 'collision', held)
        # A carried part that holds on to a fixed one would be torn off it.
        self.e.set_mechanism(self.m, self.revision(), [self.right],
                             [{'instance_id': self.left, **rack()}])
        torn = self.e.swing_parts(self.m, self.revision(), self.left, slide_ldu=5)
        self.assertEqual((torn['diagnostic']['reason'], torn['diagnostic']['held_instance_ids']),
                         ('held_by_fixed_part', [self.rack]))
        for bad in ({'low': 5}, {'low': 0, 'high': 0}, {'axis': (0, 0, 0)}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.declare(**bad)
        with self.assertRaisesRegex(ValueError, 'not fixed'):
            self.declare(fixed=[self.rack])

    def test_the_declaration_is_saved_and_copied(self):
        self.declare()
        model = self.e._model(self.m)
        self.assertEqual(self.e._restore(None, 0, self.e._snapshot(model)).sliders, model.sliders)
        copy = self.e.duplicate_model(self.m, self.revision())['model_id']
        rows = self.e.inspect_model(copy)
        self.assertEqual(rows['mechanism']['sliders'][0]['instance_id'], rows['pieces'][0]['instance_id'])


class SlidersMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_declare_and_slide(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='87761')
        part = (await call('inspect_model', **ref))['pieces'][0]['instance_id']
        await call('set_mechanism', **ref, expected_revision=1, sliders=[{'instance_id': part, **rack()}])
        moved = await call('swing_parts', **ref, expected_revision=2, instance_id=part, slide_ldu=-10)
        self.assertEqual((moved['applied'], moved['offset_ldu']), (True, -10.0), moved)


if __name__ == '__main__':
    unittest.main()
