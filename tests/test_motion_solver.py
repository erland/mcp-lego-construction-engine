"""The joint solver on mechanisms with known answers."""
from math import atan2, cos, degrees, radians, sin, sqrt
import unittest

from lego_engine.motion_solver import GROUND, Joint, Reach, State, solve

Z = (0, 0, 1)


class Solver(unittest.TestCase):
    def test_a_four_bar_linkage_carries_the_far_arm_the_same_angle(self):
        # Arms 0 and 2 stand on the ground 80 apart; bar 1 joins their ends.
        state = State([(0, 20, 0), (40, 40, 0), (80, 20, 0)])
        joints = [Joint('hinge', GROUND, 0, (0, 0, 0), Z), Joint('hinge', 0, 1, (0, 40, 0), Z),
                  Joint('hinge', 1, 2, (80, 40, 0), Z), Joint('hinge', GROUND, 2, (80, 0, 0), Z)]
        for angle in (10, 20, 30):
            state, failed = solve(state, joints, [], [], ('turn', joints[0], angle))
            self.assertIsNone(failed)
        for body, foot in ((0, 0), (2, 80)):
            end, _ = state.point(body, (foot, 40, 0))
            self.assertAlmostEqual(end[0], foot - 40 * sin(radians(30)), places=2)
            self.assertAlmostEqual(end[1], 40 * cos(radians(30)), places=2)

    def test_a_crank_pushes_a_piston_along_its_bore(self):
        crank, length = 20, 60
        state = State([(0, 10, 0), (0, 50, 0), (0, 80, 0)])
        joints = [Joint('hinge', GROUND, 0, (0, 0, 0), Z), Joint('hinge', 0, 1, (0, crank, 0), Z),
                  Joint('hinge', 1, 2, (0, crank + length, 0), Z),
                  Joint('slide', GROUND, 2, (0, 40, 0), (0, 1, 0), other=(0, 40, 0), low=-30, high=60)]
        for angle in range(15, 91, 15):
            state, failed = solve(state, joints, [], [], ('turn', joints[0], angle))
            self.assertIsNone(failed)
        top, _ = state.point(2, (0, crank + length, 0))
        self.assertAlmostEqual(top[0], 0, places=2)
        self.assertAlmostEqual(top[1], sqrt(length**2 - crank**2), places=2)

    def test_a_shock_or_a_braced_frame_refuses_what_it_cannot_follow(self):
        arm = Joint('hinge', GROUND, 0, (0, 0, 0), Z)
        spring = Reach(0, GROUND, (40, 0, 0), (40, 60, 0), 50, 60)
        state, failed = solve(State([(20, 0, 0)]), [arm], [], [spring], ('turn', arm, 40))
        self.assertIsNone(state)
        self.assertIn(('reach', 0), failed)
        brace = Joint('hinge', GROUND, 0, (40, 0, 0), Z)
        state, failed = solve(State([(20, 0, 0)]), [arm, brace], [], [], ('turn', arm, 10))
        self.assertIsNone(state)
        self.assertIn(('joint', 1), failed)

    def test_a_friction_joint_stays_and_a_smooth_one_turns(self):
        # Arm 0 and wheel 1 share an axis; only the angle between them is driven.
        state = State([(20, 0, 0), (0, 20, 0)])
        drive = Joint('hinge', 0, 1, (0, 0, 0), Z)
        for grip, most in ((1.0, 16), (10.0, 1)):
            joints = [Joint('hinge', GROUND, 0, (0, 0, 0), Z, grip=grip), drive,
                      Joint('hinge', GROUND, 1, (0, 0, 0), Z)]
            moved, failed = solve(state, joints, [], [], ('turn', drive, 30))
            self.assertIsNone(failed)
            end, _ = moved.point(0, (40, 0, 0))
            turned = degrees(atan2(end[1], end[0]))
            self.assertLessEqual(abs(turned), most)
            self.assertGreaterEqual(abs(turned), most - 2 if grip == 1.0 else 0)

    def test_a_shock_keeps_its_length_unless_something_pushes(self):
        state = State([(20, 0, 0), (0, 20, 0)])
        drive = Joint('hinge', 0, 1, (0, 0, 0), Z)
        joints = [Joint('hinge', GROUND, 0, (0, 0, 0), Z), drive, Joint('hinge', GROUND, 1, (0, 0, 0), Z)]
        spring = Reach(GROUND, 0, (40, 30, 0), (40, 0, 0), 10, 50)
        moved, failed = solve(state, joints, [], [spring], ('turn', drive, 30))
        self.assertIsNone(failed)
        end, _ = moved.point(0, (40, 0, 0))
        self.assertAlmostEqual(end[1], 0, delta=1)


if __name__ == '__main__':
    unittest.main()
