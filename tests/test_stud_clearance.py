"""Regression for a false footprint blocker in the step-12 clearance case."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.solid import Solid

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, ROTATIONS, SNAP
from lego_engine.stud_clearance import clears_footprint


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires the LDraw library')
class StudClearance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.cache.name))

    def search(self, engine, model, revision, part, position, turn):
        return engine.find_placements(model, revision, part,
            placement_filter=PlacementFilter(position_ldu=position, quarter_turns=[turn]))

    def test_partial_plate_next_to_wheel_arches_both_assembly_orders(self):
        for plate_first in (False, True):
            with self.subTest(plate_first=plate_first):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                chassis = engine.seed_part(model, 0, '65202')['instance_id']
                support = self.search(engine, model, 1, '3020', (0, 8, 80), 1)
                anchor = engine.add_part(model, 1, support['candidates'][0]['placement_id'])['instance_id']
                plate = ('3710', (0, 0, 110), 0, anchor)
                arches = [('98282', (-40, -24, 80), 1, chassis),
                          ('98282', (40, -24, 80), 3, chassis)]
                order = [plate, *arches] if plate_first else [*arches, plate]
                for revision, (part, position, turn, contact) in enumerate(order, 2):
                    if part == '3710' and not plate_first:
                        wrong = self.search(engine, model, revision, part, (0, 0, 90), 0)
                        self.assertFalse(wrong['candidates'])
                        self.assertGreater(wrong['rejected'].get('collision', 0), 0)
                    result = self.search(engine, model, revision, part, position, turn)
                    self.assertTrue(result['complete'])
                    self.assertEqual(len(result['candidates']), 1, result)
                    candidate = result['candidates'][0]
                    self.assertEqual(set(candidate['contacts']), {contact})
                    self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
                    engine.add_part(model, revision, candidate['placement_id'])
                wrong = self.search(engine, model, 5, '3710', (0, 0, 90), 0)
                self.assertFalse(wrong['candidates'])
                self.assertGreater(wrong['rejected'].get('collision', 0), 0)
                occupied = self.search(engine, model, 5, '3710', (0, 0, 110), 0)
                self.assertFalse(occupied['candidates'])
                self.assertEqual(engine.inspect_model(model)['revision'], 5)

    def test_clearance_guard_preserves_socket_and_material_and_unknown(self):
        info = self.mechanics.info('3023')
        pose = Pose(ROTATIONS[0], (0, 0, 0))
        shape = self.mechanics.solids.get(info.name)
        self.assertIsNotNone(shape)
        registry = self.mechanics.service.registry
        socket = next(c for c in info.connectors if c.kind == 'anti_stud')
        # An available-looking entry may be occupied; never bypass a mate
        # rejected by the upstream snap occupancy logic.
        aligned = make('stud', socket.position, (0, -1, 0))
        self.assertFalse(clears_footprint(aligned, info, pose, shape, registry, SNAP.mate_distance))
        # The centre between the two studs is not empty (tube/walls).
        material = make('stud', (0, 8, 0), (0, -1, 0))
        self.assertFalse(clears_footprint(material, info, pose, shape, registry, SNAP.mate_distance))
        outside = make('stud', (60, 8, 0), (0, -1, 0))
        self.assertTrue(clears_footprint(outside, info, pose, shape, registry, SNAP.mate_distance))
        self.assertFalse(clears_footprint(outside, info, pose, None, registry, SNAP.mate_distance))

    def test_windscreen_bridges_gap_on_two_outer_sockets(self):
        # The lower row of the windscreen has four sockets. Only the outer
        # two are supported; free studs along the side walls are tangent.
        for window_first in (False, True):
            with self.subTest(window_first=window_first):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                base = engine.seed_part(model, 0, '3031')['instance_id']
                left = self.search(engine, model, 1, '3710', (-30, -8, 0), 1)
                left_id = engine.add_part(model, 1, left['candidates'][0]['placement_id'])['instance_id']
                rest = [('3710', (30, -8, 0), 1), ('57783', (0, -40, -10), 0)]
                if window_first:
                    rest.reverse()
                for rev, (part, position, turn) in enumerate(rest, 2):
                    result = self.search(engine, model, rev, part, position, turn)
                    self.assertTrue(result['complete'])
                    self.assertEqual(len(result['candidates']), 1, result)
                    candidate = result['candidates'][0]
                    self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
                    if part == '57783':
                        expected = {left_id} if window_first else {left_id, right_id}
                        self.assertEqual(set(candidate['contacts']), expected)
                    mounted = engine.add_part(model, rev, candidate['placement_id'])['instance_id']
                    if part == '3710':
                        right_id = mounted
                        self.assertIn(base, candidate['contacts'])
                occupied = self.search(engine, model, 4, '57783', (0, -40, -10), 0)
                self.assertFalse(occupied['candidates'])

    def test_cylindrical_volume_uses_cell_interiors_not_sampling_points(self):
        stud = make('stud', (0, 0, 0), (0, -1, 0))
        other = SimpleNamespace(connectors=())
        pose = Pose(ROTATIONS[0], (0, 0, 0))
        registry = self.mechanics.service.registry
        for origin, expected in (
                ((6, -2, 0), True),       # right tangent
                ((-7, -2, 0), True),      # mirrored tangent despite sampling jitter
                ((5, -2, 5), True),       # inside square, outside cylinder
                ((4, -2, 4), False),      # centre outside, corner intrudes
                ((-5, -2, -5), False),    # mirrored corner intrusion
                ((5.9, -2, 0), False),    # real radial intrusion
                ((0, 0, 0), True),        # bearing-plane contact only
                ((0, -5, 0), True),       # stud-tip contact only
                ((0, -4.5, 0), False),    # partial-height voxel intrusion
        ):
            with self.subTest(origin=origin):
                shape = Solid(np.array(origin, dtype=float), 1.0, np.ones((1, 1, 1), dtype=bool))
                self.assertEqual(clears_footprint(stud, other, pose, shape, registry,
                                                  SNAP.mate_distance), expected)
        coarse = Solid(np.array((10, -2, 0), dtype=float), 2.0, np.ones((1, 1, 1), dtype=bool))
        self.assertFalse(clears_footprint(stud, other, pose, coarse, registry, SNAP.mate_distance))
