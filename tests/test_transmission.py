"""Gears, racks and worms that drive each other in a test drive."""
from math import acos, degrees, pi
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from lego_engine import motion
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.mechanism import Slider
from test_linkage import steering
from test_motion import build

ALONG_Z = [1, 0, 0, 0, 1, 0, 0, 0, 1]
ALONG_X = [0, 0, -1, 0, 1, 0, 1, 0, 0]     # a part's local +Z turned along X
ACROSS = [0, 0, 1, 0, 1, 0, -1, 0, 0]
DOWN = [0, -1, 0, 1, 0, 0, 0, 0, 1]        # an axle's local +X turned down
HOLES_Z = [0, 0, 1, 1, 0, 0, 0, 1, 0]      # a beam's holes along Z
HOLES_X = [0, 1, 0, 1, 0, 0, 0, 0, -1]     # a beam's holes along X
AWAY = 400  # From the seed, which only gives the model its first part.


def row(ref, part, position, rotation=None, **extra):
    return {'ref': ref, 'part_id': part, 'color': 0, 'position_ldu': position,
            **({'rotation_ldraw': rotation} if rotation else {}), **extra}


def apart(*rows):
    """A mechanism standing by itself, each part placed exactly."""
    return [row('seed', '3005', [0, 0, 0])] + [
        {**r, 'loose': True, 'position_ldu': [r['position_ldu'][0] + AWAY, *r['position_ldu'][1:]]} for r in rows]


FLAT = [1, 0, 0, 0, 0, -1, 0, 1, 0]        # a gear's axle stood upright
SPUR = apart(row('beam', '32524', [0, 0, 0]), row('s1', '3705', [0, 10, -20], DOWN),
             row('s2', '3705', [0, 10, 20], DOWN), row('g8', '3647', [0, 20, -20], FLAT),
             row('g24', '3648a', [0, 20, 20], FLAT))
RACK = apart(row('beam', '32524', [0, -13.5, 20], HOLES_Z), row('axle', '3705', [0, -13.5, 10], ALONG_X),
             row('g8', '3647', [0, -13.5, 0]), row('rack', '3743', [0, 0, 0]))
WORM = apart(row('beam', '32523', [0, 0, 30], HOLES_Z), row('shaft', '3705', [0, 0, 10], ALONG_X),
             row('worm', '4716', [0, 0, 0]), row('other', '32523', [30, 40, 20], HOLES_X),
             row('axle', '3705', [10, 40, 0]), row('g24', '3648a', [0, 40, 0], ALONG_X))
BEVEL = apart(row('beam', '32523', [40, 0, -20], HOLES_X), row('a', '3705', [47, 0, 0]),
              row('ga', '32270', [20, 0, 0], ALONG_X), row('other', '32523', [-20, 0, 40], HOLES_Z),
              row('b', '3705', [0, 0, 47], ALONG_X), row('gb', '32270', [0, 0, 20]))
# A beam in the middle of a chain of three: it can turn about the pin at either end.
CHAIN = apart(row('under', '32524', [0, 0, 0]), row('beam', '32524', [0, -20, 0]),
              row('over', '32524', [0, -40, 0]), row('near', '2780', [0, -10, -40], DOWN),
              row('far', '2780', [0, -30, 40], DOWN))
