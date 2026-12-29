"""Empty space in line with a hole that the solid model wrongly fills.

Voxelising some parts fills space on a hole's axis that no surface encloses,
such as in front of the centre axle hole of wheel rim 15038, so that an axle
through the wheel reads as a collision. Beyond a mouth of a hole, where no
surface of the source mesh comes within a shaft's reach of the axis all the
way out, there is nothing to hit.
"""
from functools import lru_cache

import numpy as np

# Surfaces in the plane of the mouth belong to the hole.
MOUTH = .05


def _distance(polygon):
    """From the origin to a convex polygon in the plane, zero when inside it."""
    sides, best = [], np.inf
    for p, q in zip(polygon, np.roll(polygon, -1, axis=0)):
        edge = q - p
        t = np.clip(-(p @ edge) / max(edge @ edge, 1e-12), 0, 1)
        best = min(best, np.linalg.norm(p + t * edge))
        sides.append(edge[0] * -p[1] - edge[1] * -p[0])
    inside = len(sides) > 2 and (all(s > 1e-9 for s in sides) or all(s < -1e-9 for s in sides))
    return 0 if inside else best


def _clear(triangles, centre, outward, start, radius):
    """True when no surface is within radius of the axis beyond start."""
    side = np.cross(outward, (1, 0, 0) if abs(outward[0]) < .9 else (0, 1, 0))
    side /= np.linalg.norm(side)
    across = np.stack((side, np.cross(outward, side)))
    offset = triangles - centre
    along = offset @ outward - start
    flat = offset @ across.T
    near = (along.max(axis=1) > 0) & (flat.min(axis=1) <= radius).all(axis=1) & (flat.max(axis=1) >= -radius).all(axis=1)
    for heights, points in zip(along[near], flat[near]):
        kept = []
        for i in range(3):
            a, b, p, q = heights[i], heights[(i + 1) % 3], points[i], points[(i + 1) % 3]
            if a > 0:
                kept.append(p)
            if (a > 0) != (b > 0):
                kept.append(p + (q - p) * (a / (a - b)))
        if kept and _distance(np.asarray(kept)) < radius:
            return False
    return True


@lru_cache(maxsize=256)
def _triangles(service, name):
    walker, _ = service.walker()
    walk = walker.walk(name)
    if not walk.found or walk.missing or walk.cycles:
        return None
    return np.asarray(walk.mesh.triangles, dtype=float).reshape(-1, 3, 3)


def open_ends(service, name, hole, radius):
    """The mouths, as signs along the axis, with provably nothing beyond them."""
    triangles = _triangles(service, name)
    if triangles is None:
        return ()
    axis = np.asarray(hole.axis, dtype=float)
    return tuple(sign for sign in (1, -1)
                 if _clear(triangles, np.asarray(hole.position), sign * axis, hole.length / 2 + MOUTH, radius))
