"""Gears, worms and racks in mesh: their teeth share space a solid model cannot interleave.

What a part is comes from its catalog description. A gear's pitch radius is
1.25 LDU per tooth (8 teeth make 10 LDU, 24 teeth 30 LDU), a worm's is 10 LDU
a rack's pitch line lies 2.5 LDU below its tooth tips and a knob wheel's
pitch radius is 20 LDU: two of them turn each other 2 studs apart, and no
other gear runs well against their knobs. Two parts that sit
where their pitches touch may overlap in the teeth and nowhere else.
"""
from dataclasses import dataclass, replace
import re

import numpy as np

from app.connect import solid
from app.connect.vec import dot, sub

TOOTHED = re.compile(r'^Technic Gear\s+(\d+) Tooth')
WORM = re.compile(r'^Technic Worm Gear\b')
KNOB = re.compile(r'^Technic Gear\s+4 Knob\b')
KNOB_PITCH = 20.0
# Racks whose highest point is not their teeth are left alone.
RACK = re.compile(r'^Technic Gear Rack\b(?!.*(?:Towball|Ball Joint|Housing))')
PITCH_PER_TOOTH = 1.25
WORM_PITCH = 10.0
# How far inside the pitch circle a tooth reaches.
TOOTH_DEPTH = 4.0
# A rack's pitch line below its tips, and how far down its teeth reach.
RACK_ADDENDUM, RACK_TEETH = 2.5, 6.0
# Side by side the distance is fixed; a bevel or crown gear may sit a little
# in or out along its axle and still engage, and a worm or rack has some play.
SPUR_SLACK = 1.0
BEVEL_SLACK = 3.0
WORM_SLACK = 1.5
RACK_SLACK = 2.5
# The ring gears moulded onto differential cases, about the case's own Z:
# where each stands, its teeth and how far its teeth reach along the axis.
RINGS = {'62821.dat': ((26, 28, (-4, 4)),),
         '6573.dat': ((-30, 16, (-10, 10)), (30, 24, (-10, 10)))}


@dataclass(frozen=True)
class Wheel:
    """A gear or worm turning about its axis."""

    centre: tuple
    axis: tuple
    radius: float
    ends: tuple  # Along the axis, from the centre.
    worm: bool = False
    knob: bool = False


@dataclass(frozen=True)
class Rack:
    origin: tuple
    along: tuple
    up: tuple
    width: tuple
    length: tuple  # Extent along `along`, from the origin.
    depth: tuple  # Extent along `width`, from the origin.
    pitch: float  # Height of the pitch line along `up`.


def _wheels(mechanics, info, pose):
    """The wheels and racks this part has."""
    if rings := RINGS.get(info.name):
        if info.shape.bounds is None:
            return []
        wheels = []
        for height, teeth, ends in rings:
            centre = pose.point((0, 0, height))
            wheels.append(Wheel(centre, sub(pose.point((0, 0, height + 1)), centre),
                                teeth * PITCH_PER_TOOTH, ends))
        return wheels
    found = _toothed(mechanics, info, pose)
    return [] if found is None else [found]


