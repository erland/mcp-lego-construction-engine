"""Test driving a car's steering and suspension from its own contacts."""
import os
from math import acos, degrees
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine import manual_build, motion
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

from test_linkage import steering

# ref, part, position and how it is turned.
CAR = """
frameL 32278 0,0,0 0
p1 2780 0,10,-120 D
front 32525 40,20,-120 1
p2 2780 80,10,-120 D
frameR 32278 80,0,0 0
p3 2780 0,10,0 D
p4 2780 80,10,0 D
diff 64179 40,20,60 0
p5 2780 0,10,120 D
p6 2780 80,10,120 D
p7 2780 0,-10,100 D
p8 2780 80,-10,100 D
tower 64179 40,-60,100 T
mid 44294 40,20,20 0
armL 32526 -20,20,20 D
armR 32526 100,20,20 D
q1 2780 -30,20,100 0
q2 2780 110,20,100 0
q3 2780 -30,-80,100 0
q4 2780 110,-80,100 0
shockL 76537 -40,-80,100 1
shockR 76537 120,-80,100 1
axL 3706 -60,60,100 0
axR 3706 140,60,100 0
bL 32123b -5,60,100 1
bR 32123b 85,60,100 1
hubRL 92909 -120,60,100 1
hubRR 92909 200,60,100 3
kpL 3705 -60,40,-120 D
kpR 3705 140,40,-120 D
u1 3713 -60,40,-120 X
u2 3713 140,40,-120 X
knL 42003 -60,60,-120 X
knR 42003 140,60,-120 X
v1 32123b -60,75,-120 X
v2 32123b 140,75,-120 X
v3 32123b -60,5,-120 X
v4 32123b 140,5,-120 X
t1 2780 -60,50,-100 D
t2 2780 140,50,-100 D
tie 32525 40,40,-100 1
t3 2780 40,50,-100 D
crank 32140 40,60,-120 0
column 3707 40,-10,-120 D
cb 3713 40,0,-120 X
wheel 2741 40,-80,-120 0
sL 4519 -80,60,-140 0
sR 4519 160,60,-140 0
w1 32123b -75,60,-140 1
w2 32123b 155,60,-140 1
hubFL 92909 -115,60,-140 1
hubFR 92909 195,60,-140 3
"""
TURNS = {'0': None, '1': [0, 0, 1, 0, 1, 0, -1, 0, 0], '3': [0, 0, -1, 0, 1, 0, 1, 0, 0],
         'D': [0, -1, 0, 1, 0, 0, 0, 0, 1], 'X': [1, 0, 0, 0, 0, -1, 0, 1, 0], 'T': [0, 0, 1, 1, 0, 0, 0, 1, 0]}
FIXED = ('frameL', 'frameR', 'front', 'diff', 'tower', 'mid')


def build(mechanics, rows, engine=None):
    """An engine, a model of the rows and the instance id of each ref."""
    engine = engine or Engine(mechanics)
    model = engine.create_model(owner='alice')['model_id']
    engine.seed_part(model, 0, rows[0]['part_id'], color=0, owner='alice')
    for start in range(1, len(rows), 16):
        revision = engine.inspect_model(model, owner='alice')['revision']
        step = engine.build_step(model, revision, rows[start:start + 16], dry_run=False, owner='alice')
        assert step['valid'], step
    pieces = engine.inspect_model(model, owner='alice')['pieces']
    return engine, model, {row['ref']: piece['instance_id'] for row, piece in zip(rows, pieces)}


def car():
    rows = []
    for line in CAR.strip().split('\n'):
        ref, part, position, turn = line.split()
        rows.append({'ref': ref, 'part_id': part, 'color': 0,
                     'position_ldu': [float(v) for v in position.split(',')],
                     **({'rotation_ldraw': TURNS[turn]} if TURNS[turn] else {}),
                     **({'compression_ldu': 10} if part == '76537' else {})})
    return rows


