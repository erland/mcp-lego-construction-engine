"""Technic engine pistons sliding in their cylinders.

A cylinder's bore has radius 12, the piston's own. The piston stands the right
way up anywhere along its travel: its origin from 12 to 40 LDU below the top of
the cylinder, so that it stays inside the part.
"""
from dataclasses import replace

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds import Freedom, Kind, Mate, register
from app.connect.vec import dot, sub

from .connector_family import Family, seated

BORE = 'piston_bore'
PISTON = 'piston'
# The bore connector starts at the shallow end and runs the length of the travel.
TOP, TRAVEL = 12, 28
# Every cylinder is drawn with this body subfile.
CYLINDERS = frozenset({'2850a.dat', '2850b.dat'})
PISTONS = frozenset({'2851.dat'})


class Bore(Kind):
    name = BORE
    mates_with = frozenset({PISTON})
    body = True
    version = '1'
    line = True
    spans = True

    def claims(self, file_name):
        return False

    def mate(self, a, b):
        bore, piston = (a, b) if a.kind == BORE else (b, a)
        apart = sub(piston.position, bore.position)
        along = dot(apart, bore.axis)
        if dot(bore.axis, piston.axis) < 1 - 1e-6 or not -1e-6 <= along <= bore.length + 1e-6:
            return None
        aside = sub(apart, tuple(along * v for v in bore.axis))
        move = aside if a.kind == PISTON else tuple(-v for v in aside)
        return Mate(Pose(translation=tuple(-v for v in move)), dot(aside, aside)**.5,
                    Freedom.hinge(bore.axis, -180, 180))


class Piston(Bore):
    name = PISTON
    mates_with = frozenset({BORE})
    line = False
    spans = False


register(Bore())
register(Piston())


def augment(info):
    if info.name in CYLINDERS:
        added = make(BORE, (0, TOP, 0), (0, 1, 0), length=TRAVEL, source='engine')
    elif info.name in PISTONS:
        added = make(PISTON, (0, 0, 0), (0, 1, 0), source='engine')
    else:
        return info
    return replace(info, connectors=(*info.connectors, added))


def _grips(mechanics, first, first_pose, second, second_pose):
    """The room the piston takes in the bore of the second part."""
    return [(bore.position, 13, None) for bore in second.connectors
            if bore.kind == BORE and seated(mechanics, second, second_pose, first, first_pose, (BORE, PISTON))]


FAMILY = Family(augment, pairs=((BORE, PISTON),), mounts=frozenset({BORE, PISTON}),
                grips=_grips, refinement='piston_bore')
