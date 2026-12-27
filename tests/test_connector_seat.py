"""Building on a named connector: side studs, clips, bars and hollow studs."""
import os
from pathlib import Path
import tempfile
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConnectorSeatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(temporary.name)))

    def build(self, *parts, **kwargs):
        model = self.engine.create_model()['model_id']
        rows = [{'ref': f'p{i}', 'part_id': part, 'color': 15, **({'on': on} if on else {})}
                for i, (part, on) in enumerate(parts)]
        return self.engine.build_step(model, 0, rows, **kwargs)

    def on(self, part, connector, **extra):
        return {'ref': part, 'connector': connector, **extra}

    def test_a_tile_on_a_side_stud(self):
        built = self.build(('87087', None), ('98138', self.on('p0', 'c3')))
        self.assertTrue(built['valid'], built)
        tile = built['parts'][1]
        self.assertEqual(tile['seat'], {'own_connector': 'c1', 'angle_deg': 0})
        self.assertEqual(tile['position_ldu'], (0, 10, -18))

    def test_a_handle_in_a_clip_turns_to_the_given_angle(self):
        positions = set()
        for angle in (0, 35, 90):
            built = self.build(('15712', None), ('2432', self.on('p0', 'c2', angle_deg=angle)))
            self.assertTrue(built['valid'], (angle, built))
            positions.add(built['parts'][1]['position_ldu'])
        self.assertEqual(len(positions), 3)

    def test_a_bar_stands_on_the_bottom_of_a_hollow_stud(self):
        built = self.build(('3062b', None), ('30374', self.on('p0', 'c3')))
        self.assertTrue(built['valid'], built)
        self.assertEqual(built['parts'][1]['position_ldu'], (0, 0, 0))

    def test_a_blocked_angle_names_a_free_one(self):
        # A plate under the clip blocks the handle upright.
        refused = self.build(('3031', None), ('15712', {'ref': 'p0', 'stud': [1, 1]}),
                             ('2432', self.on('p1', 'c2', angle_deg=0)))
        self.assertFalse(refused['valid'])
        row = refused['diagnostic']
        self.assertEqual((row['ref'], row['reason'], row['angle_deg']), ('p2', 'collision', 0))
        free = self.build(('3031', None), ('15712', {'ref': 'p0', 'stud': [1, 1]}),
                          ('2432', self.on('p1', 'c2', angle_deg=row['free_angle_deg'])))
        self.assertTrue(free['valid'], free)

    def test_wrong_addresses_are_explained(self):
        missing = self.build(('87087', None), ('98138', self.on('p0', 'c9')))
        self.assertIn('c3 stud', missing['diagnostic']['message'])
        unmatched = self.build(('3024', None), ('30374', self.on('p0', 'c2')))
        self.assertIn('nothing that mates a stud', unmatched['diagnostic']['message'])
        for on, rows in (({'ref': 'p0', 'connector': 'c3', 'stud': [0, 0]}, 'not both'),
                         ({'ref': 'p0', 'angle_deg': 90}, 'need connector')):
            with self.assertRaisesRegex(ValueError, rows):
                self.build(('87087', None), ('98138', on))
