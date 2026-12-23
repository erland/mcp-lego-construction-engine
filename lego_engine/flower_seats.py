"""The three flower seats on the plant stem 3741a.

FormBlocks describes neither half. The seats are the ones LDraw records in the
stem's help text and builds in its shortcut 3741ac01: collars 16.25, 21.25 and
26.25 LDU up three arms that lean 15 degrees, a third of a turn apart.
"""
from dataclasses import replace
from math import cos, radians, sin

from app.connect.connector import make
from app.connect.kinds import register

from .connector_family import Family, Seat, seated

STEM = 'flower_stem'
HEAD = 'flower_head'
# The flower's hole closes on the arm; this much around its axis is the grip.
GRIP_RADIUS = 4

register(Seat(STEM, HEAD))
register(Seat(HEAD, STEM))


def _seat(turn, collar):
    lean_cos, lean_sin = cos(radians(15)), sin(radians(15))
    c, s = cos(radians(turn)), sin(radians(turn))
    # A flower's origin is 2 LDU above the underside that rests on the collar.
    height = collar + 2
    z = 10.25 + height * lean_sin
    return make(STEM, (s * z, -height * lean_cos, c * z),
                (s * lean_sin, lean_cos, c * lean_sin), ref=(c, 0, -s), source='flower')


def augment(info):
    if info.name == '3741a.dat':
        added = (_seat(0, 16.25), _seat(-120, 21.25), _seat(120, 26.25))
    elif info.name == '3742.dat':
        added = (make(HEAD, (0, 0, 0), (0, 1, 0), ref=(1, 0, 0), source='flower'),)
    else:
        return info
    return replace(info, connectors=(*info.connectors, *added))


def grips(mechanics, a, a_pose, b, b_pose):
    return [(c.position, GRIP_RADIUS, None) for c in seated(mechanics, a, a_pose, b, b_pose, (STEM, HEAD))]


FAMILY = Family(augment, pairs=((STEM, HEAD),), mounts=frozenset({STEM, HEAD}), aligns=True,
                grips=grips, refinement='flower_seat')
