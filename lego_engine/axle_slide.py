"""Which parts can be slid along an axle in a test drive, and what goes with them.

Nothing records that a contact slides: a part with a hole on an axle moves along
it together with everything held to it, unless that reaches the axle again, a
part that stands still or a shock absorber.
"""
from dataclasses import dataclass

import numpy as np

from .axle_engagement import HOLES, engagement


@dataclass(frozen=True)
class Slide:
    group: frozenset  # The pieces that move together.
    point: tuple      # On the axle, and its unit direction.
    axis: tuple
    supports: tuple   # ((start, end) of the hole, (start, end) of the axle, hole moves) along the axis.


class Shafts:
    """The axles and the holes of a model's parts, where they stand."""

    def __init__(self, graph, parts, bearing):
        self.bearing = bearing
        self.axles, self.holes = {}, {}
        for key in parts:
            pose = graph.pieces[key].pose
            for connector in graph._shape(key)[1].connectors:
                kind = 'axles' if connector.kind == 'axle' else 'holes' if connector.kind in HOLES else None
                if kind:
                    getattr(self, kind).setdefault(key, []).append(
                        (np.asarray(pose.point(connector.position), dtype=float),
                         np.asarray(pose.direction(connector.axis), dtype=float), connector.length))

    def engaged(self, holed, shafted, axis=None):
        """(point, axis, hole span, axle span) of each of one part's holes on another's axle."""
        for centre, direction, length in self.holes.get(holed, ()):
            if axis is not None and abs(float(direction @ axis)) < .999:
                continue
            for point, way, long in self.axles.get(shafted, ()):
                along = axis if axis is not None else direction
                if abs(float(way @ direction)) < .999 or np.linalg.norm(np.cross(point - centre, along)) > .5:
                    continue
                hole, axle = (float((at - centre) @ along) for at in (centre, point))
                hole, axle = (hole - length / 2, hole + length / 2), (axle - long / 2, axle + long / 2)
                if min(hole[1], axle[1]) - max(hole[0], axle[0]) >= self.bearing - .001:
                    start = float(centre @ along)
                    yield centre, along, tuple(start + v for v in hole), tuple(start + v for v in axle)


def offers(graph, mates, shocks, fixed, instance_id, bearing):
    """The ways the part itself, through a hole of its own, can be slid along an axle.

    mates(first, second) is what the two pieces are known to mate by, as
    (freedom, connector of first, connector of second).
    """
    parts = [key for key in graph.pieces if key not in shocks]
    if instance_id not in parts:
        return []
    shafts = Shafts(graph, parts, bearing)
    lines = []
    for other in parts:
        for point, axis, *_ in shafts.engaged(instance_id, other) if other != instance_id else ():
            if not any(abs(float(axis @ d)) > .999 and np.linalg.norm(np.cross(point - p, d)) < .5
                       for p, d in lines):
                lines.append((point, axis))
    found = []
    for point, axis in lines:
        # Turned the same way whichever connector gave it.
        axis = axis * (1 if axis[np.argmax(np.abs(axis))] > 0 else -1)

        def slides(first, second):
            if not (any(shafts.engaged(first, second, axis)) or any(shafts.engaged(second, first, axis))):
                return False
            pose = graph.pieces[first].pose
            return all({a.kind, b.kind} - HOLES == {'axle'} and abs(float(np.dot(pose.direction(a.axis), axis))) > .999
                       for _, a, b in mates(first, second))

        group, waiting = {instance_id}, [instance_id]
        while waiting:
            key = waiting.pop()
            for other in graph.links[key]:
                if other not in group and not slides(key, other):
                    group.add(other)
                    waiting.append(other)
        if group & (set(fixed) | set(shocks)):
            continue
        supports = []
        for inside in group:
            for outside in parts:
                if outside in group:
                    continue
                supports += [(hole, axle, True) for *_, hole, axle in shafts.engaged(inside, outside, axis)]
                supports += [(hole, axle, False) for *_, hole, axle in shafts.engaged(outside, inside, axis)]
        if supports:
            found.append(Slide(frozenset(group), tuple(point.tolist()), tuple(axis.tolist()), tuple(supports)))
    return found


def carried(slide, offset, bearing):
    """Whether an axle still carries the moving parts after offset LDU along it.

    As much of the hole stays on the axle as construction asks for to hold it,
    and no less than what it turns in.
    """
    def overlap(hole, axle, hole_moves):
        if hole_moves:
            hole = (hole[0] + offset, hole[1] + offset)
        else:
            axle = (axle[0] + offset, axle[1] + offset)
        return min(hole[1], axle[1]) - max(hole[0], axle[0])

    return any(overlap(*support) >= max(bearing, engagement(support[0][1] - support[0][0])) - .001
               for support in slide.supports)
