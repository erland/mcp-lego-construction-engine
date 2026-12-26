"""Gears in mesh: their teeth share space that a solid model cannot interleave.

The pitch radius follows from the tooth count in the catalog description
(1.25 LDU per tooth: 8 teeth make 10 LDU, 24 teeth 30 LDU). Two gears that sit
where their pitch circles touch may overlap in the toothed rim and nowhere else.
"""
from dataclasses import replace
import re

import numpy as np

from app.connect import solid
from app.connect.vec import dot, sub

TOOTHED = re.compile(r'^Technic Gear\s+(\d+) Tooth')
PITCH_PER_TOOTH = 1.25
# How far inside the pitch circle a tooth reaches.
TOOTH_DEPTH = 4.0
# Side by side the distance is fixed; a bevel or crown gear may sit a little
# in or out along its axle and still engage.
SPUR_SLACK = 1.0
BEVEL_SLACK = 3.0


def _gear(mechanics, info, pose):
    """(centre, axis, pitch radius, ends of the gear along the axis) or None."""
    part = mechanics.catalog_part(info.name.removesuffix('.dat'))
    found = TOOTHED.match(part.description) if part is not None else None
    holes = [c for c in info.connectors if c.kind in ('axle_hole', 'pin_hole')]
    if found is None or not holes or info.shape.bounds is None:
        return None
    hole = min(holes, key=lambda c: dot(c.position, c.position)).placed(pose)
    low, high = info.shape.bounds
    ends = [dot(sub(pose.point((x, y, z)), hole.position), hole.axis)
            for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    return hole.position, hole.axis, int(found.group(1)) * PITCH_PER_TOOTH, (min(ends), max(ends))


def in_mesh(first, second):
    centre, axis, radius, ends = first
    other_centre, other_axis, other_radius, other_ends = second
    offset = sub(other_centre, centre)
    cosine = dot(axis, other_axis)
    if abs(cosine) > .999:
        along = dot(offset, axis)
        apart = max(dot(offset, offset) - along * along, 0) ** .5
        turned = sorted(along + end * (1 if cosine > 0 else -1) for end in other_ends)
        return (abs(apart - radius - other_radius) <= SPUR_SLACK
                and min(ends[1], turned[1]) - max(ends[0], turned[0]) > 0)
    if abs(cosine) > .001:
        return False
    # Square axles must cross; each gear then stands off the crossing by the
    # other's pitch radius.
    t, u = dot(offset, axis), -dot(offset, other_axis)
    gap = sub(tuple(a + t * b for a, b in zip(centre, axis)),
              tuple(a + u * b for a, b in zip(other_centre, other_axis)))
    if dot(gap, gap) > 1:
        return False
    for (low, high), crossing, partner in ((ends, t, other_radius), (other_ends, u, radius)):
        near, far = sorted((abs(low - crossing), abs(high - crossing)))
        if (low - crossing) * (high - crossing) <= 0 or not near - BEVEL_SLACK <= partner <= far + BEVEL_SLACK:
            return False
    return True


def _without_rim(shape, pose, gear):
    centre, axis, radius, _ = gear
    filled = np.argwhere(shape.grid)
    cells = shape.origin + (filled + .5) * shape.step
    world = cells @ np.array(pose.rotation).reshape(3, 3).T + np.array(pose.translation)
    offset = world - np.array(centre)
    along = offset @ np.array(axis)
    radial = np.sum(offset**2, axis=1) - along**2
    grid = shape.grid.copy()
    grid[tuple(filled[radial > max(radius - TOOTH_DEPTH, 0)**2].T)] = False
    return replace(shape, grid=grid)


def mesh_overlap(mechanics, a, a_pose, b, b_pose, tolerance):
    """False when two gears in mesh overlap only in their teeth."""
    first, second = _gear(mechanics, a, a_pose), _gear(mechanics, b, b_pose)
    if first is None or second is None or not in_mesh(first, second):
        return True
    a_solid, b_solid = mechanics.solids.get(a.name), mechanics.solids.get(b.name)
    if a_solid is None or b_solid is None:
        return True
    return solid.meet(_without_rim(a_solid, a_pose, first), a_pose,
                      _without_rim(b_solid, b_pose, second), b_pose).depth > tolerance
