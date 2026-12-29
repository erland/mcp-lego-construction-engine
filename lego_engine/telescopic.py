"""Shock absorbers that can be pushed together.

LDraw draws most long shocks twice, extended (``-f1``) and compressed. What
keeps its place between the two stands still, what has moved along -Y slides,
and how far it moved is the travel. The rest are coil springs: drawn shortened
but left out of the collision solids, inside the space the two ends already
claim. The 6.5L shock is drawn extended only; its rod can go 20 LDU into the
cylinder before it meets the far eye.

A pushed together shock is named ``<part>~<compression>``; uncompressed it is
the part itself.
"""
from dataclasses import dataclass, replace

from app.connect import Pose
from app.connect.connector import make
from app.connect.shape import PartShape
from app.connect.spatial import placed_box
from app.connect.vec import length, sub
from app.library.headers import read_header

from .joints import JointedInfo

SEPARATOR = '~'
CYLINDER, PISTON = '4255', '4254'
TRAVEL_6L = 20.0
# The 9L piston rod, whose eye its drawing builds without a hole primitive.
BARE_EYE = '2910.dat'
EYES = frozenset({'pin_hole', 'axle_hole'})  # what a shock is mounted by
SAME = 0.01


@dataclass(frozen=True)
class Telescope:
    static: tuple    # ((child name, local Pose), ...)
    moving: tuple    # slides towards -Y as the shock is pushed together
    soft: tuple      # coil springs, scaled
    travel: float


def geometry_id(part_id, compression):
    return part_id if not compression else f'{part_id}{SEPARATOR}{compression:g}'


def _assembly(mechanics, name):
    """[(child name, pose)] of a shock absorber made only of other parts, or None."""
    path = mechanics.root / 'parts' / f'{name}.dat'
    if not path.is_file() or 'shock absorber' not in read_header(path).description.casefold():
        return None
    walker, _ = mechanics.service.walker()
    walker.walk(path.name, with_mesh=False)
    data = walker.source.get(path.name)
    if data is None or data.triangles:
        return None
    return [(child.casefold().removesuffix('.dat'), pose) for child, pose in data.refs]


def _drop(before, after):
    """How far a child moved towards -Y, or None when it did something else."""
    if any(abs(a - b) > SAME for a, b in zip(before.rotation, after.rotation)):
        return None
    dx, dy, dz = sub(before.translation, after.translation)
    return dy if abs(dx) <= SAME and abs(dz) <= SAME and dy >= -SAME else None


def _is_spring(mechanics, name):
    path = mechanics.root / 'parts' / f'{name}.dat'
    return path.is_file() and 'spring' in read_header(path).description.casefold()


def _compare(mechanics, extended, pushed):
    """A Telescope from the two drawings, or None when nothing simply slides."""
    static, moving, soft, drops = [], [], [], []
    left = list(pushed)
    for name, pose in extended:
        match = next(((other, _drop(pose, other[1])) for other in left
                      if other[0] == name and _drop(pose, other[1]) is not None), None)
        if match is None or _is_spring(mechanics, name):
            soft.append((name, pose))
            continue
        left.remove(match[0])
        if match[1] <= SAME:
            static.append((name, pose))
        else:
            moving.append((name, pose))
            drops.append(match[1])
    if not static or not moving:
        return None
    # A collar inside the spring moves less or as far; the rod sets the travel.
    return Telescope(tuple(static), tuple(moving), tuple(soft), round(max(drops), 3))


def describe(mechanics, part_id):
    """The part's Telescope, or None when it cannot be pushed together."""
    part = mechanics.catalog_part(part_id)
    name = (part.ldraw_id if part else part_id).casefold()
    children = _assembly(mechanics, name)
    if children is None:
        return None
    if name.endswith('-f1'):
        for suffix in ('-f2', '-f3'):  # f2 of the 11L is pre-tensioned, not shorter
            pushed = _assembly(mechanics, name.removesuffix('-f1') + suffix)
            found = pushed and _compare(mechanics, children, pushed)
            if found:
                return found
        return None
    names = [child for child, _ in children]
    if len(names) != 3 or not {CYLINDER, PISTON} <= set(names):
        return None
    return Telescope(tuple(c for c in children if c[0] == CYLINDER),
                     tuple(c for c in children if c[0] == PISTON),
                     tuple(c for c in children if c[0] not in (CYLINDER, PISTON)), TRAVEL_6L)


def eyes(mechanics, part_id):
    """(connectors of the standing side, connectors of the sliding side), uncompressed."""
    found = mechanics.telescope(part_id)
    return tuple(tuple(replace(
        connector, position=pose.point(connector.position), axis=pose.direction(connector.axis),
        ref=None if connector.ref is None else pose.direction(connector.ref))
        for name, pose in side for connector in mechanics.info(name).connectors
        if connector.kind in EYES) for side in (found.static, found.moving))


def augment(mechanics, part_id, info):
    """Give the bare 9L eye its hole, and a drawn-twice shock the eyes it lacks."""
    if info.name == BARE_EYE:
        hole = make('pin_hole', (0, 0, 0), (0, 0, 1), length=20, source='shock_eye')
        return replace(info, connectors=(*info.connectors, hole))
    if not part_id.casefold().endswith('-f1') or mechanics.telescope(part_id) is None:
        return info
    missing = [eye for side in eyes(mechanics, part_id) for eye in side
               if all(length(sub(eye.position, c.position)) > SAME for c in info.connectors)]
    return replace(info, connectors=(*info.connectors, *missing)) if missing else info


def _squeezed(mechanics, name, pose, compression):
    """A spring shortened from its standing end."""
    low, high = placed_box(pose, mechanics.info(name).shape.bounds)
    start, size = low[1], high[1] - low[1]
    scale = max(0.1, (size - compression) / size) if size > SAME else 1.0
    r, (x, y, z) = pose.rotation, pose.translation
    return Pose((r[0], r[1], r[2], scale * r[3], scale * r[4], scale * r[5], r[6], r[7], r[8]),
                (x, start + scale * (y - start), z))


def info(mechanics, part_id, compression):
    found = mechanics.telescope(part_id)
    if found is None or not 0 <= compression <= found.travel:
        raise ValueError(f'{part_id} cannot be {compression:g} LDU shorter')
    moved = [(name, Pose(pose.rotation, (pose.translation[0], pose.translation[1] - compression,
                                          pose.translation[2]))) for name, pose in found.moving]
    halves = tuple((mechanics.info(name), pose) for name, pose in (*found.static, *moved))
    connectors, owner, boxes = [], [], []
    for index, (child, pose) in enumerate(halves):
        for connector in child.connectors:
            if connector.kind not in EYES:
                continue  # the rod and the bore are inside the part
            connectors.append(replace(
                connector, position=pose.point(connector.position), axis=pose.direction(connector.axis),
                ref=None if connector.ref is None else pose.direction(connector.ref)))
            owner.append(index)
        boxes.append(placed_box(pose, child.shape.bounds))
    bounds = tuple(tuple(pick(b[side][axis] for b in boxes) for axis in range(3))
                   for side, pick in ((0, min), (1, max)))
    base = mechanics.info(part_id)
    soft = tuple((mechanics.info(name), _squeezed(mechanics, name, pose, compression))
                 for name, pose in found.soft)
    return JointedInfo(f'{geometry_id(part_id, compression)}.dat', tuple(connectors),
                       PartShape(bounds, None, None, None), base.description, base.release,
                       bodies=halves, body_of=tuple(owner), soft=soft)
