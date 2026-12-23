"""Arm fingers, doors, shutters, car roofs and windscreens as joints."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics

UPRIGHT = [1, 0, 0, 0, 1, 0, 0, 0, 1]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class PinHinges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def mounted(self, holder, leaf, position):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        base = engine.seed_part(model, 0, holder)['instance_id']
        found = engine.find_placements(model, 1, leaf, anchor_id=base, limit=64,
                                       placement_filter=PlacementFilter(position_ldu=position))
        chosen = next(c for c in found['candidates'] if list(c['rotation_ldraw']) == UPRIGHT)
        return engine, model, base, engine.add_part(model, 1, chosen['placement_id'])['instance_id']

    def swings(self, holder, leaf, position, free, blocked):
        engine, model, base, part = self.mounted(holder, leaf, position)
        for degrees, valid in [(d, True) for d in free] + [(d, False) for d in blocked]:
            with self.subTest(leaf=leaf, position=position, degrees=degrees):
                result = engine.swing_parts(model, 2, part, base, degrees, dry_run=True)
                self.assertEqual(result['valid'], valid, result)

    def test_a_door_opens_one_way_only(self):
        for leaf, x in (('60616a', -32), ('60621', -32), ('60623', -31)):
            self.swings('60596', leaf, (x, 0, 5), free=(-45, -90), blocked=(45, 90))

    def test_old_doors_hang_inside_their_frames(self):
        self.swings('4130', '4131', (-28, 8, -14), free=(45, 90), blocked=(-90, 180))
        self.swings('4071', '4072', (48, 84, -14.5), free=(-45,), blocked=(45, 90))

    def test_shutters_fold_back_from_the_window(self):
        self.swings('3853', '3856', (-40, 0, -12), free=(90, 135), blocked=())
        self.swings('3853', '3856', (40, 0, -12), free=(-90, -135), blocked=())

    def test_car_roof_and_windscreen_lift_from_their_holders(self):
        self.swings('4315', '4213', (0, 0, -50), free=(-45, -90), blocked=(135,))
        self.swings('4214', '4213', (0, -8, -30), free=(-45, -90), blocked=(45,))
        self.swings('4315', '960', (0, 4, -14), free=(-45, -90), blocked=(45,))

    def test_a_shutter_does_not_fit_a_door_frame(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        frame = engine.seed_part(model, 0, '60596')['instance_id']
        self.assertEqual(engine.find_placements(model, 1, '3856', anchor_id=frame, limit=64)['candidates'], [])

    def test_arm_pieces_turn_on_their_fingers(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        arm = engine.seed_part(model, 0, '3612')['instance_id']
        found = engine.find_placements(model, 1, '30231', anchor_id=arm, limit=64)
        part = engine.add_part(model, 1, found['candidates'][0]['placement_id'])['instance_id']
        for degrees in (-45, 45):
            self.assertTrue(engine.swing_parts(model, 2, part, arm, degrees, dry_run=True)['valid'])
        self.assertFalse(engine.swing_parts(model, 2, part, arm, 135, dry_run=True)['valid'])


if __name__ == '__main__':
    unittest.main()
