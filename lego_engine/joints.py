"""Posable two-part shortcuts with an upright swivel or turntable joint.

A posed joint stays one inventory item. Its geometry is its two source
children: ``<part>@<degrees>`` names the second half turned about the joint
axis, relative to the shortcut's source pose. Angle zero is the unchanged
shortcut. Tilting joints are not supported, since they would leave studs at
angles the contact rules cannot verify.
"""
from dataclasses import dataclass, replace
from math import cos, radians, sin

from app.connect import Pose
from app.connect.shape import PartInfo, PartShape
from app.connect.spatial import placed_box
from app.connect.vec import apply, dot, sub
from app.library.headers import read_header

SEPARATOR = '@'
JOINT_PREFIXES = ('hinge_', 'turntable_')


@dataclass(frozen=True)
class Joint:
    children: tuple[tuple[str, Pose], tuple[str, Pose]]
    pivot: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class JointedInfo(PartInfo):
    bodies: tuple = ()        # ((child PartInfo, local Pose), ...)
    body_of: tuple = ()       # body index of each connector
    soft: tuple = ()          # ((child PartInfo, local Pose), ...) drawn but not solid


def bodies(info, pose):
    """The rigid solids of a part at a pose; one unless it is a posed joint."""
    if not isinstance(info, JointedInfo):
        return ((info, pose),)
    return tuple((child, pose.compose(local)) for child, local in info.bodies)


def drawn(info, pose):
    """Everything to show or export: the solids and what is only drawn."""
    if not isinstance(info, JointedInfo):
        return ((info, pose),)
    return tuple((child, pose.compose(local)) for child, local in (*info.bodies, *info.soft))


def turn(pivot, degrees):
    """Rotation about the vertical line through pivot (LDraw +Y)."""
    c, s = cos(radians(degrees)), sin(radians(degrees))
    rotation = tuple(round(v, 12) + 0.0 for v in (c, 0, s, 0, 1, 0, -s, 0, c))
    return Pose(rotation, sub(pivot, apply(rotation, pivot)))


def normalise(degrees):
    value = (degrees + 180.0) % 360.0 - 180.0
    value = 180.0 if value == -180.0 else round(value, 3)
    return value or None


def geometry_id(part_id, angle):
    return part_id if not angle else f'{part_id}{SEPARATOR}{angle:g}'


def joint(mechanics, part_id):
    """Return (Joint, None), or (None, reason) when the part cannot be posed."""
    part = mechanics.catalog_part(part_id)
    path = mechanics.root / 'parts' / f'{part.ldraw_id if part else part_id}.dat'
    if not path.is_file() or read_header(path).org_type.casefold() != 'shortcut':
        return None, 'not_a_jointed_assembly'
    walker, _ = mechanics.service.walker()
    walker.walk(path.name, with_mesh=False)
    data = walker.source.get(path.name)
    if data is None or data.triangles or len(data.refs) != 2:
        return None, 'not_a_two_part_assembly'
    children = tuple((name.casefold().removesuffix('.dat'), pose) for name, pose in data.refs)
    ports = []
    for name, pose in children:
        info = mechanics.info(name)
        if not info.found or info.shape.bounds is None:
            return None, 'joint_half_geometry_unavailable'
        ports.append([c.placed(pose) for c in info.connectors if c.kind.startswith(JOINT_PREFIXES)])
    for first in ports[0]:
        for second in ports[1]:
            if (mechanics.service.registry.mate(first, second) is None
                    or any(abs(a-b) > 1e-6 for a, b in zip(first.position, second.position))):
                continue
            if abs(dot(first.axis, (0, 1, 0))) < .999 or abs(dot(second.axis, (0, 1, 0))) < .999:
                return None, 'tilting_joint_unsupported'
            return Joint(children, tuple(first.position)), None
    return None, 'no_supported_joint'


def info(mechanics, part_id, angle):
    """Compose the two halves at an angle (including zero, for side analysis)."""
    found, reason = joint(mechanics, part_id)
    if found is None:
        raise ValueError(f'{part_id} cannot be posed: {reason}')
    halves, connectors, owner, boxes = [], [], [], []
    for index, (name, source) in enumerate(found.children):
        pose = turn(found.pivot, angle).compose(source) if index else source
        child = mechanics.info(name)
        halves.append((child, pose))
        for connector in child.connectors:
            # The joint itself is internal; it must not attract other halves.
            if not connector.kind.startswith(JOINT_PREFIXES):
                connectors.append(replace(  # unrounded, unlike placed()
                    connector, position=pose.point(connector.position),
                    axis=pose.direction(connector.axis),
                    ref=None if connector.ref is None else pose.direction(connector.ref)))
                owner.append(index)
        boxes.append(placed_box(pose, child.shape.bounds))
    bounds = tuple(tuple(pick(b[side][axis] for b in boxes) for axis in range(3))
                   for side, pick in ((0, min), (1, max)))
    base = mechanics.info(part_id)
    return JointedInfo(f'{part_id}{SEPARATOR}{angle:g}.dat', tuple(connectors),
                       PartShape(bounds, None, None, None), base.description, base.release,
                       bodies=tuple(halves), body_of=tuple(owner))
