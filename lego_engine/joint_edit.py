"""Plan a joint angle change as ordinary piece edits.

The engine's edit validator then replays the whole model at the new poses,
so this module only decides which pieces move and where.
"""
from dataclasses import replace
from math import dist

from . import joints

SIDES = ('auto', 'first', 'second')
TOUCH = .002  # rounded connector positions at odd angles


def plan(engine, model, instance_id, angle_deg, fixed_side):
    """Return {edits, angle, fixed_side, carried} or {reason}."""
    if fixed_side not in SIDES:
        raise ValueError(f'fixed_side must be one of {SIDES}')
    piece = next((p for p in model.pieces if p.id == instance_id), None)
    if piece is None:
        raise ValueError('Unknown instance')
    base_id = engine._inventory_rules.geometry_id(model, piece.part_id)
    found, reason = joints.joint(engine.mechanics, base_id)
    if found is None:
        return {'reason': reason}
    if piece.submodel_id:
        return {'reason': 'detach_from_submodel_first'}
    old = piece.joint_angle or 0.0
    angle = joints.normalise(angle_deg)
    sides, reason = attached_sides(engine, model, piece, joints.info(engine.mechanics, base_id, old))
    if reason:
        return {'reason': reason}
    if fixed_side == 'auto':
        # Keep the half that carries the earliest built neighbour in place.
        order = {p.id: i for i, p in enumerate(model.pieces)}
        first = [min((order[i] for i in side), default=len(order)) for side in sides]
        fixed_side = 'second' if first[1] < first[0] else 'first'
    if angle and self_collision(engine, joints.info(engine.mechanics, base_id, angle)):
        return {'reason': 'joint_angle_blocked'}
    before = joints.turn(found.pivot, old)
    after = joints.turn(found.pivot, angle or 0.0)
    pose = piece.pose
    if fixed_side == 'first':
        moved_pose = pose
        # World motion of the second half.
        delta = pose.compose(after).compose(before.inverse()).compose(pose.inverse())
        carried = sides[1]
    else:
        # The second half stays put, so the piece origin (first half) moves.
        moved_pose = pose.compose(before).compose(after.inverse())
        delta = moved_pose.compose(pose.inverse())
        carried = sides[0]
    edits = {}
    if (angle, moved_pose) != (piece.joint_angle, pose):
        edits[piece.id] = replace(piece, pose=clean(moved_pose), joint_angle=angle)
        for other in model.pieces:
            if other.id in carried:
                edits[other.id] = replace(other, pose=clean(delta.compose(other.pose)))
    return {'edits': edits, 'angle': angle or 0.0, 'fixed_side': fixed_side,
            'carried': [p.id for p in model.pieces if p.id in carried]}


def self_collision(engine, info):
    (first, a), (second, b) = info.bodies
    return engine.mechanics.bodies_overlap(first, a, second, b)


def clean(pose):
    """Remove float noise, so returning to an angle restores exact poses."""
    values = [round(v, 9) + 0.0 for v in pose.as_list()]
    return type(pose).from_ldraw(values[:3], values[3:])


def attached_sides(engine, model, piece, info):
    """Split everything mounted on a jointed piece into its two halves' groups."""
    registry = engine.mechanics.service.registry
    links = {p.id: set() for p in model.pieces}
    for p in model.pieces:
        for other in p.contacts:
            if other in links:
                links[p.id].add(other)
                links[other].add(p.id)
    own = [(info.body_of[i], c.placed(piece.pose)) for i, c in enumerate(info.connectors)]
    seeds = [set(), set()]
    for neighbour in links[piece.id]:
        connectors = model.index.get(neighbour).model_connectors
        touching = {body for body, mine in own for theirs in connectors
                    if dist(mine.position, theirs.position) <= TOUCH
                    and registry.mate(mine, theirs) is not None}
        if len(touching) != 1:
            # Both halves (bridged), or a sliding contact with no fixed point.
            return None, 'joint_bridged' if touching else 'unsupported_joint_attachment'
        seeds[touching.pop()].add(neighbour)
    groups = []
    for seed in seeds:
        group, queue = set(), list(seed)
        while queue:
            current = queue.pop()
            if current in group or current == piece.id:
                continue
            group.add(current)
            queue.extend(links[current])
        groups.append(group)
    if groups[0] & groups[1]:
        return None, 'joint_bridged'
    return groups, None
