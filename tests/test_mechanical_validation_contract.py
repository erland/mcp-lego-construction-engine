"""Characterize the shared final-pose validator before refactoring it."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.connect import Pose, SpatialHash, solid
from lego_engine.mechanics import Mechanics, ROTATIONS


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MechanicalValidationContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_exact_contact_and_required_anchor_evidence(self):
        m = self.mechanics
        index = SpatialHash()
        index.put(m.placed('base', 0, '3020', Pose()))
        pose = Pose(ROTATIONS[0], (10, -8, 10))
        evidence = {}
        accepted = m.check('3024', pose, index, top_anchor='base', evidence=evidence)
        self.assertEqual(accepted, (('base',), 'verified', ('stud',), ()))
        self.assertEqual(m.check('3024', pose, index, top_anchor='base'), accepted)
        self.assertTrue(evidence['collision_scan_complete'])
        self.assertEqual(evidence['contact_check'], 'matched')
        self.assertEqual(evidence['matched_connections'][0]['instance_id'], 'base')
        missing = {}
        self.assertEqual(m.check('3024', pose, index, side_anchor='base', evidence=missing),
                         ((), 'verified', (), ()))
        self.assertEqual(missing['contact_check'], 'required_anchor_contact_missing')
        self.assertEqual(missing['matched_connections'], evidence['matched_connections'])

    def test_refinement_order_and_blocker_survives_evidence_limit(self):
        m = self.mechanics
        index = SpatialHash()
        # Deliberately overlapping synthetic neighbours exercise diagnostic
        # truncation independently of the model-building API.
        for n in range(33):
            index.put(m.placed(f'base-{n}', n, '3020', Pose()))
        evidence = {}
        previous = solid.current()
        with patch.object(m, 'tyre_overlap', side_effect=[False]*32+[True]) as tyre, \
             patch.object(m, 'bracket_overlap', return_value=True) as bracket, \
             patch.object(m, 'seated_stud_overlap', return_value=True) as seated:
            result = m.check('3024', Pose(ROTATIONS[0], (10, 0, 10)), index, evidence=evidence)
        self.assertEqual(result, ((), 'rejected', (), ()))
        self.assertEqual((tyre.call_count, bracket.call_count, seated.call_count), (33, 1, 1))
        self.assertEqual(len(evidence['collision_pairs']), 32)
        self.assertTrue(all(p['refinement'] == 'tyre_bore' for p in evidence['collision_pairs']))
        self.assertTrue(evidence['evidence_truncated'])
        self.assertEqual(evidence['blocking_collision']['instance_id'], 'base-32')
        self.assertFalse(evidence['collision_scan_complete'])
        self.assertEqual(evidence['contact_check'], 'not_run')
        self.assertIs(solid.current(), previous)

    def test_joint_self_check_shares_every_placement_refinement(self):
        m = self.mechanics
        info = m.info('3024')
        self.assertTrue(m.bodies_overlap(info, Pose(), info, Pose()))
        for name in ('tyre_overlap', 'bracket_overlap', 'seated_stud_overlap'):
            with self.subTest(refinement=name), patch.object(m, name, return_value=False):
                self.assertFalse(m.bodies_overlap(info, Pose(), info, Pose()))

    def test_solid_context_is_restored_even_on_refinement_error(self):
        m = self.mechanics
        index = SpatialHash()
        index.put(m.placed('base', 0, '3020', Pose()))
        previous = solid.current()
        with patch.object(m, 'tyre_overlap', side_effect=RuntimeError('refinement failed')):
            with self.assertRaisesRegex(RuntimeError, 'refinement failed'):
                m.check('3024', Pose(ROTATIONS[0], (10, 0, 10)), index)
        self.assertIs(solid.current(), previous)


if __name__ == '__main__':
    unittest.main()
