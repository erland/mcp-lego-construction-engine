"""Shared geometric observations and independent family-specific policies."""
from math import cos, hypot, radians, sin
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lego_engine import brick_sockets, curved_sockets, stud_geometry as geometry


class MeshProbe:
    """A controlled underside: an open entry, planar bearing and chosen roof."""
    triangles = (object(),)

    def __init__(self, roof=18, blocked=None, bearing=True):
        self.roof = roof
        self.blocked = blocked
        self.bearing = bearing
        self.vertical = []
        self.coverage = []

    def bottom(self):
        return 24

    def covered(self, x, z, y, tolerance):
        self.coverage.append((x, z, y, tolerance))
        return self.bearing and (x, z) != (0, 0)

    def crosses_vertical(self, x, z, start, end):
        self.vertical.append((x, z, start, end))
        return (x, z) == self.blocked or end <= self.roof


class StudGeometryTest(unittest.TestCase):
    def test_entry_points_intervals_and_short_circuit(self):
        probes = geometry.cardinal_probes(0, 0, 3)
        self.assertEqual(probes, ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3)))
        ring = list(geometry.ring_probes(2, 4, 5.5))
        self.assertEqual(len(ring), 16)
        self.assertTrue(all(abs(hypot(x-2, z-4)-5.5) < 1e-10 for x, z in ring))
        mesh = MeshProbe(blocked=(-3, 0))
        self.assertFalse(geometry.entry_clear(mesh, probes, 8, 24))
        self.assertEqual(mesh.vertical, [
            (x, z, 8-geometry.GRID['probe_depth'], 24+geometry.GRID['probe_start'])
            for x, z in probes[:3]
        ])
        self.assertTrue(geometry.entry_clear(MeshProbe(), probes, 8, 24))

    def test_roof_opening_and_bearing_are_independent(self):
        mesh = MeshProbe(roof=0)
        self.assertTrue(geometry.mounting_open(mesh, 0, 24, 0))
        self.assertFalse(geometry.has_roof(mesh, 0, 24, 0, 6))
        self.assertTrue(geometry.has_roof(mesh, 0, 24, 0, 24))
        self.assertEqual(list(geometry.bearing_contacts(mesh, 0, 24, 0, radius=7)),
                         [True]*4)
        self.assertEqual([(x,z) for x,z,*_ in mesh.coverage[1:]],
                         [(7,0),(-7,0),(0,7),(0,-7)])

    def test_radial_contact_thresholds_and_passive_vs_surrounding(self):
        mesh = MeshProbe()
        for radius, expected in ((5.49, None), (5.5, list(range(16))),
                                 (6.5, list(range(16))), (6.51, [])):
            with self.subTest(radius=radius), patch.object(geometry, '_ray_hit', return_value=radius):
                self.assertEqual(geometry.radial_contacts(mesh, 0, 20, 0), expected)
        self.assertTrue(geometry.surrounds([0,4,8,12]))
        self.assertFalse(geometry.surrounds([0,8]))
        self.assertTrue(geometry.opposed_contacts([0,8]))
        self.assertFalse(geometry.opposed_contacts([0,4]))
        self.assertFalse(geometry.surrounds([0,1,8]))

    def test_exact_wall_contacts_find_edges_between_rays(self):
        def mesh(*points):
            # A vertical wall triangle cut at y=2 touches near each point.
            return SimpleNamespace(triangles=[
                (x-.01, 0, z, x+.01, 0, z, x, 4, z) for x, z in points])

        def around(radius, *degrees):
            return [(radius*cos(radians(d)), radius*sin(radians(d))) for d in degrees]

        angles = geometry.wall_contacts(mesh(*around(6, 113, 225, 337)), 0, 2, 0)
        self.assertEqual(len(angles), 3)
        self.assertTrue(geometry.encircles(angles))
        for open_side in ((113, 225), (100, 180, 260), (0, 90, 180)):
            with self.subTest(open_side=open_side):
                contacts = geometry.wall_contacts(mesh(*around(6, *open_side)), 0, 2, 0)
                self.assertFalse(geometry.encircles(contacts))
        self.assertEqual(geometry.wall_contacts(mesh(*around(7, 0, 120, 240)), 0, 2, 0), [])
        self.assertIsNone(geometry.wall_contacts(mesh(*around(5, 0)), 0, 2, 0))

    @patch.object(brick_sockets, 'wall_contacts', return_value=[])
    def test_family_policies_remain_distinct(self, _):
        mesh = MeshProbe(roof=0)
        with patch.object(curved_sockets, 'radial_contacts', return_value=[0,4,8,12]):
            self.assertFalse(curved_sockets.supported_socket(mesh,0,24,0,24,partial=True))
            self.assertTrue(curved_sockets.supported_socket(mesh,0,24,0,24,partial=True,deep_bottom=True))
        # Two opposed contacts give a passive opening in a brick, not a grip.
        with patch.object(brick_sockets, 'radial_contacts', return_value=[0,8]):
            self.assertEqual(brick_sockets.classify(mesh,0,24,0),'passive')
        with patch.object(curved_sockets, 'radial_contacts', return_value=[0,8]):
            self.assertFalse(curved_sockets.supported_socket(mesh,0,24,0,24,partial=True,deep_bottom=True))
        with patch.object(brick_sockets, 'radial_contacts', side_effect=[[0,4,8,12],None,[0,4,8,12]]):
            self.assertIsNone(brick_sockets.classify(mesh,0,24,0))
        # A surrounding but non-cardinal grip is accepted only by partial-wall policy.
        with patch.object(curved_sockets, 'radial_contacts', return_value=[1,5,9,13]):
            shallow = MeshProbe()
            self.assertTrue(curved_sockets.supported_socket(shallow,0,24,0,24,partial=True))
            self.assertFalse(curved_sockets.supported_socket(shallow,0,24,0,24,partial=False))
