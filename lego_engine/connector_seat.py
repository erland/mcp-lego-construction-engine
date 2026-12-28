"""Poses that put a named connector of a new part on a named connector of another.

Nothing here decides what is allowed: every pose goes through the ordinary
mechanical check, which also has to report the requested pair as mated.
"""
from math import cos, radians, sin, sqrt

from app.connect import Pose
from app.connect.vec import apply, dot, sub

from .connector_inspection import profile_identity

PART_UP = (0, -1, 0)
PART_FRONT = (0, 0, -1)
QUARTERS = (0, 90, 180, 270)
SEARCH_STEP = 15  # Degrees between the angles tried to suggest a free one.
MAX_OWN_CONNECTORS = 16
MAX_SHOWN = 24


def _unit(v):
    length = sqrt(dot(v, v))
    return tuple(x / length for x in v)


def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


def _turn(axis, cosine, sine):
    """Right-handed rotation about a unit axis, as a row-major matrix."""
    x, y, z = axis
    c, s, t = cosine, sine, 1 - cosine
    return (t*x*x + c, t*x*y - s*z, t*x*z + s*y,
            t*x*y + s*z, t*y*y + c, t*y*z - s*x,
            t*x*z - s*y, t*y*z + s*x, t*z*z + c)


def _align(source, target):
    """The smallest rotation that turns one unit vector onto another."""
    normal = _cross(source, target)
    sine, cosine = sqrt(dot(normal, normal)), dot(source, target)
    if sine > 1e-9:
        return _turn(tuple(v / sine for v in normal), cosine, sine)
    if cosine > 0:
        return (1, 0, 0, 0, 1, 0, 0, 0, 1)
    other = (1, 0, 0) if abs(source[0]) < .9 else (0, 0, 1)
    return _turn(_unit(_cross(source, other)), -1, 0)


def _compose(outer, inner):
    return Pose(outer).compose(Pose(inner)).rotation


def orientation(frame, target_axis, own_axis, sign, angle_deg):
    """Own connector along the target's axis, rolled angle_deg from upright.

    At zero the part's top is turned towards the model's up; its front when the
    connector runs along the part's vertical, and towards the model's front when
    the target connector itself is vertical.
    """
    axis = _unit(target_axis)
    own = _unit(own_axis)
    aligned = _align(own, tuple(sign * v for v in axis))
    mark = PART_FRONT if abs(dot(own, PART_UP)) > .9 else PART_UP
    wanted = frame.vectors[1] if abs(dot(axis, frame.vectors[1])) < .9 else frame.vectors[2]
    flat = lambda v: _unit(sub(v, tuple(dot(v, axis) * a for a in axis)))
    have, want = apply(aligned, mark), wanted
    have, want = flat(have), flat(want)
    upright = _turn(axis, dot(have, want), dot(_cross(have, want), axis))
    angle = radians(angle_deg)
    return _compose(_turn(axis, cos(angle), sin(angle)), _compose(upright, aligned))


def _identified(mechanics, info, label):
    valid, _, status = profile_identity(mechanics, info)
    if status != 'identified':
        raise ValueError(f'Connector profile unavailable or partial: {label}')
    return dict(valid)


def _address(value, connectors, label):
    index = int(value[1:]) - 1
    if index not in connectors:
        shown = ', '.join(f'c{i+1} {c.kind}' for i, c in list(connectors.items())[:MAX_SHOWN])
        raise ValueError(f'The {label} has no connector {value}; it has {shown}')
    return index


def pairs_to_try(mechanics, anchor_info, own_info, connector, own_connector=None):
    """The target connector and the connectors of the new part that could mate it."""
    targets = _identified(mechanics, anchor_info, 'part to build on')
    sources = _identified(mechanics, own_info, 'new part')
    target = _address(connector, targets, 'part to build on')
    registry = mechanics.service.registry
    if own_connector is not None:
        own = [_address(own_connector, sources, 'new part')]
        if not registry.pair(sources[own[0]].kind, targets[target].kind):
            raise ValueError(f'A {sources[own[0]].kind} does not mate a {targets[target].kind}')
    else:
        own = [i for i, c in sources.items() if registry.pair(c.kind, targets[target].kind)]
        if not own:
            raise ValueError(f'The new part has nothing that mates a {targets[target].kind}')
    return target, targets[target], {i: sources[i] for i in own[:MAX_OWN_CONNECTORS]}


