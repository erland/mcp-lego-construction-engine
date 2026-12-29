"""Links between two balls while something moves.

A link only keeps the distance between its balls. When one ball moves, the side
holding the other turns about the line where it meets the fixed parts, far
enough to restore that distance; one unknown angle per link, solved exactly.
A shock absorber between two pins keeps nothing: it follows both its eyes and
is pushed together as far as they come closer.
"""
from math import acos, atan2, degrees, hypot

from app.connect import Pose
from app.connect.kinds.ball import BALL, SOCKET
from app.connect.vec import add, cross, dot, length, scale, sub

from .joint_graph import Graph, ON_LINE, about_line, on_line, snapped
from .mechanical_contacts import OBLIQUE_POSITION_EPSILON
from . import telescopic

PLAY = OBLIQUE_POSITION_EPSILON
# How far a stored ball may sit from the socket that holds it, in LDU.
SEATED = .5


def solve(ball, target, pivot, axis, distance):
    """Angles that put the turned ball ``distance`` from the target, and the reach.

    The ball runs round a circle about the joint, so the squared distance is a
    constant plus a sine wave of the angle: there are two solutions, one where
    the reach ends, or none.
    """
    offset = sub(ball, pivot)
    height = scale(axis, dot(offset, axis))
    radial = sub(offset, height)
    apart = sub(add(pivot, height), target)
    constant = dot(apart, apart) + dot(radial, radial)
    a, b = 2 * dot(apart, radial), 2 * dot(apart, cross(axis, radial))
    swing = hypot(a, b)
    reach = tuple(max(constant + v, 0) ** .5 for v in (-swing, swing))
    wanted = distance * distance - constant
    if swing < 1e-9 or abs(wanted) > swing * (1 + 1e-9):
        return (), reach
    middle, spread = atan2(b, a), acos(max(-1.0, min(1.0, wanted / swing)))
    found = []
    for angle in (middle - spread, middle + spread):
        value = round((degrees(angle) + 180) % 360 - 180, 6) + 0.0
        value = 180.0 if value == -180 else value
        if value not in found:
            found.append(value)
    return tuple(sorted(found, key=abs)), reach


