"""Which parts move when a joint turns, including other joints on the same axis.

A one-piece joint counts as two nodes, its halves. Turning about a line cuts
every contact and every one-piece joint lying on that line; whatever stays
connected to the moving side follows it.
"""
from dataclasses import replace
from math import cos, radians, sin

from app.connect import Pose, SpatialHash
from app.connect.vec import apply, cross, dot, length, sub

from . import joints

PARALLEL = 1 - 1e-6
ON_LINE = .01
BALL_KINDS = frozenset({'ball', 'ball_socket'})


class Graph:
    def __init__(self, engine, model):
        self.engine, self.model = engine, model
        self.pieces = {p.id: p for p in model.pieces}
        self.links = {key: set() for key in self.pieces}
        for piece in model.pieces:
            for other in piece.contacts:
                if other in self.links:
                    self.links[piece.id].add(other)
                    self.links[other].add(piece.id)
        self._joints, self._contacts = {}, {}

    def joint(self, key):
        """The internal joint of a one-piece assembly, or None."""
        if key not in self._joints:
            part_id = self.engine._inventory_rules.geometry_id(self.model, self.pieces[key].part_id)
            self._joints[key] = joints.joint(self.engine.mechanics, part_id)[0]
        return self._joints[key]

    def bodies(self, key):
        return (0, 1) if self.joint(key) else (0,)

    def line(self, key):
        """World pivot and axis of a one-piece joint."""
        pose = self.pieces[key].pose
        return pose.point(self.joint(key).pivot), pose.direction((0, 1, 0))

    def _shape(self, key):
        """Geometry id whose connectors can be told apart by half."""
        piece = self.pieces[key]
        part_id = self.engine._inventory_rules.geometry_id(self.model, piece.part_id)
        if not self.joint(key):
            part_id = self.engine._inventory_rules.piece_geometry(self.model, piece)
            return part_id, self.engine.mechanics.info(part_id), None
        name = f'{part_id}{joints.SEPARATOR}{piece.joint_angle or 0:g}'
        info = self.engine.mechanics.info(name)
        return name, info, info.body_of

    def contacts(self, first, second):
        """(first body, second body, position, axis, is ball) per verified contact."""
        if (first, second) not in self._contacts:
            mechanics = self.engine.mechanics
            part_id, info, mine = self._shape(first)
            other_id, _, theirs = self._shape(second)
            index = SpatialHash()
            index.put(mechanics.placed(second, 0, other_id, self.pieces[second].pose))
            matched = set()
            pose = self.pieces[first].pose
            mechanics.check(part_id, pose, index, matched_pairs=matched)
            self._contacts[first, second] = [
                (mine[held] if mine else 0, theirs[index_] if theirs else 0,
                 pose.point(info.connectors[held].position),
                 pose.direction(info.connectors[held].axis),
                 info.connectors[held].kind in BALL_KINDS)
                for _, index_, held in sorted(matched)]
        return self._contacts[first, second]

    def externally_held(self, key, body):
        return any(not found or any(c[0] == body for c in found)
                   for found in (self.contacts(key, other) for other in self.links[key]))

    def group(self, start, pivot, axis, selected=None, skip=frozenset()):
        """Nodes that move with start when turning about the line."""
        moving, queue = {start}, [start]
        while queue:
            key, body = queue.pop()
            reached = set()
            for other in self.links[key] - skip:
                found = self.contacts(key, other)
                if not found:
                    # An unexplained contact holds everything together.
                    reached.update((other, b) for b in self.bodies(other))
                reached.update((other, theirs) for mine, theirs, *point in found
                               if mine == body and not all(
                                   on_line(pivot, axis, c[2:]) for c in found
                                   if c[:2] == (mine, theirs)))
            if self.joint(key):
                turns = on_line(pivot, axis, (*self.line(key), False)) and (
                    key == selected
                    or all(self.externally_held(key, b) for b in (0, 1)))
                if not turns:
                    reached.add((key, 1 - body))
            for node in reached - moving:
                moving.add(node)
                queue.append(node)
        return moving

    def turned(self, moving, pivot, axis, degrees):
        """Return {edits, carried} or {reason} for turning the moving nodes."""
        delta = about_line(pivot, axis, degrees)
        edits, carried = {}, []
        for piece in self.model.pieces:
            halves = [b for b in self.bodies(piece.id) if (piece.id, b) in moving]
            if not halves:
                continue
            carried.append(piece.id)
            if not degrees % 360:
                continue
            pose, angle = piece.pose, piece.joint_angle
            split = len(halves) < len(self.bodies(piece.id))
            if not split or halves == [0]:
                pose = snapped(delta.compose(pose))
            if split:
                sense = 1 if dot(self.line(piece.id)[1], axis) > 0 else -1
                change = degrees * sense if halves == [1] else -degrees * sense
                angle = joints.normalise((angle or 0) + change)
                if angle and self._self_collision(piece.id, angle):
                    return {'reason': 'joint_angle_blocked'}
            if piece.submodel_id:
                return {'reason': 'detach_from_submodel_first'}
            edits[piece.id] = replace(piece, pose=pose, joint_angle=angle)
        held = [key for key, piece in edits.items()
                if key in self.model.fixed and piece.pose != self.pieces[key].pose]
        if held:
            return {'reason': 'fixed_part_would_move', 'fixed_instance_ids': held}
        return {'edits': edits, 'carried': carried}

    def _self_collision(self, key, angle):
        part_id = self.engine._inventory_rules.geometry_id(self.model, self.pieces[key].part_id)
        (first, a), (second, b) = joints.info(self.engine.mechanics, part_id, angle).bodies
        return self.engine.mechanics.bodies_overlap(first, a, second, b)


def on_line(pivot, axis, point):
    position, direction, ball = point
    return ((ball or abs(dot(direction, axis)) >= PARALLEL)
            and length(cross(sub(position, pivot), axis)) <= ON_LINE)


def about_line(pivot, axis, degrees):
    """World rotation by an angle about the line through pivot along axis."""
    c, s = cos(radians(degrees)), sin(radians(degrees))
    x, y, z = axis
    matrix = (c + x*x*(1-c), x*y*(1-c) - z*s, x*z*(1-c) + y*s,
              y*x*(1-c) + z*s, c + y*y*(1-c), y*z*(1-c) - x*s,
              z*x*(1-c) - y*s, z*y*(1-c) + x*s, c + z*z*(1-c))
    matrix = tuple(round(v, 12) + 0.0 for v in matrix)
    return Pose(matrix, sub(pivot, apply(matrix, pivot)))


def snapped(pose):
    """Drop rounding residue, so turning back lands where the part started."""
    values = [round(v, 9) + 0.0 for v in pose.as_list()]
    position = [round(v, 3) if abs(v - round(v, 3)) < 1e-6 else v for v in values[:3]]
    return Pose.from_ldraw(position, values[3:])
