"""Swing parts about the joint they share with the rest of the model.

One rule covers bars in clips, click hinges, swivel and tilt hinges,
turntables and single studs: a group of parts can turn when every contact
that holds it to the other side lies on one line.
"""
from dataclasses import replace
from math import cos, radians, sin

from app.connect import Pose, SpatialHash
from app.connect.vec import apply, cross, dot, length, sub

from .joint_edit import clean

PARALLEL = 1 - 1e-6
ON_LINE = .01


def plan(engine, model, instance_id, on_instance_id, rotate_deg, axis_ldraw=None):
    """Return {edits, axis, pivot, carried} or {reason}."""
    pieces = {p.id: p for p in model.pieces}
    if instance_id not in pieces or on_instance_id not in pieces:
        raise ValueError('Unknown instance')
    if instance_id == on_instance_id:
        raise ValueError('instance_id and on_instance_id must differ')
    links = {key: set() for key in pieces}
    for piece in model.pieces:
        for other in piece.contacts:
            if other in links:
                links[piece.id].add(other)
                links[other].add(piece.id)
    if on_instance_id not in links[instance_id]:
        return {'reason': 'not_connected'}

    found = contact_points(engine, model, pieces[instance_id], on_instance_id)
    if not found:
        return {'reason': 'unsupported_joint_attachment'}
    pivot, axis, ball = found[0]
    if ball:
        # A ball turns about any line through its centre; two balls fix one.
        others = [p for p, _, is_ball in found if is_ball and length(sub(p, pivot)) > ON_LINE]
        if axis_ldraw is not None:
            axis = tuple(float(v) for v in axis_ldraw)
        elif others:
            axis = sub(others[0], pivot)
        else:
            return {'reason': 'ball_joint_needs_axis'}
        if length(axis) < 1e-9:
            raise ValueError('axis_ldraw must not be zero')
        axis = tuple(v / length(axis) + 0.0 for v in axis)
    elif axis_ldraw is not None:
        return {'reason': 'axis_only_for_ball_joints'}
    # A fixed sign: positive along the axis component with the largest size.
    if axis_ldraw is None and max(axis, key=abs) < 0:
        axis = tuple(-v + 0.0 for v in axis)

    def hinged(a, b):
        points = contact_points(engine, model, pieces[a], b)
        return bool(points) and all(on_line(pivot, axis, p) for p in points)

    if not all(on_line(pivot, axis, p) for p in found):
        return {'reason': 'joint_locked'}
    moving, queue = {instance_id}, [instance_id]
    while queue:
        current = queue.pop()
        for other in links[current] - moving:
            if not hinged(current, other):
                moving.add(other)
                queue.append(other)
    if on_instance_id in moving:
        # Something else holds the two sides together off the joint line.
        return {'reason': 'joint_bridged'}
    if any(pieces[key].submodel_id for key in moving):
        return {'reason': 'detach_from_submodel_first'}
    delta = about_line(pivot, axis, rotate_deg)
    edits = {}
    if rotate_deg % 360:
        edits = {key: replace(pieces[key], pose=snapped(delta.compose(pieces[key].pose)))
                 for key in moving}
    return {'edits': edits, 'axis': axis, 'pivot': pivot,
            'carried': [p.id for p in model.pieces if p.id in moving and p.id != instance_id]}


def snapped(pose):
    """Drop rounding residue, so swinging back lands where the part started."""
    pose = clean(pose)
    values = [round(v, 3) if abs(v - round(v, 3)) < 1e-6 else v for v in pose.translation]
    return Pose.from_ldraw(values, pose.rotation)


def contact_points(engine, model, piece, other_id):
    """(position, axis, is ball) of every verified contact between two placed parts."""
    index = SpatialHash()
    index.put(model.index.get(other_id))
    matched = set()
    part_id = engine._inventory_rules.piece_geometry(model, piece)
    engine.mechanics.check(part_id, piece.pose, index, matched_pairs=matched)
    info = engine.mechanics.info(part_id)
    return [(piece.pose.point(info.connectors[held].position),
             piece.pose.direction(info.connectors[held].axis),
             info.connectors[held].kind in {'ball', 'ball_socket'})
            for _, _, held in sorted(matched)]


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
