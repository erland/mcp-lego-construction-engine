"""A bar pushed into an axle hole.

A 3.18 mm bar is wider than the waist of the cross, so the four inner corners
of an axle hole grip it anywhere along its length, at any angle about itself.
"""
from app.connect.connector import Connector
from app.connect.kinds import Freedom, Mate, parallel
from app.connect.kinds.axle import AXLE_HOLE, AxleHoleKind
from app.connect.vec import IDENTITY, Pose, add, dot, length, scale, sub

FAMILY = 'bar_hole'


class AxleHoleWithBar(AxleHoleKind):
    """The pinned axle hole, which also takes a bar."""
    mates_with = frozenset({'bar'})

    def mate(self, hole: Connector, bar: Connector) -> Mate | None:
        half = hole.length / 2
        if not parallel(hole.axis, bar.axis) or not 0 < hole.length <= bar.length + .01:
            return None
        # The whole hole sits on the bar, as near as possible to where it is.
        t = min(max(dot(sub(hole.position, bar.position), bar.axis), half), max(half, bar.length - half))
        move = sub(add(bar.position, scale(bar.axis, t)), hole.position)
        return Mate(Pose(IDENTITY, move), length(move), Freedom.hinge(bar.axis, -180.0, 180.0), t, half)
