"""Engine pistons in their cylinders, and the CV joint."""
from math import cos, radians, sin
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

UPRIGHT = [1, 0, 0, 0, 1, 0, 0, 0, 1]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class EngineAndCvTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def model(self, part):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'a', 'part_id': part, 'color': 0}], dry_run=False)
        return engine, model

    def piston(self, engine, model, height, rotation=UPRIGHT, x=0):
        return engine.diagnose_placement(model, 1, '2851', position_ldu=[x, height, 0], rotation_ldraw=rotation)

    def test_a_piston_stands_anywhere_along_its_travel(self):
        for head in ('2850a', '2850b'):
            engine, model = self.model(head)
            for height in (12, 19, 26, 40):
                with self.subTest(head=head, height=height):
                    self.assertTrue(self.piston(engine, model, height)['valid'])

    def test_a_piston_keeps_to_the_bore_the_right_way_up(self):
        engine, model = self.model('2850b')
        upside_down = [1, 0, 0, 0, -1, 0, 0, 0, -1]
        for height, rotation, x in ((8, UPRIGHT, 0), (44, UPRIGHT, 0), (26, UPRIGHT, 4), (26, upside_down, 0)):
            with self.subTest(height=height, rotation=rotation, x=x):
                self.assertFalse(self.piston(engine, model, height, rotation, x)['valid'])

    def test_the_connecting_rod_hangs_in_the_piston_also_aslant(self):
        engine, model = self.model('2850b')
        engine.build_step(model, 1, [{'ref': 'p', 'part_id': '2851', 'color': 0, 'position_ldu': [0, 20, 0],
                                      'rotation_ldraw': UPRIGHT}], dry_run=False)
        found = engine.find_placements(model, 2, '2852', color=0)['candidates']
        self.assertIn((0, 60, 0), [candidate['position_ldu'] for candidate in found])
        # The crank carries the big end 10 LDU to one side.
        angle = radians(14.5)
        rotation = [cos(angle), -sin(angle), 0, sin(angle), cos(angle), 0, 0, 0, 1]
        position = [-40 * sin(angle), 20 + 40 * cos(angle), 0]
        self.assertTrue(engine.diagnose_placement(model, 2, '2852', position_ldu=position,
                                                  rotation_ldraw=rotation)['valid'])

    def test_the_cv_joint_takes_its_driver_from_either_side(self):
        for first, second in (('92906', '32494'), ('32494', '92906')):
            with self.subTest(first=first):
                engine, model = self.model(first)
                found = engine.find_placements(model, 1, second, color=0)['candidates']
                self.assertIn((0, 0, 0), [candidate['position_ldu'] for candidate in found])
        # Balls of other sizes do not fit the cup.
        for ball in ('6628', '32474'):
            engine, model = self.model('92906')
            found = engine.find_placements(model, 1, ball, color=0)['candidates']
            self.assertFalse([c for c in found if c['checks'].get('ball_contact') == 'verified'])


if __name__ == '__main__':
    unittest.main()
