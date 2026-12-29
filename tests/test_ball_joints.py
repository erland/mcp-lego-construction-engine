"""Balls and ball sockets recovered from LDraw, and joining them."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class BallJointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def balls(self, part, kind='ball'):
        return [(tuple(round(v, 1) for v in c.position), round(c.length, 1))
                for c in self.mechanics.info(part).connectors if c.kind == kind]

    def mounted(self, first, second):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'a', 'part_id': first, 'color': 4}], dry_run=False)
        found = engine.find_placements(model, 1, second, color=72)['candidates']
        if found:
            engine.add_part(model, 1, found[0]['placement_id'])
        return engine, model, found

    def test_each_end_of_a_link_is_a_socket_and_nothing_else(self):
        for part, length in (('2739a', 100), ('32005', 100), ('4514', 100), ('5996', 140), ('6610', 60)):
            with self.subTest(part=part):
                connectors = self.mechanics.info(part).connectors
                self.assertEqual([(c.kind, c.position) for c in connectors],
                                 [('ball_socket', (0, 0, 0)), ('ball_socket', (0, 0, length))])
                self.assertEqual(self.mechanics.capabilities(part), ('ball_socket',))

    def test_the_larger_joint_balls_are_read_from_their_spheres(self):
        self.assertEqual(self.balls('32474'), [((0, 0, 0), 12.8)])
        self.assertEqual(sorted(self.balls('17114')), [((-40, 10, 0), 12.8), ((40, 10, 0), 12.8)])
        # A dome of castor size is no ball.
        self.assertEqual(self.balls('685'), [])

    def test_the_arm_keeps_its_holes_and_gains_its_socket(self):
        kinds = [c.kind for c in self.mechanics.info('57515').connectors]
        # Five pin holes, one of them running through both sides of the fork.
        self.assertEqual((kinds.count('pin_hole'), kinds.count('axle_hole')), (4, 2))
        self.assertEqual(self.balls('57515', 'ball_socket'), [((0, 0, -100), 8)])

    def test_every_recorded_socket_takes_its_ball_from_either_side(self):
        for socket, ball in (('32005', '6628'), ('57515', '6628'), ('57910', '32474'), ('62712', '32474'),
                             ('67696', '32474'), ('92013', '32474'), ('32172', '32474'), ('62712', '57909'),
                             ('92911', '99948'), ('92911', '92910'),
                             ('39370', '52629')):
            for first, second in ((socket, ball), (ball, socket)):
                with self.subTest(first=first, second=second):
                    self.assertTrue(self.mounted(first, second)[2])

    def test_a_ball_of_another_size_does_not_fit(self):
        for socket, ball in (('32005', '32474'), ('62712', '6628'), ('92911', '32474')):
            with self.subTest(socket=socket, ball=ball):
                self.assertEqual(self.mounted(socket, ball)[2], [])

    def test_a_link_joins_two_balls_and_swings_on_one(self):
        engine, model, _ = self.mounted('6628', '32005')
        ball, rod = [p['instance_id'] for p in engine.inspect_model(model)['pieces']]
        self.assertTrue(engine.swing_parts(model, 2, rod, ball, 40, axis_ldraw=[1, 0, 0],
                                           dry_run=True)['valid'])
        second = engine.find_placements(model, 2, '6628', color=4)['candidates']
        self.assertTrue(second)
        engine.add_part(model, 2, second[0]['placement_id'])
        self.assertEqual(len(engine.inspect_model(model)['pieces']), 3)

    def test_a_ball_does_not_seat_midway_along_a_link(self):
        found = self.mounted('32005', '6628')[2]
        self.assertTrue(found)
        # The ball centre is 10 LDU along the pin; every seat is at an end of the link.
        for candidate in found:
            pose = candidate['position_ldu']
            self.assertTrue(any(abs(sum((a - b)**2 for a, b in zip(pose, (0, 0, end)))**.5 - 10) < .01
                                for end in (0, 100)), pose)


if __name__ == '__main__':
    unittest.main()
