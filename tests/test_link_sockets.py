"""Tow ball sockets of Technic links: recovered from LDraw and usable with a ball."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class LinkSocketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_each_end_of_a_link_is_a_socket_and_nothing_else(self):
        for part, length in (('2739a', 100), ('32005', 100), ('4514', 100), ('5996', 140), ('6610', 60)):
            with self.subTest(part=part):
                connectors = self.mechanics.info(part).connectors
                self.assertEqual([(c.kind, c.position) for c in connectors],
                                 [('ball_socket', (0, 0, 0)), ('ball_socket', (0, 0, length))])
                self.assertEqual(self.mechanics.capabilities(part), ('ball_socket',))

    def test_a_link_joins_two_balls_and_swings_on_one(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'ball', 'part_id': '6628', 'color': 4}], dry_run=False)
        link = engine.find_placements(model, 1, '32005', color=72)['candidates'][0]
        engine.add_part(model, 1, link['placement_id'])
        ball, rod = [p['instance_id'] for p in engine.inspect_model(model)['pieces']]
        self.assertTrue(engine.swing_parts(model, 2, rod, ball, 40, axis_ldraw=[1, 0, 0],
                                           dry_run=True)['valid'])
        second = engine.find_placements(model, 2, '6628', color=4)['candidates']
        self.assertTrue(second)
        engine.add_part(model, 2, second[0]['placement_id'])
        self.assertEqual(len(engine.inspect_model(model)['pieces']), 3)

    def test_a_ball_does_not_seat_midway_along_a_link(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.build_step(model, 0, [{'ref': 'link', 'part_id': '32005', 'color': 72}], dry_run=False)
        found = engine.find_placements(model, 1, '6628', color=4)['candidates']
        self.assertTrue(found)
        # The ball centre is 10 LDU along the pin; every seat is at an end of the link.
        for candidate in found:
            pose = candidate['position_ldu']
            self.assertTrue(any(abs(sum((a - b)**2 for a, b in zip(pose, (0, 0, end)))**.5 - 10) < .01
                                for end in (0, 100)), pose)


if __name__ == '__main__':
    unittest.main()
