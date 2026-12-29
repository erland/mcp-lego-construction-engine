"""Swing parts about the joint they share with the rest of the model.

One rule covers bars in clips, click hinges, swivel and tilt hinges,
turntables and single studs: a group of parts can turn when every contact
that holds it to the other side lies on one line.
"""
from math import acos, atan2, degrees, hypot

from app.connect.kinds.ball import BALL
from app.connect.vec import add, cross, dot, length, scale, sub

from .edit_validation import evaluate_edits
from .joint_graph import Graph, ON_LINE, about_line, on_line


# Divides both the click hinge teeth (22.5) and the usual 15 and 45 degrees.
SAMPLE_STEP = 7.5


def free_angles(engine, model, instance_id, on_instance_id, axis_ldraw=None):
    """Which relative angles would be accepted, sampled round the whole turn."""
    graph = Graph(engine, model)
    joint = plan(engine, model, instance_id, on_instance_id, 0, axis_ldraw, graph=graph)
    if 'reason' in joint:
        return joint

    probe = plan(engine, model, instance_id, on_instance_id, 90, axis_ldraw, graph=graph)
    if probe.get('reason') == 'fixed_part_would_move':
        return probe

    def accepted(degrees):
        turned = plan(engine, model, instance_id, on_instance_id, degrees, axis_ldraw, graph=graph)
        return 'reason' not in turned and evaluate_edits(engine, model, turned['edits'])[0]['valid']

    half = int(180 / SAMPLE_STEP)
    angles = [k * SAMPLE_STEP for k in range(-half + 1, half + 1)]
    free = [angle == 0 or accepted(angle) for angle in angles]
    ranges = []
    for angle, ok in zip(angles, free):
        if not ok:
            continue
        if ranges and angle - ranges[-1][1] == SAMPLE_STEP:
            ranges[-1][1] = angle
        else:
            ranges.append([angle, angle])
    # A range through 180 continues past it rather than being split in two.
    if len(ranges) > 1 and ranges[0][0] == angles[0] and ranges[-1][1] == angles[-1]:
        ranges[-1][1] = ranges.pop(0)[1] + 360
    return {'axis': joint['axis'], 'pivot': joint['pivot'], 'carried': joint['carried'],
            'free_ranges_deg': ranges, 'all_free': all(free), 'step_deg': SAMPLE_STEP}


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


def _balls(engine, model, piece):
    info = engine.mechanics.info(engine._inventory_rules.geometry_id(model, piece.part_id))
    return [piece.pose.point(c.position) for c in info.connectors if c.kind == BALL]


def reach_angles(engine, model, instance_id, on_instance_id, ball_instance_id, target_instance_id,
                 distance_ldu, axis_ldraw=None):
    """The turns that put a carried ball a given distance from another ball."""
    graph = Graph(engine, model)
    if ball_instance_id not in graph.pieces or target_instance_id not in graph.pieces:
        raise ValueError('Unknown instance')
    if not distance_ldu > 0:
        raise ValueError('distance_ldu must be positive')
    joint = plan(engine, model, instance_id, on_instance_id, 0, axis_ldraw, graph=graph)
    if 'reason' in joint:
        return joint
    moving = {instance_id, *joint['carried']}
    if ball_instance_id not in moving:
        return {'reason': 'ball_not_carried'}
    if target_instance_id in moving:
        return {'reason': 'target_moves_too'}
    balls = _balls(engine, model, graph.pieces[ball_instance_id])
    targets = _balls(engine, model, graph.pieces[target_instance_id])
    if not balls or not targets:
        return {'reason': 'no_ball', 'instance_id': ball_instance_id if not balls else target_instance_id}
    solutions, reachable = [], []
    for ball in balls:
        for target in targets:
            angles, (low, high) = solve(ball, target, joint['pivot'], joint['axis'], distance_ldu)
            reachable.append({'ball_ldu': ball, 'target_ldu': target,
                              'min_ldu': round(low, 3), 'max_ldu': round(high, 3)})
            for angle in angles:
                turned = plan(engine, model, instance_id, on_instance_id, angle, axis_ldraw, graph=graph)
                if 'reason' in turned:
                    refused = turned['reason']
                else:
                    checked = evaluate_edits(engine, model, turned['edits'])[0]
                    refused = None if checked['valid'] else checked['diagnostic']['reason']
                solutions.append({'rotate_deg': angle, 'ball_ldu': ball, 'target_ldu': target,
                                  'accepted': refused is None, **({'reason': refused} if refused else {})})
    return {'axis': joint['axis'], 'pivot': joint['pivot'], 'carried': joint['carried'],
            'distance_ldu': distance_ldu, 'solutions': solutions, 'reachable': reachable}


def plan(engine, model, instance_id, on_instance_id, rotate_deg, axis_ldraw=None, *, graph=None):
    """Return {edits, axis, pivot, carried} or {reason}."""
    graph = graph or Graph(engine, model)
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
