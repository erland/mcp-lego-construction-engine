"""The bevel gears inside a differential.

Both cases hold two side gears on the output axles and one planet gear on a
stud between them. Each 12 tooth bevel gear 6589 has its 3 LDU hub against the
case, which puts its origin 17 LDU from the middle with its teeth inwards.
LDraw has no assembly of them, so the places are read from the cases.
"""
from dataclasses import replace

from app.connect.connector import make
from app.connect.kinds import register

from .connector_family import Family, Seat, seated

SEAT = 'differential_seat'
BEVEL = 'differential_bevel'
REACH = 17
# Where the planet's stud is, along the case's own Y.
PLANET = {'6573.dat': 1, '62821.dat': -1}
BEVELS = frozenset({'6589.dat'})
# 6573 has a bore through each end for the output axles, which its drawing
# gives no primitive for. 62821 draws peg holes there.
BORES = {'6573.dat': (30, 20)}  # centre from the middle, length

register(Seat(SEAT, BEVEL))
register(Seat(BEVEL, SEAT))


def augment(info):
    added = []
    if info.name in PLANET:
        side = PLANET[info.name]
        for position in ((0, side * REACH, 0), (0, 0, REACH), (0, 0, -REACH)):
            inwards = tuple(-v // REACH for v in position)
            added.append(make(SEAT, position, inwards, source='differential'))
        if info.name in BORES:
            centre, length = BORES[info.name]
            added += [make('pin_hole', (0, 0, end * centre), (0, 0, -end), length=length, source='differential')
                      for end in (1, -1)]
    elif info.name in BEVELS:
        added.append(make(BEVEL, (0, 0, 0), (0, 0, 1), source='differential'))
    else:
        return info
    return replace(info, connectors=(*info.connectors, *added))


def _grips(mechanics, first, first_pose, second, second_pose):
    """The planet's stud, which its gear's axle hole takes."""
    side = PLANET.get(second.name)
    if side is None:
        return []
    planet = (0, side * REACH, 0)
    return [(planet, 4, None) for seat in second.connectors
            if seat.kind == SEAT and tuple(seat.position) == planet
            and any(mate.kind == BEVEL and seated(
                mechanics, second, second_pose, first, first_pose, (SEAT, BEVEL)) for mate in first.connectors)]


FAMILY = Family(augment, pairs=((SEAT, BEVEL),), mounts=frozenset({SEAT, BEVEL}),
                grips=_grips, refinement='differential_stud')