def angle(before, after):
    """Degrees between two row-major rotations."""
    trace = sum(a * b for a, b in zip(before, after))
    return degrees(acos(max(-1.0, min(1.0, (trace - 1) / 2))))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class TestDrive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))
        cls.engine, cls.model, cls.ids = build(cls.mechanics, car())
        cls.fixed = [cls.ids[ref] for ref in FIXED]

    def drive(self, ref, to, **options):
        revision = self.engine.inspect_model(self.model, owner='alice')['revision']
        options.setdefault('fixed', self.fixed)
        return motion.drive(self.engine, self.model, revision, self.ids[ref], to, owner='alice', **options)

    def turned(self, result, ref):
        piece = next(p for p in self.engine._model(self.model, owner='alice').pieces if p.id == self.ids[ref])
        return angle(piece.pose.rotation, result['frames'][-1]['poses'][self.ids[ref]][3:])

    def test_the_steering_wheel_turns_both_front_hubs_through_the_tie_rod(self):
        revision = self.engine.inspect_model(self.model, owner='alice')['revision']
        result = self.drive('wheel', 30)
        self.assertIsNone(result['stopped'])
        for ref in ('wheel', 'crank', 'hubFL', 'hubFR'):
            self.assertAlmostEqual(self.turned(result, ref), 30, delta=.5, msg=ref)
        self.assertNotIn(self.ids['tower'], result['frames'][-1]['poses'])
        self.assertEqual(self.engine.inspect_model(self.model, owner='alice')['revision'], revision)

    def test_it_stops_where_parts_meet(self):
        stopped = self.drive('wheel', 90)['stopped']
        self.assertEqual(stopped['reason'], 'collision')
        self.assertLess(stopped['value'], 60)
        self.assertIn(self.ids['tie'], stopped['instance_ids'])

    def test_looking_at_every_third_step_stops_where_looking_at_all_does(self):
        coarse = self.drive('wheel', 90)
        with patch.object(motion, 'COLLISION_STRIDE', 1):
            fine = self.drive('wheel', 90)
        self.assertEqual(coarse['stopped'], fine['stopped'])
        self.assertEqual([frame['value'] for frame in coarse['frames']], [frame['value'] for frame in fine['frames']])

    def test_a_shock_follows_its_arm_as_far_as_its_travel(self):
        result = self.drive('armL', 20)
        self.assertEqual(result['stopped']['reason'], 'shock_beyond_travel')
        self.assertIn(self.ids['shockL'], result['stopped']['instance_ids'])
        self.assertNotAlmostEqual(result['frames'][-1]['compression_ldu'][self.ids['shockL']], 10, delta=1)

    def test_what_cannot_be_driven_says_why(self):
        for ref, options, reason in (('front', {}, 'part_is_fixed'), ('wheel', {'fixed': []}, 'nothing_stands_still'),
                                     ('shockL', {}, 'cannot_drive_a_shock_absorber')):
            with self.subTest(ref=ref):
                self.assertEqual(self.drive(ref, 10, **options)['diagnostic']['reason'], reason)
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            motion.drive(self.engine, self.model, 1, self.ids['wheel'], 10, owner='bob')

    def test_a_sweep_runs_from_stop_to_stop_and_can_be_drawn(self):
        revision = self.engine.inspect_model(self.model, owner='alice')['revision']
        found = manual_build.sweep(self.engine, self.model, revision, self.ids['armL'],
                                   fixed=self.fixed, owner='alice')
        self.assertEqual(found['frames'][found['start']], {'value': 0.0, 'pieces': {}})
        self.assertEqual(set(found['stopped']), {'backward', 'forward'})
        values = [frame['value'] for frame in found['frames']]
        self.assertEqual(values, sorted(values))
        # A compressed shock is drawn as its parts, whose geometry the page may fetch.
        drawn = found['frames'][-1]['pieces'][self.ids['shockL']]
        self.assertGreater(len(drawn), 1)
        for row in drawn:
            self.assertTrue(manual_build.geometry(self.engine, self.model, row['mesh'], 0, owner='alice'))
        self.assertEqual(self.engine.inspect_model(self.model, owner='alice')['revision'], revision)
        refused = manual_build.sweep(self.engine, self.model, revision, self.ids['tower'],
                                     fixed=self.fixed, owner='alice')
        self.assertEqual(refused['refused'], 'part_is_fixed')

    def test_a_sliding_rack_turns_both_hubs_with_its_ball_links(self):
        engine, model, ids = build(self.mechanics, steering())
        revision = engine.inspect_model(model, owner='alice')['revision']
        slider = engine.set_mechanism(model, revision, fixed=[ids['frame']], sliders=[
            {'instance_id': ids['rack'], 'axis_ldraw': [1, 0, 0], 'min_ldu': -20, 'max_ldu': 20}], owner='alice')
        result = motion.drive(engine, model, slider['revision'], ids['rack'], 10, owner='alice')
        self.assertIsNone(result['stopped'])
        poses = result['frames'][-1]['poses']
        self.assertAlmostEqual(poses[ids['rack']][0], 10, delta=.01)
        self.assertIn(ids['hubL'], poses)
        self.assertIn(ids['hubR'], poses)
        beyond = motion.drive(engine, model, slider['revision'], ids['rack'], 30, owner='alice')
        self.assertEqual(beyond['diagnostic']['reason'], 'beyond_slider_limits')

    def test_a_piston_slides_in_its_cylinder(self):
        engine, model, ids = build(self.mechanics, [
            {'ref': 'head', 'part_id': '2850b', 'color': 0},
            {'ref': 'piston', 'part_id': '2851', 'color': 0, 'position_ldu': [0, 20, 0]}])
        with engine.lock:
            mechanism = motion.Mechanism(engine, engine._model(model, owner='alice'), {ids['head']}, [])
        self.assertEqual([joint.kind for joint, *_ in mechanism.joints], ['slide'])


if __name__ == '__main__':
    unittest.main()
