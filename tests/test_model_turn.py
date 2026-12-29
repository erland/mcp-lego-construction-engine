"""Turning a whole model, and standing a first beam on its side."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import manual_build
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

QUARTER = [0, 0, 1, 0, 1, 0, -1, 0, 0]
OVER = [1, 0, 0, 0, 0, -1, 0, 1, 0]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ModelTurn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def test_a_first_beam_stands_with_its_holes_to_the_front(self):
        for part, standing in (('32524', True), ('32526', True), ('3700', False), ('3001', False)):
            with self.subTest(part=part):
                engine = Engine(self.mechanics)
                model = engine.create_model(owner='alice')['model_id']
                manual_build.seed(engine, model, 0, part, 16, owner='alice')
                piece = engine._model(model, owner='alice').pieces[0]
                if not standing:
                    self.assertEqual(piece.pose.rotation, (1, 0, 0, 0, 1, 0, 0, 0, 1))
                    continue
                info = self.mechanics.info(part)
                holes = [piece.pose.direction(c.axis) for c in info.connectors]
                self.assertEqual({tuple(abs(round(v)) for v in axis) for axis in holes}, {(0, 0, 1)})
                xs = [piece.pose.point(c.position)[0] for c in info.connectors]
                self.assertGreater(max(xs) - min(xs), 0)

    def test_the_whole_model_turns_with_its_slider_and_undo_puts_it_back(self):
        engine = Engine(self.mechanics)
        model = engine.create_model(owner='alice')['model_id']
        engine.seed_part(model, 0, '3001', owner='alice')
        engine.build_step(model, 1, [
            {'ref': 'top', 'part_id': '3001', 'color': 0, 'position_ldu': [20, -24, 0]}],
            dry_run=False, owner='alice')
        top = engine.inspect_model(model, owner='alice')['pieces'][1]['instance_id']
        engine.set_mechanism(model, 2, sliders=[{'instance_id': top, 'axis_ldraw': [1, 0, 0],
                                                 'min_ldu': 0, 'max_ldu': 20}], owner='alice')

        def state():
            found = engine.inspect_model(model, owner='alice')
            return ([(p['position_ldu'], p['rotation_ldraw'], len(p['contacts'])) for p in found['pieces']],
                    found['mechanism']['sliders'][0]['axis_ldraw'])

        before = state()
        revision = engine.inspect_model(model, owner='alice')['revision']
        turned = manual_build.turn_model(engine, model, revision, QUARTER, owner='alice')
        rows, axis = state()
        self.assertEqual(rows[1][0], (0.0, -24.0, -20.0))
        self.assertEqual(rows[1][2], before[0][1][2])
        self.assertEqual(tuple(axis), (0, 0, -1))
        engine.undo(model, turned['revision'], owner='alice')
        self.assertEqual(state(), before)
        revision = engine.inspect_model(model, owner='alice')['revision']
        manual_build.turn_model(engine, model, revision, OVER, owner='alice')
        self.assertEqual(state()[0][1][2], 1)
        with self.assertRaisesRegex(ValueError, 'Invalid rotation'):
            manual_build.turn_model(engine, model, revision + 1, [-1, 0, 0, 0, 1, 0, 0, 0, 1], owner='alice')
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            manual_build.turn_model(engine, model, revision + 1, QUARTER, owner='bob')


if __name__ == '__main__':
    unittest.main()
