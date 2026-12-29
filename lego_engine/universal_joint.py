"""Universal joints, bent about both arms of their cross.

LDraw draws a universal joint as two equal forked ends, the second turned a
quarter turn about the shaft, and a centre cross at the pivot. The forks of
these ends hold the arm along their own X. So the far end tilts first with the
cross about that arm, then on the cross about the other one: ``bend`` is those
two angles. A bent joint is named ``<part>^<x>^<y>``; straight it is the part.
"""
from dataclasses import replace
from math import acos, asin, atan2, cos, degrees, radians, sin

from app.connect import Pose
from app.connect.shape import PartShape
from app.connect.spatial import placed_box
from app.library.headers import read_header

from .joints import JointedInfo

SEPARATOR = '^'
ARM = (1, 0, 0)    # the cross arm the first end's fork holds
# Between the two shafts. Assumed: LDraw records no stop for the forks.
LIMIT = 45.0
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)


def geometry_id(part_id, bend):
    return part_id if not bend else f'{part_id}{SEPARATOR}{bend[0]:g}{SEPARATOR}{bend[1]:g}'


def angle_between(bend):
    """The angle between the two shafts."""
    x, y = bend
    return degrees(acos(max(-1.0, min(1.0, cos(radians(x)) * cos(radians(y))))))


def describe(mechanics, part_id):
    """((near end, pose), (far end, pose), (centre, pose)), or None."""
    part = mechanics.catalog_part(part_id)
    path = mechanics.root / 'parts' / f'{part.ldraw_id if part else part_id}.dat'
    if not path.is_file() or 'universal joint' not in read_header(path).description.casefold():
        return None
    walker, _ = mechanics.service.walker()
    walker.walk(path.name, with_mesh=False)
    data = walker.source.get(path.name)
    if data is None or data.triangles or len(data.refs) != 3:
        return None
    refs = [(name.casefold().removesuffix('.dat'), pose) for name, pose in data.refs]
    names = [name for name, _ in refs]
    centre = [ref for ref in refs if names.count(ref[0]) == 1]
    ends = [ref for ref in refs if names.count(ref[0]) == 2]
    if len(centre) != 1 or len(ends) != 2 or any(abs(v) > .01 for v in centre[0][1].translation):
        return None
    ends.sort(key=lambda ref: any(abs(a - b) > .01 for a, b in zip(ref[1].rotation, IDENTITY)))
    return (*ends, centre[0])


def _turn(axis, amount):
    c, s = cos(radians(amount)), sin(radians(amount))
    matrix = ((1, 0, 0, 0, c, -s, 0, s, c) if axis == 'x' else (c, 0, s, 0, 1, 0, -s, 0, c))
    return Pose(tuple(round(v, 12) + 0.0 for v in matrix), (0, 0, 0))


def turn(bend):
    """How a bend turns the far end within the joint."""
    return _turn('x', bend[0]).compose(_turn('y', bend[1]))


def aim(end, direction, moving_far):
    """The bend that points one end along ``direction`` while the other stays, or None.

    ``end`` is +1 or -1, the way the far end lies along the shaft, and
    ``direction`` is a unit vector in the joint's frame. With the far end held,
    the frame is the one that end keeps: the joint turns round it.
    """
    x, y, z = (v * end for v in direction)
    if moving_far:
        second, first = asin(max(-1.0, min(1.0, x))), atan2(-y, z)
    else:  # the near end leaves along -end, seen from the held far end
        first, second = asin(max(-1.0, min(1.0, -y))), atan2(x, -z)
    bend = tuple(round(degrees(v), 4) + 0.0 for v in (first, second))
    return bend if angle_between(bend) <= LIMIT + 1e-3 else None


def info(mechanics, part_id, bend):
    found = mechanics.universal_joint(part_id)
    if found is None or angle_between(bend) > LIMIT + 1e-6:
        raise ValueError(f'{part_id} cannot be bent {bend}')
    (near, near_pose), (far, far_pose), (centre, centre_pose) = found
    first = _turn('x', bend[0])
    second = turn(bend)
    halves = ((mechanics.info(near), near_pose), (mechanics.info(far), second.compose(far_pose)))
    connectors, owner, boxes = [], [], []
    for index, (child, pose) in enumerate(halves):
        for connector in child.connectors:
            connectors.append(replace(
                connector, position=pose.point(connector.position), axis=pose.direction(connector.axis),
                ref=None if connector.ref is None else pose.direction(connector.ref)))
            owner.append(index)
        boxes.append(placed_box(pose, child.shape.bounds))
    bounds = tuple(tuple(pick(b[side][axis] for b in boxes) for axis in range(3))
                   for side, pick in ((0, min), (1, max)))
    base = mechanics.info(part_id)
    return JointedInfo(f'{geometry_id(part_id, bend)}.dat', tuple(connectors),
                       PartShape(bounds, None, None, None), base.description, base.release,
                       bodies=halves, body_of=tuple(owner),
                       soft=((mechanics.info(centre), first.compose(centre_pose)),))
