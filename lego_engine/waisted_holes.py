"""Two-stud pin holes that LDraw draws as one, though each end takes its own pin.

Such a hole widens in the middle, where the lip of a pin from either mouth
catches, as in the engine cylinder head 2850b. FormBlocks pairs the two mouth
primitives into one hole of 40 LDU that only a full-length shaft would fit.
"""
from dataclasses import replace

import numpy as np

from app.connect.connector import make
from app.connect.vec import add, scale

LENGTH = 40
# The widening is wider than the 6 LDU bore and no wider than a collar recess.
BORE, RECESS = 6.5, 8.5
MIDDLE = 3


def _waisted(points, hole):
    offset = points - np.asarray(hole.position)
    along = offset @ np.asarray(hole.axis)
    radial = np.sqrt(np.maximum(np.sum(offset**2, axis=1) - along**2, 0))
    return bool(np.any((np.abs(along) <= MIDDLE) & (radial > BORE) & (radial < RECESS)))


def augment(service, info):
    long = [c for c in info.connectors if c.kind == 'pin_hole' and abs(c.length - LENGTH) < .01]
    if not long:
        return info
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return info
    points = np.asarray(walk.mesh.triangles, dtype=float).reshape(-1, 3)
    split = {c for c in long if _waisted(points, c)}
    if not split:
        return info
    connectors = []
    for c in info.connectors:
        if c not in split:
            connectors.append(c)
            continue
        connectors.extend(make(c.kind, add(c.position, scale(c.axis, end)), c.axis, ref=c.ref,
                               length=LENGTH / 2, source=c.source)
                          for end in (-LENGTH / 4, LENGTH / 4))
    return replace(info, connectors=tuple(connectors))
