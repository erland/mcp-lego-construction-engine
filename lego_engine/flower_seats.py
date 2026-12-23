"""The three flower seats on the plant stem 3741a.

FormBlocks describes neither half. The seats are the ones LDraw records in the
stem's help text and builds in its shortcut 3741ac01: collars 16.25, 21.25 and
26.25 LDU up three arms that lean 15 degrees, a third of a turn apart.
"""
from dataclasses import replace
from math import cos, radians, sin

import numpy as np
from app.connect import Pose, solid
from app.connect.connector import make
from app.connect.kinds import register

from . import figure_seats
from .pin_hinges import _Seat

STEM = 'flower_stem'
HEAD = 'flower_head'
KINDS = frozenset({STEM, HEAD})
# The flower's hole closes on the arm; this much around its axis is the grip.
GRIP_RADIUS = 4

register(_Seat(STEM, HEAD))
register(_Seat(HEAD, STEM))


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


def proposals(moving, fixed):
    """The pose that sits one half squarely on the other, however that one is turned."""
    pair = {moving.kind, fixed.kind}
    if pair not in ({STEM, HEAD}, *map(set, figure_seats.PAIRS)):
        return
    def frame(c):
        x, y = c.ref, c.axis
        z = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
        return (x, y, z)
    a, b = frame(moving), frame(fixed)
    rotation = tuple(sum(b[k][row] * a[k][column] for k in range(3))
                     for row in range(3) for column in range(3))
    turned = Pose(rotation, (0, 0, 0)).point(moving.position)
    yield Pose(rotation, tuple(f - t for f, t in zip(fixed.position, turned)))


def _seated(mechanics, fixed, fixed_pose, moving, moving_pose, kinds):
    """Connectors of the moving part that sit exactly in the fixed one."""
    return tuple(
        grip for seat in fixed.connectors if seat.kind == kinds[0]
        for grip in moving.connectors if grip.kind == kinds[1]
        for mate in (mechanics.service.registry.mate(seat.placed(fixed_pose), grip.placed(moving_pose)),)
        if mate is not None and mate.residual < .005)


def _grips(mechanics, a, a_pose, b, b_pose):
    """What the second part grips the first with, and how far around that reaches."""
    found = [(grip.position, radius) for kinds, radius in (
        ((STEM, HEAD), GRIP_RADIUS), ((figure_seats.NECK, figure_seats.HEAD), GRIP_RADIUS))
        for grip in _seated(mechanics, a, a_pose, b, b_pose, kinds)]
    if figure_seats.mould(b.name) in figure_seats.LEGS:
        for foot in figure_seats.FEET:
            world = b_pose.point(foot)
            if any(c.kind == 'stud' and sum((x - y)**2 for x, y in zip(a_pose.point(c.position), world)) < .01
                   for c in a.connectors):
                found.append((foot, figure_seats.FOOT_GRIP_RADIUS))
    return found


def seat_overlap(mechanics, a, a_pose, b, b_pose, tolerance):
    """False when seated parts only overlap where one grips the other."""
    for stem, stem_pose, head, head_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
        grips = _grips(mechanics, stem, stem_pose, head, head_pose)
        if not grips:
            continue
        shape, other = mechanics.solids.get(head.name), mechanics.solids.get(stem.name)
        if shape is None or other is None:
            return True
        filled = np.argwhere(shape.grid)
        cells = shape.origin + (filled + .5) * shape.step
        grid = shape.grid.copy()
        for centre, radius in grips:
            near = (cells[:, 0] - centre[0])**2 + (cells[:, 2] - centre[2])**2 <= radius**2
            if radius == figure_seats.FOOT_GRIP_RADIUS:
                near &= cells[:, 1] > centre[1] - 6   # only as deep as a stud
            grid[tuple(filled[near].T)] = False
        return solid.meet(replace(shape, grid=grid), head_pose, other, stem_pose).depth > tolerance
    return True
