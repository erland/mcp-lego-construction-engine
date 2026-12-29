"""Shock absorbers that can be pushed together.

LDraw draws the 6.5L shock absorber as a cylinder, a piston rod and a spring.
The rod can go 20 LDU into the cylinder before it meets the far eye. A pushed
together shock is named ``<part>~<compression>``; uncompressed it is the part
itself. The spring is drawn shortened but left out of the collision solids: it
is a soft coil inside the space the two ends already claim.
"""
from dataclasses import replace

from app.connect import Pose
from app.connect.shape import PartShape
from app.connect.spatial import placed_box
from app.library.headers import read_header

from .joints import JointedInfo

SEPARATOR = '~'
CYLINDER, PISTON = '4255', '4254'
LENGTH, TRAVEL = 110.0, 20.0     # eye to eye, and how much shorter it can get
SPRING_START, SPRING_LENGTH = 56.0, 44.0


def geometry_id(part_id, compression):
    return part_id if not compression else f'{part_id}{SEPARATOR}{compression:g}'


def children(mechanics, part_id):
    """(name, pose) of cylinder, piston and spring, or None when not such a shock."""
    part = mechanics.catalog_part(part_id)
    path = mechanics.root / 'parts' / f'{part.ldraw_id if part else part_id}.dat'
    if not path.is_file() or read_header(path).org_type.casefold() != 'shortcut':
        return None
    walker, _ = mechanics.service.walker()
    walker.walk(path.name, with_mesh=False)
    data = walker.source.get(path.name)
    if data is None or data.triangles or len(data.refs) != 3:
        return None
    found = {name.casefold().removesuffix('.dat'): pose for name, pose in data.refs}
    springs = [name for name in found if name not in (CYLINDER, PISTON)]
    if not {CYLINDER, PISTON} <= set(found) or len(springs) != 1:
        return None
    return tuple((name, found[name]) for name in (CYLINDER, PISTON, springs[0]))


def info(mechanics, part_id, compression):
    found = children(mechanics, part_id)
    if found is None or not 0 <= compression <= TRAVEL:
        raise ValueError(f'{part_id} cannot be {compression:g} LDU shorter')
    (cylinder, fixed), (piston, rod), (spring, coil) = found
    rod = Pose(rod.rotation, (rod.translation[0], rod.translation[1] - compression, rod.translation[2]))
    squeeze = (SPRING_LENGTH - compression) / SPRING_LENGTH
    coil = Pose((1, 0, 0, 0, squeeze, 0, 0, 0, 1), coil.translation)
    halves = ((mechanics.info(cylinder), fixed), (mechanics.info(piston), rod))
    connectors, owner, boxes = [], [], []
    for index, (child, pose) in enumerate(halves):
        for connector in child.connectors:
            if connector.kind != 'pin_hole':
                continue  # the rod and the bore are inside the part
            connectors.append(replace(
                connector, position=pose.point(connector.position), axis=pose.direction(connector.axis),
                ref=None if connector.ref is None else pose.direction(connector.ref)))
            owner.append(index)
        boxes.append(placed_box(pose, child.shape.bounds))
    bounds = tuple(tuple(pick(b[side][axis] for b in boxes) for axis in range(3))
                   for side, pick in ((0, min), (1, max)))
    base = mechanics.info(part_id)
    return JointedInfo(f'{geometry_id(part_id, compression)}.dat', tuple(connectors),
                       PartShape(bounds, None, None, None), base.description, base.release,
                       bodies=halves, body_of=tuple(owner), soft=((mechanics.info(spring), coil),))
