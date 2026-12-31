"""Sliding a part along the axle it sits on, in a test drive."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import manual_build, motion
from lego_engine.mechanics import Mechanics
from test_motion import build
from test_transmission import ALONG_X, AWAY, HOLES_X, apart, row

# A standing axle along X through the end hole of a beam lying along Z.
def rows(*extra):
    return apart(row('axle', '3708', [-120, 0, 0]), row('beam', '32523', [0, 0, 20], HOLES_X), *extra)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class AxleSlide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def built(self, parts):
        return build(self.mechanics, parts)

    def drive(self, built, part, fixed=('seed',), **options):
        engine, model, ids = built
        revision = engine.inspect_model(model, owner='alice')['revision']
        return motion.drive(engine, model, revision, ids[part], fixed=[ids[f] for f in fixed],
                            owner='alice', **options)

    def test_a_beam_on_an_axle_can_be_turned_about_it_or_slid_along_it(self):
        built = self.built(rows())  # A round hole off the middle: the beam also swings about the axle.
        engine, model, ids = built
        refused = self.drive(built, 'beam')['diagnostic']
        self.assertEqual(refused['reason'], 'several_joints', refused)
        slide, = [choice for choice in refused['choices'] if choice.get('slide')]
        self.assertEqual(slide['instance_ids'], [ids['beam']])
        slid = self.drive(built, 'beam', line=slide['line'], along=True)
        self.assertEqual(slid['drive'], 'slide')
        self.assertEqual({stop['reason'] for stop in slid['stopped'].values()}, {'off_the_axle'})
        first, last = slid['frames'][0], slid['frames'][-1]
        self.assertLess(first['value'], -100)
        self.assertGreater(last['value'], 100)
        self.assertAlmostEqual(last['poses'][ids['beam']][0] - AWAY, last['value'], places=2)
        self.assertEqual(engine.inspect_model(model, owner='alice')['revision'], 2)

    def test_it_stops_against_what_else_is_on_the_axle(self):
        built = self.built(rows(row('bush', '3713', [80, 0, 0], ALONG_X)))
        refused = self.drive(built, 'beam')['diagnostic']
        slide, = [choice for choice in refused['choices'] if choice.get('slide')]
        slid = self.drive(built, 'beam', line=slide['line'], along=True)
        stop = slid['stopped']['forward']
        self.assertEqual(stop['reason'], 'collision', slid['stopped'])
        self.assertIn(built[2]['bush'], stop['instance_ids'])
        self.assertLess(slid['frames'][-1]['value'], 80)

    def test_a_part_held_in_two_places_is_not_offered_to_slide(self):
        # Pinned to a beam that stands still: the axle is not all that holds it.
        built = self.built(rows(row('other', '32523', [20, 0, 20], HOLES_X),
                                row('pin', '2780', [10, 0, 40])))
        result = self.drive(built, 'beam', fixed=('other',))
        self.assertNotIn('slide', str(result.get('diagnostic', {}).get('choices', '')))
        self.assertNotEqual(result.get('drive'), 'slide')

    def test_a_gear_that_only_slides_starts_at_once_and_can_be_drawn(self):
        # A cross hole: the bush cannot turn on the standing axle, only move along it.
        built = self.built(apart(row('axle', '3708', [-120, 0, 0]), row('gear', '3713', [0, 0, 0], ALONG_X)))
        engine, model, ids = built
        revision = engine.inspect_model(model, owner='alice')['revision']
        found = manual_build.sweep(engine, model, revision, ids['gear'], fixed=[ids['axle']], owner='alice')
        self.assertEqual(found['drive'], 'slide', found)
        self.assertEqual(found['frames'][found['start']], {'value': 0.0, 'pieces': {}})
        self.assertEqual(found['stopped']['forward']['message'], 'delen lämnar axeln')


if __name__ == '__main__':
    unittest.main()