def _offsets(target, own, sign):
    """How far along the target's axis to try, the natural seat first.

    A bar's position is one end of it; other connectors are given by their
    middle, or by the mouth of a socket. A bar in a socket stands on its
    bottom; otherwise the two are centred on each other.
    """
    if target.kind == 'bar_socket' and own.kind == 'bar':
        natural = -target.length if sign > 0 else 0.0
    else:
        natural = ((target.length / 2 if target.kind == 'bar' else 0)
                   - (sign * own.length / 2 if own.kind == 'bar' else 0))
    half = (target.length / 2, own.length / 2, abs(target.length - own.length) / 2)
    return tuple(dict.fromkeys([float(natural), 0.0, *(s * h for h in half if h for s in (1, -1))]))


def poses(frame, world, sources, angle, offset_ldu=None):
    """Every pose to try at one angle, as (own connector index, pose).

    world is the target connector as placed; sources are the moving connectors
    in the coordinates that the returned poses move.
    """
    for i, own in sources.items():
        # Out of a socket first, otherwise facing the other connector.
        for sign in ((1, -1) if world.kind == 'bar_socket' else (-1, 1)):
            offsets = _offsets(world, own, sign)
            if offset_ldu is not None:
                offsets = (offsets[0] + offset_ldu,)
            for offset in offsets:
                rotation = orientation(frame, world.axis, own.axis, sign, angle)
                shift = apply(rotation, own.position)
                length = sqrt(dot(world.axis, world.axis))
                position = [p + offset * a / length - s
                            for p, a, s in zip(world.position, world.axis, shift)]
                yield i, Pose.from_ldraw([round(v, 6) + 0.0 for v in position],
                                         [round(v, 9) + 0.0 for v in rotation])


def first_accepted(frame, world, sources, refusal, *, angle_deg=None, offset_ldu=None):
    """The first pose refusal(own index, pose) accepts, or why none of those tried does.

    Returns (pose, details). details names the connector and angle used; on a
    refusal pose is the first one tried and details has 'reason'.
    """
    def first(angle):
        refused = None
        for i, pose in poses(frame, world, sources, angle, offset_ldu):
            found = {'own_connector': f'c{i+1}', 'angle_deg': angle,
                     **({'offset_ldu': offset_ldu} if offset_ldu is not None else {})}
            reason = refusal(i, pose)
            if reason is None:
                return pose, found
            # A collision says more than a pose that simply misses.
            if refused is None or (reason == 'collision' and refused[1]['reason'] != 'collision'):
                refused = pose, {**found, 'reason': reason}
        return refused

    angles = QUARTERS if angle_deg is None else (angle_deg,)
    refused = None
    for angle in angles:
        pose, details = first(angle)
        if 'reason' not in details:
            return pose, details
        refused = refused or (pose, details)
    # Name the free angle closest to the one asked for.
    wanted = angles[0]
    others = sorted((a for a in range(0, 360, SEARCH_STEP) if a not in angles),
                    key=lambda a: min((a - wanted) % 360, (wanted - a) % 360))
    for angle in others:
        if 'reason' not in first(angle)[1]:
            refused[1]['free_angle_deg'] = angle
            break
    return refused


def solve(mechanics, frame, anchor_id, anchor_info, anchor_pose, part_id, connector, index,
          *, own_connector=None, angle_deg=None, offset_ldu=None):
    """The pose that mates a new part's connector with a mounted one."""
    target, held, sources = pairs_to_try(mechanics, anchor_info, mechanics.info(part_id),
                                         connector, own_connector)

    def refusal(i, pose):
        matched = set()
        _, collision, _, _ = mechanics.check(part_id, pose, index, matched_pairs=matched)
        if collision == 'verified' and (anchor_id, target, i) in matched:
            return None
        return ('collision' if collision == 'rejected' else 'collision_unknown'
                if collision != 'verified' else 'connectors_do_not_mate')

    return first_accepted(frame, held.placed(anchor_pose), sources, refusal,
                          angle_deg=angle_deg, offset_ldu=offset_ldu)
