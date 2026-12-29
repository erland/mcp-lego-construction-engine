"""Plan a joint angle change as ordinary piece edits.

The engine's edit validator then replays the whole model at the new poses,
so this module only decides which pieces move and where.
"""
from dataclasses import replace

from app.connect import SpatialHash
from app.connect.vec import dot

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
        order = {p.id: number for number, p in enumerate(model.pieces)}
        rank = [(not group & set(model.fixed), min((order[key] for key in group), default=len(order)))
                for group in groups]
        fixed_side = 'second' if rank[1] < rank[0] and instance_id not in model.fixed else 'first'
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
