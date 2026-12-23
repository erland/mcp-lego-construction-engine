"""Stud seats beside the underside tubes that the LDraw source declares.

A tube under a roof exists to grip the studs in the four cells around it, at
whatever height it sits and whatever category the part has. The full mesh must
still show that a stud enters there and is held from around.
"""
from dataclasses import replace
from itertools import product
from re import fullmatch

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds.stud import DATA

from .city_wheels import oriented_references
from .stud_geometry import (
    BRICK_HEIGHT, CONTACT_TOLERANCE, GRID, STUD_RADIUS,
    bearing_contacts, cardinal_probes, encircles, entry_clear, has_roof,
    mounting_open, ring_probes, tube_bearing, vertical_clear, wall_contacts,
)

SOURCE = 'cavity:tube_grid'
# Some moulded walls sit slightly further from the stud than the standard
# tolerance. The declared tube is the extra evidence that allows for it.
TUBE_REACH = .75


def tube_rims(root, reference, pose=Pose(), stack=()):
    """(x, rim height, z) of every upright underside tube of a part."""
    if len(stack) >= 16 or reference in stack:
        return
    path = root / 'parts' / reference
    if not path.is_file():
        return
    for name, local, _ in oriented_references(path):
        transformed = pose.compose(local)
        if fullmatch(r'stud4[a-z0-9]*\.dat', name):
            start, end = transformed.point((0, 0, 0)), transformed.point((0, -4, 0))
            if abs(start[0]-end[0]) + abs(start[2]-end[2]) < 1e-6 and start != end:
                yield start[0], max(start[1], end[1]), start[2]
        elif fullmatch(r'(?:s/)?[a-z0-9][a-z0-9_-]*\.dat', name):
            yield from tube_rims(root, name, transformed, (*stack, reference))


def clean(value):
    """Snap the roundoff of composed source transforms to the half-LDU lattice."""
    nearest = round(value * 2) / 2
    return nearest if abs(value - nearest) <= .05 else round(value, 3)


def held(mesh, x, y, z):
    """A stud enters from below, rises its full height and is held all round."""
    probes = [*cardinal_probes(x, z, GRID['probe_radius']),
              *ring_probes(x, z, STUD_RADIUS - CONTACT_TOLERANCE)]
    bottom = mesh.bottom()
    if not (mounting_open(mesh, x, y, z) and entry_clear(mesh, probes, y, bottom)
            and vertical_clear(mesh, probes, y - DATA['stud']['height'] + .1, y - .1)
            and has_roof(mesh, x, y, z, BRICK_HEIGHT)
            and (any(bearing_contacts(mesh, x, y, z)) or tube_bearing(mesh, x, y, z))):
        return False
    return all((angles := wall_contacts(mesh, x, y - depth, z, reach=TUBE_REACH)) is not None
               and encircles(angles) for depth in (.5, GRID['ray_height'], 3.5))


def augment(root, service, info):
    if not info.found or info.shape.bounds is None:
        return info
    rims = set(tube_rims(root, info.name))
    if not rims:
        return info
    half = GRID['pitch'] / 2
    existing = [c.position for c in info.connectors if c.kind == 'anti_stud' and c.axis[1] > .99]
    candidates = {(clean(x+dx), clean(y), clean(z+dz))
                  for x, y, z in rims for dx, dz in product((-half, half), repeat=2)}
    missing = sorted(p for p in candidates
                     if not any(max(abs(a-b) for a, b in zip(p, q)) < .1 for q in existing))
    if not missing:
        return info
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return info
    seats = tuple(make('anti_stud', p, (0, 1, 0), source=SOURCE) for p in missing if held(walk.mesh, *p))
    return replace(info, connectors=(*info.connectors, *seats)) if seats else info
