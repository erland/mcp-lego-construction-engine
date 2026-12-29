"""Building blocks for connector families whose positions this service records.

A family is one module that says, in a ``FAMILY`` value, which connectors it
adds to parts, which of them mate, and any placement or collision rule they
need. ``connector_registry`` lists the families.
"""
from dataclasses import dataclass, replace
from typing import Callable

import numpy as np
from app.connect import Pose, solid
from app.connect.kinds import Freedom, Kind, Mate, line_mate
from app.connect.vec import dot, sub


@dataclass(frozen=True)
class Family:
    augment: Callable                # PartInfo -> PartInfo with the family's connectors
    pairs: tuple = ()                # connector kinds that mate as a seat or pivot
    mounts: frozenset = frozenset()  # kinds that alone make a part placeable
    aligns: bool = False             # the pairs fit one way, given by their reference directions
    grips: Callable | None = None    # (mechanics, a, a_pose, b, b_pose) -> [(centre, radius, depth)] of b
    refinement: str | None = None    # evidence name for an overlap the grips explain
    vetoes: Callable | None = None   # (moving, anchor) -> True when an otherwise good mate is wrong


class Half(Kind):
    """One half of a pair; it only fits connectors recorded from the same source."""

    body = True
    version = '1'
    line = True

    def __init__(self, name, partner):
        self.name = name
        self.mates_with = frozenset({partner})

    def claims(self, file_name):
        return False

    def mate(self, a, b):
        return line_mate(a, b) if a.source == b.source else None


class Seat(Half):
    """A seat has a right way up, unlike a pin that may enter from either end."""

    def mate(self, a, b):
        if sum(x * y for x, y in zip(a.axis, b.axis)) <= 0:
            return None
        return super().mate(a, b)


class Slide(Kind):
    """A part that sits anywhere along a stretch of another.

    The rail's connector starts at one end of the travel and is as long as it.
    With ``both_ways`` the sliding part may be turned end for end.
    """

    body = True
    version = '1'

    def __init__(self, name, partner, *, rail, both_ways=False):
        self.name, self.mates_with = name, frozenset({partner})
        self.rail = self.line = self.spans = rail
        self.both_ways = both_ways

    def claims(self, file_name):
        return False

    def mate(self, a, b):
        rail, slider = (a, b) if a.length else (b, a)
        apart = sub(slider.position, rail.position)
        along = dot(apart, rail.axis)
        turned = dot(rail.axis, slider.axis)
        if (abs(turned) if self.both_ways else turned) < 1 - 1e-6 or not -1e-6 <= along <= rail.length + 1e-6:
            return None
        aside = sub(apart, tuple(along * v for v in rail.axis))
        move = tuple(-v for v in aside) if a is rail else aside
        return Mate(Pose(translation=move), dot(aside, aside)**.5, Freedom.hinge(rail.axis, -180, 180))


def aligned_pose(moving, fixed):
    """The pose that sits one half squarely on the other, however that one is turned."""
    def frame(c):
        x, y = c.ref, c.axis
        z = (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
        return (x, y, z)
    a, b = frame(moving), frame(fixed)
    rotation = tuple(sum(b[k][row] * a[k][column] for k in range(3))
                     for row in range(3) for column in range(3))
    turned = Pose(rotation, (0, 0, 0)).point(moving.position)
    return Pose(rotation, tuple(f - t for f, t in zip(fixed.position, turned)))


def seated(mechanics, fixed, fixed_pose, moving, moving_pose, kinds):
    """Connectors of the moving part that sit exactly in the fixed one."""
    return tuple(
        grip for seat in fixed.connectors if seat.kind == kinds[0]
        for grip in moving.connectors if grip.kind == kinds[1]
        for mate in (mechanics.service.registry.mate(seat.placed(fixed_pose), grip.placed(moving_pose)),)
        if mate is not None and mate.residual < .005)


def grips_explain_overlap(mechanics, a, a_pose, b, b_pose, grips, tolerance):
    """True when two parts only overlap where one grips the other.

    Each grip is a cylinder of the second part, given in its own coordinates,
    around an upright axis unless a fourth value names another (0 X, 2 Z);
    ``depth`` limits how far above the centre an upright one reaches.
    """
    for first, first_pose, second, second_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
        found = grips(mechanics, first, first_pose, second, second_pose)
        if not found:
            continue
        shape, other = mechanics.solids.get(second.name), mechanics.solids.get(first.name)
        if shape is None or other is None:
            return False
        filled = np.argwhere(shape.grid)
        cells = shape.origin + (filled + .5) * shape.step
        grid = shape.grid.copy()
        for centre, radius, depth, *axis in found:
            near = sum((cells[:, i] - centre[i])**2 for i in range(3) if i != (axis or [1])[0]) <= radius**2
            if depth is not None:
                near &= cells[:, 1] > centre[1] - depth
            grid[tuple(filled[near].T)] = False
        return not solid.meet(replace(shape, grid=grid), second_pose, other, first_pose).depth > tolerance
    return False
