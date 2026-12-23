"""Doors, shutters, car roofs and windscreens that turn on pins.

FormBlocks describes no connector for these, so each family records where its
frame holds the pins, read from the holes and pins in the LDraw geometry.
"""
from dataclasses import replace

from app.connect.connector import make
from app.connect.kinds import Kind, line_mate, register

HOLE = 'pin_hinge_frame'
PIN = 'pin_hinge_leaf'
KINDS = frozenset({HOLE, PIN})

# file: (family, pivot points in the part's own coordinates)
FRAMES = {
    '60596.dat': ('door_1x4x6', ((-32, 4, 5), (32, 4, 5))),
    # Two panes hang in this frame, one from each side.
    '60594.dat': ('pane_1x4x3', ((-33, 5, 3.5), (33, 5, 3.5))),
    '3853.dat': ('shutter_1x2x3', ((-40, 4, -12), (40, 4, -12))),
    '4071.dat': ('door_2x6x7', ((48, 84, -14.5),)),
    '4130.dat': ('door_2x4x5', ((-28, 8, -14),)),
    '4214.dat': ('car_roof', ((0, -4, 6),)),
    '4315.dat': ('car_roof', ((0, 4, -14),)),
}
LEAVES = {
    '60616a.dat': ('door_1x4x6', (0, 4, 0)),
    '60616b.dat': ('door_1x4x6', (0, 4, 0)),
    '60621.dat': ('door_1x4x6', (0, 4, 0)),
    '60623.dat': ('door_1x4x6', (-1, 4, 0)),
    '60607.dat': ('pane_1x4x3', (0, 0, 0)),
    '60608.dat': ('pane_1x4x3', (0, 0, 0)),
    '3856.dat': ('shutter_1x2x3', (0, 4, 0)),
    '145.dat': ('shutter_1x2x3', (0, 4, 0)),
    '4072.dat': ('door_2x6x7', (0, 0, 0)),
    '4131.dat': ('door_2x4x5', (0, 0, 0)),
    '4213.dat': ('car_roof', (0, 4, 36)),
    '2349a.dat': ('car_roof', (0, 4, 36)),
    '2349b.dat': ('car_roof', (0, 4, 36)),
    '2620.dat': ('car_roof', (0, 0, 0)),
    '960.dat': ('car_roof', (0, 0, 0)),
}


class _Half(Kind):
    body = True
    version = '1'
    line = True

    def __init__(self, name, partner):
        self.name = name
        self.mates_with = frozenset({partner})

    def claims(self, file_name):
        return False

    def mate(self, a, b):
        # A pin only fits the frames of its own family.
        return line_mate(a, b) if a.source == b.source else None


class _Seat(_Half):
    """A seat has a right way up, unlike a pin that may enter from either end."""

    def mate(self, a, b):
        if sum(x * y for x, y in zip(a.axis, b.axis)) <= 0:
            return None
        return super().mate(a, b)


register(_Half(HOLE, PIN))
register(_Half(PIN, HOLE))


def augment(info):
    if info.name in FRAMES:
        family, points = FRAMES[info.name]
        kind = HOLE
    elif info.name in LEAVES:
        family, point = LEAVES[info.name]
        kind, points = PIN, (point,)
    else:
        return info
    # Doors and shutters hang on upright pins, roofs on level ones.
    axis = (1, 0, 0) if family == 'car_roof' else (0, 1, 0)
    added = tuple(make(kind, p, axis, source=family) for p in points)
    return replace(info, connectors=(*info.connectors, *added))