# An arm on a fixed beam, swinging about one pin, with a gear on its far end.
SWINGING = apart(row('under', '32524', [0, 0, 0]), row('arm', '32524', [0, -20, 0]),
                 row('near', '2780', [0, -10, -40], DOWN), row('axle', '32062', [0, -30, 40], DOWN),
                 row('gear', '3647', [0, -40, 40], FLAT))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class Transmission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def built(self, rows):
        engine, model, ids = build(self.mechanics, rows)
        return engine, model, ids

    def drive(self, built, part, to=None, *, fixed=('beam',), slide=None, line=None):
        engine, model, ids = built
        revision = engine.inspect_model(model, owner='alice')['revision']
        sliders = [] if slide is None else [Slider(ids['rack'], (1, 0, 0), -slide, slide, (AWAY, 0, 0))]
        return motion.drive(engine, model, revision, ids[part], to, fixed=[ids[f] for f in fixed],
                            sliders=sliders, owner='alice', line=line)

    def turned(self, built, result, ref):
        """Degrees a part has turned in the last frame, and about which way."""
        engine, model, ids = built
        pose = next(p for p in engine._model(model, owner='alice').pieces if p.id == ids[ref]).pose
        moved = result['frames'][-1]['poses'].get(ids[ref])
        if moved is None:
            return 0.0, (0, 0, 0)
        d = np.array(moved[3:]).reshape(3, 3) @ np.array(pose.rotation).reshape(3, 3).T
        axis = np.array((d[2, 1] - d[1, 2], d[0, 2] - d[2, 0], d[1, 0] - d[0, 1]))
        angle = degrees(acos(max(-1, min(1, (np.trace(d) - 1) / 2))))
        return round(angle, 1), tuple(np.round(axis / (np.linalg.norm(axis) or 1), 2) + 0.0)

    def names(self, built, ids):
        back = {value: key for key, value in built[2].items()}
        return {back[i] for i in ids}

    def test_an_axle_tip_halfway_into_a_round_hole_turns_there(self):
        # The axle ends 10 LDU into the beam's hole: too short to be held in
        # construction, but it is what keeps the gear from drifting.
        built = self.built(SPUR[:1] + apart(
            row('beam', '32524', [0, 0, 0]), row('s1', '3705', [0, 10, -20], DOWN),
            row('s2', '3705', [0, 40, 20], DOWN), row('g8', '3647', [0, 20, -20], FLAT),
            row('g24', '3648a', [0, 20, 20], FLAT))[1:])
        result = self.drive(built, 'g8', 30)
        self.assertTrue(result['valid'], result)
        self.assertIsNone(result['stopped'])
        self.assertEqual(self.turned(built, result, 'g24')[0], 10.0)
        # The bearing holds it in place: it only spins about its own axle.
        last = result['frames'][-1]['poses'][built[2]['g24']]
        self.assertEqual([round(v, 1) for v in last[:3]], [AWAY, 20, 20])

    def test_pins_on_two_lines_leave_one_way_to_turn_a_part(self):
        # A beam on two pins is held: the pins are no choice of joint for it.
        built = self.built(apart(row('beam', '32524', [0, 0, 0]), row('other', '32524', [0, -20, 0]),
                                 row('near', '2780', [0, -10, -40], DOWN), row('far', '2780', [0, -10, 40], DOWN)))
        self.assertEqual(self.drive(built, 'other', 10)['diagnostic']['reason'], 'part_is_fixed')

    def test_a_part_with_two_ways_to_turn_offers_both_axes(self):
        built = self.built(CHAIN)
        refused = self.drive(built, 'beam', 10, fixed=('seed',))['diagnostic']
        self.assertEqual(refused['reason'], 'several_joints')
        lines = [choice['line'] for choice in refused['choices']]
        self.assertEqual(sorted(round(line[2]) for line in lines), [-40, 40])
        engine, model, ids = built
        for choice in refused['choices']:
            self.assertIn(ids['beam'], choice['instance_ids'])
            self.assertEqual(len(choice['ends']), 2)
            revision = engine.inspect_model(model, owner='alice')['revision']
            chosen = motion.drive(engine, model, revision, ids['beam'], 10, fixed=[ids['seed']],
                                  line=choice['line'], owner='alice')
            self.assertTrue(chosen['valid'], chosen)
            self.assertEqual(set(chosen['frames'][-1]['poses']), set(choice['instance_ids']))

    def test_a_gear_on_an_arm_can_also_be_swung_with_it(self):
        built = self.built(SWINGING)
        engine, model, ids = built
        refused = self.drive(built, 'gear', 10, fixed=('under',))['diagnostic']
        self.assertEqual(refused['reason'], 'several_joints', refused)
        lines = {round(choice['line'][2]): choice for choice in refused['choices']}
        self.assertEqual(sorted(lines), [-40, 40])  # The arm's pin, and the gear's own axle.
        self.assertNotIn(ids['arm'], lines[40]['instance_ids'])
        self.assertIn(ids['arm'], lines[-40]['instance_ids'])
        revision = engine.inspect_model(model, owner='alice')['revision']
        swung = motion.drive(engine, model, revision, ids['gear'], 10, fixed=[ids['under']],
                             line=lines[-40]['line'], owner='alice')
        self.assertTrue(swung['valid'], swung)
        x, _, z = swung['frames'][-1]['poses'][ids['gear']][:3]
        self.assertGreater(abs(x - AWAY), 10)
        self.assertLess(z, 40)

    def test_gears_turn_the_other_way_by_their_ratio(self):
        built = self.built(SPUR)
        result = self.drive(built, 'g8', 30)
        self.assertTrue(result['valid'], result)
        self.assertIsNone(result['stopped'])
        small, way = self.turned(built, result, 'g8')
        large, other = self.turned(built, result, 'g24')
        self.assertEqual((small, large), (30, 10))
        self.assertEqual(tuple(-v for v in way), other)
        self.assertEqual(self.turned(built, result, 's2'), (large, other))
        back = self.drive(built, 'g24', -20)
        self.assertEqual(self.turned(built, back, 'g8')[0], 60)
        # Asked what it can do, the gear may also be slid along its bare axle.
        asked = self.drive(built, 'g24')['diagnostic']
        turn, = [choice for choice in asked['choices'] if not choice.get('slide')]
        swept = self.drive(built, 'g24', line=turn['line'])
        self.assertEqual((swept['frames'][0]['value'], swept['frames'][-1]['value']), (-180, 180))

    def test_a_gear_that_cannot_turn_locks_the_train(self):
        built = self.built(SPUR)
        result = self.drive(built, 'g8', 20, fixed=('beam', 's2', 'g24'))
        self.assertFalse(result['valid'])
        self.assertEqual(result['stopped']['reason'], 'gears_locked')
        self.assertLessEqual({'g8', 'g24'}, self.names(built, result['stopped']['instance_ids']))

    def test_gears_out_of_mesh_stand_still(self):
        rows = [{**r, 'position_ldu': [AWAY, 20, 40]} if r['ref'] == 'g24' else
                {**r, 'position_ldu': [AWAY, 10, 40]} if r['ref'] == 's2' else r for r in SPUR]
        built = self.built(rows)
        result = self.drive(built, 'g8', 30)
        self.assertTrue(result['valid'], result)
        self.assertEqual(self.turned(built, result, 'g24')[0], 0)

    def test_a_pinion_drives_a_rack_and_the_rack_the_pinion(self):
        built = self.built(RACK)
        result = self.drive(built, 'g8', 90, slide=60)
        self.assertTrue(result['valid'], result)
        x = result['frames'][-1]['poses'][built[2]['rack']][0] - AWAY
        self.assertAlmostEqual(abs(x), 10 * pi / 2, delta=.1)
        result = self.drive(built, 'rack', 10, slide=60)
        self.assertAlmostEqual(self.turned(built, result, 'g8')[0], degrees(1), delta=.1)

    def test_the_end_of_the_slider_and_of_the_rack_stop_the_pinion(self):
        built = self.built(RACK)
        result = self.drive(built, 'g8', 180, slide=10)
        self.assertEqual(result['stopped']['reason'], 'slider_at_end')
        self.assertIn('rack', self.names(built, result['stopped']['instance_ids']))
        result = self.drive(built, 'g8', 360, slide=60)
        self.assertEqual(result['stopped']['reason'], 'off_the_rack')
        self.assertEqual(self.names(built, result['stopped']['instance_ids']), {'g8', 'rack'})

    def test_a_worm_moves_its_gear_one_tooth_a_turn(self):
        built = self.built(WORM)
        result = self.drive(built, 'worm', 120, fixed=('beam', 'other'))
        self.assertTrue(result['valid'], result)
        self.assertIsNone(result['stopped'])
        self.assertEqual(self.turned(built, result, 'g24')[0], 120 / 24)

    def test_a_worm_can_be_turned_on_for_as_many_turns_as_its_gear_has_teeth(self):
        built = self.built(WORM)
        engine, model, ids = built
        result = self.drive(built, 'worm', fixed=('beam', 'other'))
        self.assertIsNone(result['stopped']['forward'])
        state, total = result['resume']['forward'], result['frames'][-1]['value']
        while total < 24 * 360:
            revision = engine.inspect_model(model, owner='alice')['revision']
            result = motion.drive(engine, model, revision, ids['worm'], total + 180, resume=state,
                                  fixed=[ids['beam'], ids['other']], owner='alice')
            self.assertIsNone(result['stopped'], total)
            state, total = result['resume'], result['frames'][-1]['value']
        self.assertEqual(total, 24 * 360)
        # One turn of the wheel: it and its axle stand where they started.
        for part in ('g24', 'axle'):
            self.assertLess(self.turned(built, result, part)[0], .2)
        with self.assertRaisesRegex(ValueError, 'does not belong'):
            revision = engine.inspect_model(model, owner='alice')['revision']
            motion.drive(engine, model, revision, ids['worm'], total + 180, resume=state,
                         fixed=[ids['beam']], owner='alice')

    def test_bevel_gears_carry_the_turn_round_a_corner(self):
        built = self.built(BEVEL)
        result = self.drive(built, 'ga', 40, fixed=('beam', 'other'))
        self.assertTrue(result['valid'], result)
        self.assertIsNone(result['stopped'])
        self.assertEqual(self.turned(built, result, 'gb')[0], 40)

    def test_a_differential_shares_the_turn_of_its_ring(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '64179')

        def place(rows):
            revision = engine.inspect_model(model)['revision']
            step = engine.build_step(model, revision, rows, dry_run=False)
            self.assertTrue(step['valid'], step)
        place([row('right', '3705', [50, 0, 0], ALONG_Z), row('left', '3705', [-50, 0, 0], ALONG_Z),
               row('case', '62821', [0, 0, 0], ACROSS), row('drive', '3705', [0, 0, 65], ACROSS),
               row('pinion', '32269', [0, 0, 35], ALONG_Z)])
        for _ in range(3):
            revision = engine.inspect_model(model)['revision']
            found = engine.find_placements(model, revision, '6589', color=0, limit=8)['candidates']
            engine.add_part(model, revision, found[0]['placement_id'])
        pieces = engine.inspect_model(model)['pieces']
        frame = next(p['instance_id'] for p in pieces if p['part_id'] == '64179')
        pinion = next(p['instance_id'] for p in pieces if p['part_id'] == '32269')
        axles = [p['instance_id'] for p in pieces if p['part_id'] == '3705' and abs(p['position_ldu'][0]) > 10]
        built = (engine, model, {p['instance_id']: p['instance_id'] for p in pieces})

        def turned(fixed):
            revision = engine.inspect_model(model)['revision']
            result = motion.drive(engine, model, revision, pinion, 40, fixed=fixed)
            self.assertTrue(result['valid'], result)
            pose = {p.id: p.pose for p in engine._model(model).pieces}
            angles = []
            for axle in axles:
                moved = result['frames'][-1]['poses'].get(axle)
                if moved is None:
                    angles.append(0.0)
                    continue
                d = np.array(moved[3:]).reshape(3, 3) @ np.array(pose[axle].rotation).reshape(3, 3).T
                angles.append(round(degrees(acos(max(-1, min(1, (np.trace(d) - 1) / 2)))), 1))
            return sorted(angles)

        ring = 40 * 20 / 28
        self.assertEqual(turned([frame]), [round(ring, 1)] * 2)
        self.assertEqual(turned([frame, axles[0]]), [0.0, round(2 * ring, 1)])

    def test_a_steering_column_moves_the_hubs_through_a_rack(self):
        rows = steering() + [row('column', '32523', [0, -17.5, -30], HOLES_Z, loose=True),
                             row('shaft', '3705', [0, -17.5, -20], ALONG_X, loose=True),
                             row('pinion', '3647', [0, -17.5, 0], ALONG_Z, loose=True)]
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, rows[0]['part_id'], color=0)
        step = engine.build_step(model, 1, rows[1:], dry_run=False)
        self.assertTrue(step['valid'], step)
        pieces = engine.inspect_model(model)['pieces']
        ids = dict(zip((r['ref'] for r in rows), (p['instance_id'] for p in pieces)))
        result = motion.drive(engine, model, engine.inspect_model(model)['revision'], ids['shaft'],
                              fixed=[ids['frame'], ids['column']],
                              sliders=[Slider(ids['rack'], (1, 0, 0), -20, 20, (0, 0, 0))])
        self.assertTrue(result['valid'], result)
        for side, x in (('backward', -20), ('forward', 20)):
            self.assertEqual(result['stopped'][side]['reason'], 'slider_at_end')
        ends = [result['frames'][0]['poses'], result['frames'][-1]['poses']]
        self.assertEqual(sorted(round(end[ids['rack']][0]) for end in ends), [-20, 20])
        for end in ends:
            self.assertIn(ids['hubL'] if ids['hubL'] in end else ids['hubR'], end)


if __name__ == '__main__':
    unittest.main()
