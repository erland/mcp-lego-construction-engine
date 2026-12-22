"""Shared mesh observations for stud sockets, independent of part family.

Callers choose the mounting plane, entry samples and depth, and decide
whether the observed contacts constitute a grip or only passive clearance.
These are the existing sampled geometry checks, not solid collision tests.
"""
from math import cos, sin, tau

from app.connect.geometry import _ray_hit
from app.connect.kinds.stud import DATA

GRID = DATA['grid']
# Standard stud radius is 6 LDU; allow the small contact tolerances of
# LDraw's segmented walls (not a general-purpose proximity test).
STUD_RADIUS = 6.0
CONTACT_TOLERANCE = 0.5
RAY_COUNT = 16
BRICK_HEIGHT = 24.0
PLATE_HEIGHT = 8.0


def cardinal_probes(x, z, radius):
    return ((x, z), (x + radius, z), (x - radius, z),
            (x, z + radius), (x, z - radius))


def ring_probes(x, z, radius):
    for i in range(RAY_COUNT):
        a = i * tau / RAY_COUNT
        yield x + radius * cos(a), z + radius * sin(a)


def vertical_clear(mesh, probes, start, end):
    return not any(mesh.crosses_vertical(x, z, start, end) for x, z in probes)


def mounting_open(mesh, x, y, z):
    return not mesh.covered(x, z, y, GRID['plane_tolerance'])


def entry_clear(mesh, probes, y, bottom):
    return vertical_clear(mesh, probes, y - GRID['probe_depth'],
                          bottom + GRID['probe_start'])


def has_roof(mesh, x, y, z, depth):
    return mesh.crosses_vertical(x, z, y - GRID['probe_depth'], y - depth)


def bearing_contacts(mesh, x, y, z, radius=8):
    """Cardinal bearing observations, in +X, -X, +Z, -Z order."""
    for dx, dz in ((radius, 0), (-radius, 0), (0, radius), (0, -radius)):
        yield mesh.covered(x + dx, z + dz, y, GRID['plane_tolerance'])


def radial_contacts(mesh, x, y, z):
    """Sample radial clearance at an actual slice of the mesh."""
    contacts = []
    for i in range(RAY_COUNT):
        a = i * tau / RAY_COUNT
        direction = (cos(a), 0, sin(a))
        distance = min((d for tri in mesh.triangles
                        if (d := _ray_hit(tri, (x, y, z), direction)) is not None),
                       default=float('inf'))
        if distance < STUD_RADIUS - CONTACT_TOLERANCE:
            return None
        if distance <= STUD_RADIUS + CONTACT_TOLERANCE:
            contacts.append(i)
    return contacts


def surrounds(contacts):
    return len(contacts) >= 3 and max(
        b - a for a, b in zip(contacts, contacts[1:] + [contacts[0] + RAY_COUNT])
    ) < RAY_COUNT / 2


def opposed_contacts(contacts):
    return any((i + RAY_COUNT // 2) % RAY_COUNT in contacts for i in contacts)