class Linkage:
    def __init__(self, engine, model, graph=None):
        self.model = model
        self.graph = graph or Graph(engine, model)
        self.pieces = self.graph.pieces
        connectors = {key: engine.mechanics.info(
            engine._inventory_rules.piece_geometry(model, piece)).connectors
            for key, piece in self.pieces.items()}
        self.balls = {key: [self.pieces[key].pose.point(c.position) for c in found if c.kind == BALL]
                      for key, found in connectors.items()}
        # link id -> ((socket point, ball's part), (socket point, ball's part))
        self.links = {}
        for key, found in connectors.items():
            sockets = [self.pieces[key].pose.point(c.position) for c in found if c.kind == SOCKET]
            if len(sockets) != 2:
                continue
            ends = [(point, other) for point in sockets for other in self.graph.links[key]
                    if any(length(sub(ball, point)) <= SEATED for ball in self.balls[other])]
            if len(ends) == 2 and ends[0][0] != ends[1][0]:
                self.links[key] = tuple(ends)

        # shock id -> ((cylinder eye, part holding it or None), (piston eye, the same))
        self.shocks = {}
        for key, piece in self.pieces.items():
            if not engine.mechanics.telescopic(engine._inventory_rules.geometry_id(model, piece.part_id)):
                continue
            eyes = [piece.pose.point((0, 0, 0)),
                    piece.pose.point((0, telescopic.LENGTH - (piece.compression or 0), 0))]
            held = {}
            for other in sorted(self.graph.links[key]):
                for contact in self.graph.contacts(key, other):
                    for number, eye in enumerate(eyes):
                        if length(sub(contact[2], eye)) <= SEATED:
                            held[number] = other
            self.shocks[key] = tuple((eye, held.get(number)) for number, eye in enumerate(eyes))

    def body(self, start):
        """What hangs together with a part, up to the fixed parts, links and shocks."""
        moving, queue = {start}, [start]
        while queue:
            for other in self.graph.links[queue.pop()]:
                if (other not in moving and other not in self.model.fixed and other not in self.links
                        and other not in self.shocks):
                    moving.add(other)
                    queue.append(other)
        return moving

    def joint_line(self, body):
        """(pivot, axis) where a body meets the fixed parts, or None if not one line."""
        found = []
        for key in body:
            for other in self.graph.links[key]:
                if other in self.model.fixed:
                    contacts = self.graph.contacts(key, other)
                    if not contacts:
                        return None
                    found.extend(contacts)
        if not found:
            return None
        straight = [c for c in found if not c[4]]
        if straight:
            pivot, axis = straight[0][2], straight[0][3]
        else:
            apart = [c[2] for c in found if length(sub(c[2], found[0][2])) > ON_LINE]
            if not apart:
                return None
            pivot, axis = found[0][2], sub(apart[0], found[0][2])
            axis = tuple(v / length(axis) for v in axis)
        if max(axis, key=abs) < 0:
            axis = tuple(-v + 0.0 for v in axis)
        return (pivot, axis) if all(on_line(pivot, axis, c[2:]) for c in found) else None

    def follow(self, moved):
        """Given new poses of the driven parts, turn the far sides and carry links and shocks.

        moved maps instance id to pose. Returns (all new poses, solved joints,
        compression of each shock that followed), or (None, refusal, None).
        """
        poses, solved, turned = dict(moved), [], {}

        def at(key, point):
            """Where a point on a part is after the move."""
            if key not in poses:
                return point
            old, new = self.pieces[key].pose, poses[key]
            return new.point(_local(old, point))

        for link, ((near, first), (far, second)) in self.links.items():
            if (first in moved) == (second in moved):
                continue
            (point, driven), (other_point, held) = (((near, first), (far, second)) if first in moved
                                                    else ((far, second), (near, first)))
            refusal = {'link_instance_id': link}
            if held in self.model.fixed:
                return None, {'reason': 'link_end_is_fixed', **refusal}, None
            body = self.body(held)
            line = self.joint_line(body)
            if line is None:
                return None, {'reason': 'link_side_locked', **refusal}, None
            spacing = length(sub(other_point, point))
            target = at(driven, point)
            angles, (low, high) = solve(other_point, target, *line, spacing)
            if not angles:
                return None, {'reason': 'link_cannot_reach', **refusal,
                              'min_ldu': round(low, 3), 'max_ldu': round(high, 3),
                              'needed_ldu': round(spacing, 3)}, None
            angle = angles[0]  # the nearest to where it stands
            if held not in turned:
                delta = about_line(*line, angle)
                for key in body:
                    poses[key] = snapped(delta.compose(self.pieces[key].pose))
                    turned[key] = angle
                solved.append({'link_instance_id': link, 'pivot_ldu': line[0], 'axis_ldraw': line[1],
                               'rotate_deg': angle,
                               'instance_ids': [p.id for p in self.model.pieces if p.id in body]})
        for link, ((near, first), (far, second)) in self.links.items():
            if first not in poses and second not in poses:
                continue
            start, end = at(first, near), at(second, far)
            if abs(length(sub(end, start)) - length(sub(far, near))) > PLAY:
                # Another link would need a second joint to move.
                return None, {'reason': 'link_cannot_follow', 'link_instance_id': link}, None
            poses[link] = _hung(self.pieces[link].pose, near, far, start, end)
        squeezed = {}
        for shock, ((near, first), (far, second)) in self.shocks.items():
            if first not in poses and second not in poses:
                continue
            start, end = at(first, near), at(second, far)
            needed = telescopic.LENGTH - length(sub(end, start))
            if not -PLAY <= needed <= telescopic.TRAVEL + PLAY:
                return None, {'reason': 'shock_beyond_travel', 'shock_instance_id': shock,
                              'needed_compression_ldu': round(needed, 3),
                              'max_compression_ldu': telescopic.TRAVEL}, None
            squeezed[shock] = round(min(telescopic.TRAVEL, max(0.0, needed)), 3) or None
            poses[shock] = _hung(self.pieces[shock].pose, near, far, start, end)
        return poses, solved, squeezed


def _local(pose, point):
    """A world point in the part's own coordinates."""
    offset = sub(point, pose.translation)
    return tuple(sum(pose.rotation[3 * row + column] * offset[row] for row in range(3))
                 for column in range(3))


def _hung(pose, near, far, start, end):
    """The link's pose with its sockets moved from near, far to start, end, rolled as little as possible."""
    before, after = sub(far, near), sub(end, start)
    normal = cross(before, after)
    size = length(normal)
    if size > 1e-9:
        turn = about_line(near, tuple(v / size for v in normal), degrees(atan2(size, dot(before, after))))
        pose = turn.compose(pose)
    return snapped(Pose(pose.rotation, add(pose.translation, sub(start, near))))
