"""Plan a joint angle change as ordinary piece edits.

The engine's edit validator then replays the whole model at the new poses,
so this module only decides which pieces move and where.
"""
from dataclasses import replace
from math import acos, degrees

from app.connect import Pose, SpatialHash
from app.connect.vec import cross, dot, length, sub

from . import joints, universal_joint
from .joint_graph import Graph, snapped

SIDES = ('auto', 'first', 'second')


def plan(engine, model, instance_id, angle_deg, fixed_side):
    """Return {edits, angle, fixed_side, carried} or {reason}."""
    if fixed_side not in SIDES:
        raise ValueError(f'fixed_side must be one of {SIDES}')
    graph = Graph(engine, model)
    piece = graph.pieces.get(instance_id)
    if piece is None:
        raise ValueError('Unknown instance')
    found, reason = joints.joint(
        engine.mechanics, engine._inventory_rules.geometry_id(model, piece.part_id))
    if found is None:
        return {'reason': reason}
    if piece.submodel_id:
        return {'reason': 'detach_from_submodel_first'}
    angle = joints.normalise(angle_deg)
    pivot, axis = graph.line(instance_id)
    groups = [graph.group((instance_id, body), pivot, axis, selected=instance_id)
              for body in (0, 1)]
    if groups[0] & groups[1]:
        return {'reason': 'joint_bridged'}
    if fixed_side == 'auto' and (held := [any(key in model.fixed and key != instance_id for key, _ in group)
                                         for group in groups]).count(True) == 1:
        fixed_side = 'first' if held[0] else 'second'
    elif fixed_side == 'auto' and instance_id in model.fixed:
        fixed_side = 'first'  # turning the second half leaves the part's own pose
    elif fixed_side == 'auto':
        # Keep the half that carries the earliest built neighbour in place.
        order = {p.id: i for i, p in enumerate(model.pieces)}
        first = [min((order[key] for key, _ in group if key != instance_id),
                     default=len(order)) for group in groups]
        fixed_side = 'second' if first[1] < first[0] else 'first'
    change = (angle or 0) - (piece.joint_angle or 0)
    moving, degrees = (groups[1], change) if fixed_side == 'first' else (groups[0], -change)
    result = graph.turned(moving, pivot, axis, degrees)
    if 'reason' in result:
        return result
    return {'edits': result['edits'], 'angle': angle or 0.0, 'fixed_side': fixed_side,
            'carried': [key for key in result['carried'] if key != instance_id]}


def _ends(engine, model, graph, instance_id):
    """(parts on the near end, parts on the far end) of a universal joint, or None."""
    mechanics, piece = engine.mechanics, graph.pieces[instance_id]
    part_id = engine._inventory_rules.piece_geometry(model, piece)
    info = mechanics.info(part_id)
    near_far = []
    for other in graph.links[instance_id]:
        index = SpatialHash()
        neighbour = graph.pieces[other]
        index.put(mechanics.placed(other, 0, engine._inventory_rules.piece_geometry(model, neighbour),
                                   neighbour.pose))
        matched = set()
        mechanics.check(part_id, piece.pose, index, matched_pairs=matched)
        if body_of := getattr(info, 'body_of', None):
            sides = {body_of[held] for _, _, held in matched}
        else:  # straight: the far end lies beyond the pivot along the shaft
            far = _far_centre(mechanics, part_id)
            sides = {int(dot(info.connectors[held].position, far) > 0) for _, _, held in matched}
        if len(sides) != 1:
            return None
        near_far.append((other, sides.pop()))
    groups = []
    for side in (0, 1):
        moving = {other for other, held in near_far if held == side}
        queue = list(moving)
        while queue:
            for other in graph.links[queue.pop()] - {instance_id}:
                if other not in moving:
                    moving.add(other)
                    queue.append(other)
        groups.append(moving)
    return groups


def _far_centre(mechanics, part_id):
    """The middle of a straight universal joint's far end, from its pivot."""
    _, (far, pose), _ = mechanics.universal_joint(part_id)
    low, high = mechanics.info(far).shape.bounds
    return pose.point(tuple((a + b) / 2 for a, b in zip(low, high)))


def _held(model, instance_id, groups):
    """Which side stays: the one that holds a fixed part, else the one built first."""
    order = {p.id: number for number, p in enumerate(model.pieces)}
    rank = [(not group & set(model.fixed), min((order[key] for key in group), default=len(order)))
            for group in groups]
    return 'second' if rank[1] < rank[0] and instance_id not in model.fixed else 'first'


