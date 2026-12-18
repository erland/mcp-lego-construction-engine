"""Regression for a false footprint blocker in the step-12 clearance case."""
import os
import tempfile
import unittest
from pathlib import Path

from app.connect import Pose
from app.connect.connector import make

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
