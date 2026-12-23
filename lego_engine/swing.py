"""Swing parts about the joint they share with the rest of the model.

One rule covers bars in clips, click hinges, swivel and tilt hinges,
turntables and single studs: a group of parts can turn when every contact
that holds it to the other side lies on one line.
"""
from app.connect.vec import length, sub

from .joint_graph import Graph, ON_LINE, about_line, on_line


def plan(engine, model, instance_id, on_instance_id, rotate_deg, axis_ldraw=None):
    """Return {edits, axis, pivot, carried} or {reason}."""
    graph = Graph(engine, model)
    if instance_id not in graph.pieces or on_instance_id not in graph.pieces:
        raise ValueError('Unknown instance')
    if instance_id == on_instance_id:
        raise ValueError('instance_id and on_instance_id must differ')
    if on_instance_id not in graph.links[instance_id]:
        return {'reason': 'not_connected'}

    found = graph.contacts(instance_id, on_instance_id)
    if not found:
        return {'reason': 'unsupported_joint_attachment'}
    moving_body, fixed_body, pivot, axis, ball = found[0]
    if ball:
        # A ball turns about any line through its centre; two balls fix one.
        others = [c[2] for c in found if c[4] and length(sub(c[2], pivot)) > ON_LINE]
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
    if not all(c[:2] == (moving_body, fixed_body) and on_line(pivot, axis, c[2:]) for c in found):
        return {'reason': 'joint_locked'}
    moving = graph.group((instance_id, moving_body), pivot, axis)
    if (on_instance_id, fixed_body) in moving:
        # Something else holds the two sides together off the joint line.
        return {'reason': 'joint_bridged'}
    result = graph.turned(moving, pivot, axis, rotate_deg)
    if 'reason' in result:
        return result
    return {'edits': result['edits'], 'axis': axis, 'pivot': pivot,
            'carried': [key for key in result['carried'] if key != instance_id]}