def plan_bend(engine, model, instance_id, bend, fixed_side):
    """Bend a mounted universal joint; return {edits, bend, fixed_side, carried} or {reason}."""
    if fixed_side not in SIDES:
        raise ValueError(f'fixed_side must be one of {SIDES}')
    graph = Graph(engine, model)
    piece = graph.pieces.get(instance_id)
    if piece is None:
        raise ValueError('Unknown instance')
    part_id = engine._inventory_rules.geometry_id(model, piece.part_id)
    if engine.mechanics.universal_joint(part_id) is None:
        return {'reason': 'not_a_universal_joint'}
    if piece.submodel_id:
        return {'reason': 'detach_from_submodel_first'}
    bend = tuple(float(v) + 0.0 for v in bend)
    if universal_joint.angle_between(bend) > universal_joint.LIMIT + 1e-6:
        return {'reason': 'joint_bend_too_large', 'max_between_shafts_deg': universal_joint.LIMIT}
    groups = _ends(engine, model, graph, instance_id)
    if groups is None:
        return {'reason': 'unsupported_joint_attachment'}
    if groups[0] & groups[1]:
        return {'reason': 'joint_bridged'}
    if fixed_side == 'auto':
        fixed_side = _held(model, instance_id, groups)
    # The far end's turn within the joint, carried into the model.
    old = universal_joint.turn(piece.bend or (0.0, 0.0))
    change = universal_joint.turn(bend).compose(old.inverse())
    delta = piece.pose.compose(change).compose(piece.pose.inverse())
    moving = groups[1] if fixed_side == 'first' else groups[0]
    if fixed_side == 'second':
        delta = delta.inverse()
    edits = {key: replace(graph.pieces[key], pose=snapped(delta.compose(graph.pieces[key].pose)))
             for key in moving}
    edits[instance_id] = replace(
        piece, bend=bend if any(bend) else None,
        pose=piece.pose if fixed_side == 'first' else snapped(delta.compose(piece.pose)))
    held = [key for key, edit in edits.items()
            if key in model.fixed and edit.pose != graph.pieces[key].pose]
    if held:
        return {'reason': 'fixed_part_would_move', 'fixed_instance_ids': held}
    if any(edit.submodel_id for edit in edits.values()):
        return {'reason': 'detach_from_submodel_first'}
    return {'edits': edits, 'bend': list(bend), 'fixed_side': fixed_side,
            'carried': [p.id for p in model.pieces if p.id in moving]}


# How far a hole's line may pass the pivot and still count as pointing at it.
AIMED = 1.0


def _is_joint(engine, model, piece):
    return engine.mechanics.universal_joint(
        engine._inventory_rules.geometry_id(model, piece.part_id)) is not None


def _pointing(engine, model, graph, instance_id, direction):
    """The bend and held side that turn a joint's free end towards a model direction."""
    piece = graph.pieces[instance_id]
    part_id = engine._inventory_rules.geometry_id(model, piece.part_id)
    groups = _ends(engine, model, graph, instance_id)
    if groups is None:
        return {'reason': 'unsupported_joint_attachment'}
    if groups[0] & groups[1]:
        return {'reason': 'joint_bridged'}
    side = _held(model, instance_id, groups)
    end = 1 if piece.pose.inverse().point(
        piece.pose.point(_far_centre(engine.mechanics, part_id)))[2] > 0 else -1
    frame = piece.pose
    if side == 'second':  # the far end keeps its place; the joint turns round it
        frame = frame.compose(universal_joint.turn(piece.bend or (0.0, 0.0)))
    local = Pose(frame.rotation).inverse().direction(direction)
    bend = universal_joint.aim(end, local, side == 'first')
    if bend is None:
        straight = end * local[2] if side == 'first' else -end * local[2]
        return {'reason': 'joint_bend_too_large', 'max_between_shafts_deg': universal_joint.LIMIT,
                'needed_deg': round(degrees(acos(max(-1.0, min(1.0, straight)))), 1)}
    return {'bend': bend, 'side': side, 'moving': groups[1 if side == 'first' else 0]}


def plan_aim(engine, model, instance_id, target_id):
    """Bend a universal joint towards another one, or towards a hole that points at it.

    Aimed at another universal joint both are bent, along the line between them.
    Returns {edits, bends, distance_ldu, carried} or {reason}.
    """
    graph = Graph(engine, model)
    if instance_id not in graph.pieces or target_id not in graph.pieces:
        raise ValueError('Unknown instance')
    if instance_id == target_id:
        raise ValueError('A joint cannot be aimed at itself')
    piece, target = graph.pieces[instance_id], graph.pieces[target_id]
    if not _is_joint(engine, model, piece):
        return {'reason': 'not_a_universal_joint'}
    pivot = piece.pose.translation
    both = _is_joint(engine, model, target)
    if both:
        towards = sub(target.pose.translation, pivot)
    else:
        holes = []
        for connector in engine.mechanics.info(
                engine._inventory_rules.piece_geometry(model, target)).connectors:
            if connector.kind not in ('pin_hole', 'axle_hole'):
                continue
            away = sub(target.pose.point(connector.position), pivot)
            miss = length(cross(away, target.pose.direction(connector.axis)))
            holes.append((miss, length(away), away))
        aimed = [hole for hole in holes if hole[0] <= AIMED]
        if not aimed:
            return {'reason': 'no_hole_points_at_joint',
                    **({'closest_miss_ldu': round(min(hole[0] for hole in holes), 1)} if holes else {})}
        towards = min(aimed, key=lambda hole: hole[1])[2]
    distance = length(towards)
    if distance < 1:
        return {'reason': 'no_hole_points_at_joint'}
    direction = tuple(v / distance for v in towards)
    wanted = [(instance_id, direction)]
    if both:
        wanted.append((target_id, tuple(-v for v in direction)))
    edits, bends, moved = {}, {}, set()
    for key, way in wanted:
        found = _pointing(engine, model, graph, key, way)
        if 'reason' in found:
            return {**found, 'joint_instance_id': key}
        if (found['moving'] | {key}) & moved or both and {instance_id, target_id} - {key} & found['moving']:
            return {'reason': 'already_connected'}
        plan = plan_bend(engine, model, key, found['bend'], found['side'])
        if 'reason' in plan:
            return {**plan, 'joint_instance_id': key}
        edits.update(plan['edits'])
        moved |= set(plan['edits'])
        bends[key] = plan['bend']
    return {'edits': edits, 'bends': bends, 'distance_ldu': round(distance, 3),
            'carried': [p.id for p in model.pieces if p.id in edits and p.id != instance_id]}
