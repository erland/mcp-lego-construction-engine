"""Following a drive train from one gear through axles, joints and meshes."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import drivetrain
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

ALONG_Z = [1, 0, 0, 0, 1, 0, 0, 0, 1]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class DriveTrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def built(self, seed, rows):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, seed, color=0)
        step = engine.build_step(model, 1, rows, dry_run=False)
        self.assertTrue(step['valid'], step)
        ids = [p['instance_id'] for p in engine.inspect_model(model)['pieces']]
        return engine, engine._model(model), ids

    def test_gears_and_axles_turn_together_and_a_round_hole_passes_nothing(self):
        # Two shafts in mesh; a beam that only bears the first one in a round hole.
        across = [0, 0, 1, 0, 1, 0, -1, 0, 0]  # Turns an axis along Z to lie along X.

        def row(ref, part, position, rotation=across):
            return {'ref': ref, 'part_id': part, 'color': 0, 'position_ldu': position,
                    'rotation_ldraw': rotation, 'loose': True}
        engine, model, ids = self.built('3705', [
            row('gear', '3647', [0, 0, 0]), row('other', '3647', [0, 20, 0]),
            row('shaft', '3705', [0, 20, 0], ALONG_Z), row('beam', '3700', [30, -10, 0]),
            row('spare', '3647', [200, 0, 0])])
        axle, gear, other, shaft, beam, spare = ids
        self.assertEqual(drivetrain.chain(engine, model, gear), [axle, gear, other, shaft])
        self.assertEqual(drivetrain.chain(engine, model, shaft), [axle, gear, other, shaft])
        self.assertEqual(drivetrain.chain(engine, model, beam), [beam])
        self.assertEqual(drivetrain.chain(engine, model, spare), [spare])
        self.assertEqual(drivetrain.describe(engine, model, axle)['gears'], 2)
        self.assertEqual(drivetrain.describe(engine, model, axle)['axles'], 2)
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            drivetrain.chain(engine, model, 'nothing')

    def test_a_differential_passes_rotation_from_its_ring_to_both_axles(self):
        across = [0, 0, 1, 0, 1, 0, -1, 0, 0]
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '64179')

        def place(rows):
            revision = engine.inspect_model(model)['revision']
            step = engine.build_step(model, revision, rows, dry_run=False)
            self.assertTrue(step['valid'], step)

        def row(part, position, rotation=ALONG_Z):
            return {'part_id': part, 'color': 0, 'position_ldu': position, 'rotation_ldraw': rotation}
        place([{'ref': 'right', **row('3705', [50, 0, 0])}, {'ref': 'left', **row('3705', [-50, 0, 0])},
               {'ref': 'case', **row('62821', [0, 0, 0], across)},
               {'ref': 'drive', **row('3705', [0, 0, 65], across)},
               {'ref': 'pinion', **row('32269', [0, 0, 35])}])
        for part in ('6589', '6589', '6589'):
            revision = engine.inspect_model(model)['revision']
            found = engine.find_placements(model, revision, part, color=0, limit=8)['candidates']
            engine.add_part(model, revision, found[0]['placement_id'])
        pieces = engine.inspect_model(model)['pieces']
        parts = {p['instance_id']: p['part_id'] for p in pieces}
        start = next(key for key, part in parts.items() if part == '32269')
        turning = sorted(parts[key] for key in drivetrain.chain(engine, engine._model(model), start))
        self.assertEqual(turning, ['32269', '3705', '3705', '3705', '62821', '6589', '6589', '6589'])

    def test_a_driving_ring_takes_the_clutch_gear_only_when_pushed_into_it(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '18948', color=0)
        step = engine.build_step(model, 1, [
            {'ref': 'ring', 'part_id': '18947', 'color': 0, 'position_ldu': [0, 0, 0], 'rotation_ldraw': ALONG_Z,
             'loose': True},
            {'ref': 'clutch', 'part_id': '18946', 'color': 0, 'position_ldu': [0, 0, 38],
             'rotation_ldraw': ALONG_Z, 'loose': True}], dry_run=False)
        self.assertTrue(step['valid'], step)
        joiner, ring, clutch = [p['instance_id'] for p in engine.inspect_model(model)['pieces']]
        self.assertEqual(drivetrain.chain(engine, engine._model(model), ring), [joiner, ring])
        engine.set_mechanism(model, 2, fixed=[joiner], sliders=[{'instance_id': ring, 'axis_ldraw': [0, 0, 1],
                                                 'min_ldu': -10, 'max_ldu': 10}])
        revision = engine.inspect_model(model)['revision']
        slid = engine.swing_parts(model, revision, ring, slide_ldu=8, dry_run=False)
        self.assertTrue(slid['valid'], slid)
        self.assertEqual(drivetrain.chain(engine, engine._model(model), ring), [joiner, ring, clutch])


if __name__ == '__main__':
    unittest.main()
