"""Plan a joint angle change as ordinary piece edits.

The engine's edit validator then replays the whole model at the new poses,
so this module only decides which pieces move and where.
"""
from . import joints
from .joint_graph import Graph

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
