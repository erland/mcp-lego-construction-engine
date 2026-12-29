"""Poses for a part with two sockets hung between two balls.

A steering link reaches from one ball to another, usually at no quarter turn of
the grid. Search proposes the pose through both balls whenever their centres
are as far apart as the sockets; the ordinary contact and collision checks then
decide. The link may roll about its own length, so the rolls that turn the
eyes towards the ball stems are offered, and the four square to the world.
"""
from itertools import combinations, permutations

from app.connect import Pose
from app.connect.kinds.ball import BALL, SOCKET
from app.connect.vec import cross, dot, length, normalise, scale, sub

from .mechanical_contacts import OBLIQUE_POSITION_EPSILON

# How far the balls' spacing may differ from the sockets', in LDU: what the
# contact check allows a part at an odd angle, for rounded stored poses.
PLAY = OBLIQUE_POSITION_EPSILON


def _across(direction, along):
    """The part of direction square to along, or None."""
    rest = sub(direction, scale(along, dot(direction, along)))
    return normalise(rest) if length(rest) > 1e-3 else None


def proposals(connectors, anchors):
    sockets = [c for c in connectors if c.kind == SOCKET]
    if len(sockets) != 2:
        return
    balls = [c for anchor in anchors for c in anchor.model_connectors if c.kind == BALL]
    near, far = sockets
    reach = length(sub(far.position, near.position))
    pairs = [(a, b) for a, b in combinations(balls, 2)
             if abs(length(sub(b.position, a.position)) - reach) <= PLAY]
    if not pairs:
        return
    along = normalise(sub(far.position, near.position))
    eye = _across(near.axis, along)
    if eye is None:
        return
    local = (along, eye, cross(along, eye))
    for pair in pairs:
        for first, second in permutations(pair):
            target = normalise(sub(second.position, first.position))
            seen = []
            for wanted in (first.axis, second.axis, (0, 1, 0), (1, 0, 0), (0, 0, 1)):
                side = _across(wanted, target)
                if side is None:
                    continue
                for turned in (side, scale(side, -1)):
                    if any(dot(turned, other) > 1 - 1e-6 for other in seen):
                        continue
                    seen.append(turned)
                    world = (target, turned, cross(target, turned))
                    rotation = tuple(round(float(sum(world[k][row] * local[k][column] for k in range(3))), 12) + 0.0
                                     for row in range(3) for column in range(3))
                    yield Pose(rotation, sub(first.position, Pose(rotation, (0, 0, 0)).point(near.position)))
