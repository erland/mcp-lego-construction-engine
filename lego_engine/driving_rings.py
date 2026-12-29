"""The transmission driving ring sliding on its axle joiner.

The ring 18947 rides the ridges of the joiner 18948, either end first. In the
middle it is out of gear: its ends stand 2 LDU short of the clutch gears beside
the joiner. It moves up to 10 LDU either way, to the floor of the 8 LDU recess
in a clutch gear's face, where the two sets of dogs share a space the solid
model cannot interleave.
"""
from dataclasses import replace

from app.connect.connector import make
from app.connect.kinds import register
from app.connect.vec import dot, sub

from .connector_family import Family, Slide

RAIL = 'driving_ring_rail'
RING = 'driving_ring'
TRAVEL = 10
RAILS = frozenset({'18948.dat'})
RINGS = frozenset({'18947.dat'})
# Parts with dogs about their own Z, in a recess of each face they engage with.
CLUTCHES = frozenset({'18946.dat', '35185.dat', '35186.dat'})
# Between the middles of ring and clutch: ends touching, and fully engaged.
APART, ENGAGED = 38, 30
DOG_RADIUS = 15

register(Slide(RAIL, RING, rail=True, both_ways=True))
register(Slide(RING, RAIL, rail=False, both_ways=True))


def augment(info):
    if info.name in RAILS:
        added = make(RAIL, (0, 0, -TRAVEL), (0, 0, 1), length=2 * TRAVEL, source='driving_ring')
    elif info.name in RINGS:
        added = make(RING, (0, 0, 0), (0, 0, 1), source='driving_ring')
    else:
        return info
    return replace(info, connectors=(*info.connectors, added))


def _grips(mechanics, first, first_pose, second, second_pose):
    """The dogs of a clutch that the ring is pushed into."""
    if first.name not in RINGS or second.name not in CLUTCHES:
        return []
    origin = second_pose.point((0, 0, 0))
    axis = sub(second_pose.point((0, 0, 1)), origin)
    offset = sub(first_pose.point((0, 0, 0)), origin)
    ring_axis = sub(first_pose.point((0, 0, 1)), first_pose.point((0, 0, 0)))
    along = dot(offset, axis)
    coaxial = abs(dot(ring_axis, axis)) > 1 - 1e-6 and dot(offset, offset) - along**2 < 1e-6
    if not (coaxial and ENGAGED - 1e-6 <= abs(along) < APART):
        return []
    return [((0, 0, 0), DOG_RADIUS, None, 2)]


FAMILY = Family(augment, pairs=((RAIL, RING),), mounts=frozenset({RAIL, RING}),
                grips=_grips, refinement='clutch_dogs')
