"""Technic engine pistons sliding in their cylinders.

A cylinder's bore has radius 12, the piston's own. The piston stands the right
way up anywhere along its travel: its origin from 12 to 40 LDU below the top of
the cylinder, so that it stays inside the part.
"""
from dataclasses import replace

from app.connect.connector import make
from app.connect.kinds import register

from .connector_family import Family, Slide, seated

BORE = 'piston_bore'
PISTON = 'piston'
# The bore connector starts at the shallow end and runs the length of the travel.
TOP, TRAVEL = 12, 28
# Every cylinder is drawn with this body subfile.
CYLINDERS = frozenset({'2850a.dat', '2850b.dat'})
PISTONS = frozenset({'2851.dat'})

register(Slide(BORE, PISTON, rail=True))
register(Slide(PISTON, BORE, rail=False))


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
