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

    def started(self, seed):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, seed, color=0)
        return engine, model

    def mount(self, engine, model, part, pick=lambda candidate: candidate['contacts']):
        revision = engine.inspect_model(model)['revision']
        found = engine.find_placements(model, revision, part, color=0, limit=64)['candidates']
        engine.add_part(model, revision, next(c for c in found if pick(c))['placement_id'])

    def loose(self, engine, model, part, position, rotation=ALONG_Z, **extra):
        revision = engine.inspect_model(model)['revision']
        step = engine.build_step(model, revision, [
            {'ref': 'x', 'part_id': part, 'color': 0, 'position_ldu': position, 'rotation_ldraw': rotation,
             'loose': True, **extra}], dry_run=False)
        self.assertTrue(step['valid'], step)

    def turns(self, engine, model):
        """The parts that turn with the first one, and those that do not."""
        pieces = engine.inspect_model(model)['pieces']
        found = drivetrain.chain(engine, engine._model(model), pieces[0]['instance_id'])
        return ([p['part_id'] for p in pieces if p['instance_id'] in found],
                [p['part_id'] for p in pieces if p['instance_id'] not in found])

    def test_a_universal_joint_passes_rotation_on_straight_and_bent(self):
        along_x = [0, 0, -1, 0, 1, 0, 1, 0, 0]
        for bend in (None, [20, 0]):
            with self.subTest(bend=bend):
                engine, model = self.started('3705')
                self.loose(engine, model, '61903', [50, 0, 0], along_x, **({'bend_deg': bend} if bend else {}))
                self.mount(engine, model, '3705', lambda c: c['position_ldu'][0] > 60)
                self.assertEqual(self.turns(engine, model), (['3705', '61903', '3705'], []))

    def test_a_cv_joint_passes_rotation_through_its_ball(self):
        engine, model = self.started('92906')
        self.mount(engine, model, '32494')
        self.mount(engine, model, '3705')
        self.assertEqual(self.turns(engine, model), (['92906', '32494', '3705'], []))

    def test_a_tyre_turns_with_its_rim_and_an_axle_in_a_cross_hole(self):
        for rim, tyre in (('56145', '44309'), ('2695', '2696')):
            with self.subTest(rim=rim):
                engine, model = self.started(rim)
                self.mount(engine, model, tyre)
                self.assertEqual(self.turns(engine, model), ([rim, tyre], []))
        engine, model = self.started('56145')
        self.mount(engine, model, '44309')
        self.mount(engine, model, '3705')
        self.assertEqual(self.turns(engine, model), (['56145', '44309', '3705'], []))

    def test_a_worm_and_a_rack_are_followed_through_their_teeth(self):
        across = [0, 0, 1, 0, 1, 0, -1, 0, 0]
        engine, model = self.started('4716')
        self.loose(engine, model, '3648b', [0, 40, 0], across)
        self.mount(engine, model, '3705')  # Into the worm.
        self.mount(engine, model, '32073')  # Into one of the wheel's round holes, which it may turn in.
        self.assertEqual(self.turns(engine, model), (['4716', '3648b', '3705'], ['32073']))

        engine, model = self.started('3743')
        self.loose(engine, model, '3647', [0, -13.5, 0])
        self.loose(engine, model, '3705', [0, -13.5, 0], across)
        self.assertEqual(self.turns(engine, model), (['3743', '3647', '3705'], []))

if __name__ == '__main__':
    unittest.main()
