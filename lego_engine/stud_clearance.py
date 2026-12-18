"""Refine FormBlocks' coarse stud footprint blocker using known solid geometry."""
import numpy as np

from app.connect.kinds.stud import DATA

from .curved_sockets import STUD_RADIUS


def clears_footprint(stud, other, pose, shape, registry, mate_distance):
    """Prove an unmatched stud has an empty entry volume in the other part.

    The upstream blocker works in the other part's local underside plane.
    Only refine that same upright stud case. A conservative square around
    the standard stud, rather than a centre ray, must be free of material.
    Never release a compatible socket which the snap engine did not pair.
    """
    if (stud.kind != 'stud' or shape is None or shape.step > 1.0
            or not shape.grid.any()):
        return False
    inverse = pose.inverse()
    if any(abs(a - b) > 1e-8 for a, b in zip(inverse.direction(stud.axis), (0, -1, 0))):
        return False
    for socket in other.connectors:
        if socket.kind == 'anti_stud':
            mate = registry.mate(stud, socket.placed(pose))
            if mate is not None and mate.residual <= mate_distance:
                return False
    x, y, z = inverse.point(stud.position)
    height = DATA['stud']['height']
    radius = STUD_RADIUS + shape.step / 2
    window = shape.window(np.array((x - radius, y - height, z - radius)),
                          np.array((x + radius, y, z + radius)))
    if window is None:
        return True
    lo, hi = window
    occupied = np.argwhere(shape.grid[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]])
    # Exclude the bearing plane itself: material beyond either end of the
    # stud is not an intrusion into its entry volume.
    centres = shape.centre(occupied + lo)
    return not bool(np.any((centres[:, 1] > y - height) & (centres[:, 1] < y)))