def _toothed(mechanics, info, pose):
    """The wheel or rack this part is, or None."""
    part = mechanics.catalog_part(info.name.removesuffix('.dat'))
    if part is None or info.shape.bounds is None:
        return None
    low, high = info.shape.bounds
    if RACK.match(part.description):
        origin = pose.point((0, 0, 0))
        return Rack(origin, *(sub(pose.point(v), origin) for v in ((1, 0, 0), (0, -1, 0), (0, 0, 1))),
                    (low[0], high[0]), (low[2], high[2]), -low[1] - RACK_ADDENDUM)
    gear, worm = TOOTHED.match(part.description), WORM.match(part.description)
    knob = KNOB.match(part.description)
    holes = [c for c in info.connectors if c.kind in ('axle_hole', 'pin_hole')]
    if not (gear or worm or knob) or not holes:
        return None
    hole = min(holes, key=lambda c: dot(c.position, c.position)).placed(pose)
    ends = [dot(sub(pose.point((x, y, z)), hole.position), hole.axis)
            for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    radius = WORM_PITCH if worm else KNOB_PITCH if knob else int(gear.group(1)) * PITCH_PER_TOOTH
    return Wheel(hole.position, hole.axis, radius, (min(ends), max(ends)), bool(worm), bool(knob))


def _gears_mesh(first, second):
    offset = sub(second.centre, first.centre)
    cosine = dot(first.axis, second.axis)
    if abs(cosine) > .999:
        along = dot(offset, first.axis)
        apart = max(dot(offset, offset) - along * along, 0) ** .5
        turned = sorted(along + end * (1 if cosine > 0 else -1) for end in second.ends)
        return (abs(apart - first.radius - second.radius) <= SPUR_SLACK
                and min(first.ends[1], turned[1]) - max(first.ends[0], turned[0]) > 0)
    if abs(cosine) > .001:
        return False
    # Square axles must cross; each gear then stands off the crossing by the
    # other's pitch radius.
    t, u = dot(offset, first.axis), -dot(offset, second.axis)
    gap = sub(tuple(a + t * b for a, b in zip(first.centre, first.axis)),
              tuple(a + u * b for a, b in zip(second.centre, second.axis)))
    if dot(gap, gap) > 1:
        return False
    for gear, crossing, partner in ((first, t, second.radius), (second, u, first.radius)):
        low, high = gear.ends[0] - crossing, gear.ends[1] - crossing
        near, far = sorted((abs(low), abs(high)))
        if low * high <= 0 or not near - BEVEL_SLACK <= partner <= far + BEVEL_SLACK:
            return False
    return True


def _worm_mesh(worm, gear):
    """The gear's axle passes the worm's at right angles without crossing it."""
    if abs(dot(worm.axis, gear.axis)) > .001:
        return False
    offset = sub(gear.centre, worm.centre)
    t, u = dot(offset, worm.axis), -dot(offset, gear.axis)
    gap = sub(tuple(a + u * b for a, b in zip(gear.centre, gear.axis)),
              tuple(a + t * b for a, b in zip(worm.centre, worm.axis)))
    return (abs(dot(gap, gap) ** .5 - worm.radius - gear.radius) <= WORM_SLACK
            and worm.ends[0] <= t <= worm.ends[1]
            and gear.ends[0] - BEVEL_SLACK <= u <= gear.ends[1] + BEVEL_SLACK)


def _rack_mesh(rack, gear):
    if abs(dot(rack.width, gear.axis)) < .999:
        return False
    offset = sub(gear.centre, rack.origin)
    turn = 1 if dot(rack.width, gear.axis) > 0 else -1
    side = sorted(dot(offset, rack.width) + end * turn for end in gear.ends)
    return (abs(dot(offset, rack.up) - rack.pitch - gear.radius) <= RACK_SLACK
            and rack.length[0] <= dot(offset, rack.along) <= rack.length[1]
            and min(rack.depth[1], side[1]) - max(rack.depth[0], side[0]) > 0)


def in_mesh(first, second):
    if isinstance(first, Rack) or isinstance(second, Rack):
        rack, gear = (first, second) if isinstance(first, Rack) else (second, first)
        return isinstance(gear, Wheel) and not gear.worm and _rack_mesh(rack, gear)
    if getattr(first, 'knob', False) != getattr(second, 'knob', False):
        return False
    if first.worm or second.worm:
        worm, gear = (first, second) if first.worm else (second, first)
        return not gear.worm and _worm_mesh(worm, gear)
    return _gears_mesh(first, second)


def _unit(vector):
    length = dot(vector, vector) ** .5
    return tuple(v / length for v in vector)


def _along(point, axis, distance):
    return tuple(p + distance * a for p, a in zip(point, axis))


def _foot(wheel, point):
    """The point on a wheel's axis nearest to another."""
    return _along(wheel.centre, wheel.axis, dot(sub(point, wheel.centre), wheel.axis))


def touching(first, second):
    """Where two bodies in mesh touch, and the direction their teeth push.

    first is a wheel; second a wheel or a rack. A worm comes second, and the
    direction is then its axis.
    """
    if isinstance(second, Rack):
        return _along(first.centre, second.up, -first.radius), second.along
    if second.worm:
        on_worm = _foot(second, first.centre)
        toward = _unit(sub(on_worm, _foot(first, on_worm)))
        return _along(_foot(first, on_worm), toward, first.radius), second.axis
    cosine = dot(first.axis, second.axis)
    if abs(cosine) > .999:
        turned = sorted(dot(sub(second.centre, first.centre), first.axis) + end * (1 if cosine > 0 else -1)
                        for end in second.ends)
        middle = (max(first.ends[0], turned[0]) + min(first.ends[1], turned[1])) / 2
        on_first = _along(first.centre, first.axis, middle)
        point = _along(on_first, _unit(sub(_foot(second, on_first), on_first)), first.radius)
    else:
        t = dot(sub(second.centre, first.centre), first.axis)
        crossing = _along(first.centre, first.axis, t)
        u = -dot(sub(second.centre, first.centre), second.axis)
        out = []  # Along each axle from the crossing to its gear.
        for gear, at in ((first, t), (second, u)):
            side = sum(gear.ends) / 2 - at
            out.append(tuple((1 if side > 0 else -1) * a for a in gear.axis))
        point = _along(_along(crossing, out[0], second.radius), out[1], first.radius)
    radial = _unit(sub(point, _foot(first, point)))
    a = first.axis
    return point, (a[1]*radial[2] - a[2]*radial[1], a[2]*radial[0] - a[0]*radial[2], a[0]*radial[1] - a[1]*radial[0])


def wheels(mechanics, info, pose):
    """The wheels and racks of a part at a pose."""
    return _wheels(mechanics, info, pose)


def partners(mechanics, info, pose, placed):
    """Keys of the placed parts this one is in mesh with, or None if it has no teeth."""
    own = _wheels(mechanics, info, pose)
    if not own:
        return None
    return [piece.key for piece in placed
            if any(in_mesh(a, b) for b in _wheels(mechanics, piece.info, piece.pose) for a in own)]


def meshing(mechanics, placed):
    """The partners of every toothed part among the placed ones, by key."""
    wheels = [(piece.key, found) for piece in placed
              if (found := _wheels(mechanics, piece.info, piece.pose))]
    result = {key: [] for key, _ in wheels}
    for number, (key, own) in enumerate(wheels):
        for other, theirs in wheels[number + 1:]:
            if any(in_mesh(a, b) for a in own for b in theirs):
                result[key].append(other)
                result[other].append(key)
    return result


def _without_teeth(shape, pose, bodies):
    filled = np.argwhere(shape.grid)
    cells = shape.origin + (filled + .5) * shape.step
    offset = cells @ np.array(pose.rotation).reshape(3, 3).T + np.array(pose.translation)
    teeth = np.zeros(len(filled), dtype=bool)
    for body in bodies:
        if isinstance(body, Rack):
            height = (offset - np.array(body.origin)) @ np.array(body.up)
            teeth |= height > body.pitch + RACK_ADDENDUM - RACK_TEETH
        else:
            apart = offset - np.array(body.centre)
            along = apart @ np.array(body.axis)
            outside = np.sum(apart**2, axis=1) - along**2 > max(body.radius - TOOTH_DEPTH, 0)**2
            if len(bodies) > 1:  # Each ring only where it stands.
                outside &= (along >= body.ends[0]) & (along <= body.ends[1])
            teeth |= outside
    grid = shape.grid.copy()
    grid[tuple(filled[teeth].T)] = False
    return replace(shape, grid=grid)


def mesh_overlap(mechanics, a, a_pose, b, b_pose, tolerance):
    """False when two parts in mesh overlap only in their teeth."""
    first, second = _wheels(mechanics, a, a_pose), _wheels(mechanics, b, b_pose)
    meshing = [(x, y) for x in first for y in second if in_mesh(x, y)]
    if not meshing:
        return True
    a_solid, b_solid = mechanics.solids.get(a.name), mechanics.solids.get(b.name)
    if a_solid is None or b_solid is None:
        return True
    return solid.meet(_without_teeth(a_solid, a_pose, [x for x, _ in meshing]), a_pose,
                      _without_teeth(b_solid, b_pose, [y for _, y in meshing]), b_pose).depth > tolerance
