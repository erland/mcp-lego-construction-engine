"""Refine FormBlocks' coarse stud footprint blocker using known solid geometry."""
import numpy as np

from app.connect.kinds.stud import DATA

from .curved_sockets import STUD_RADIUS
from .faceted_stud_clearance import clears_faceted_stud


def clears_footprint(stud, other, pose, shape, registry, mate_distance, *,
                     service=None, stud_owner=None, stud_owner_pose=None):
    """Prove an unmatched stud has an empty entry volume in the other part.

    The upstream blocker works in the other part's local underside plane.
    Only refine that same upright stud case. The cylindrical entry volume
    must be clear of occupied voxel interiors; tangent contact is allowed.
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
    # The voxelizer jitters sampling points to avoid ambiguous triangle
    # crossings. Test the nominal grid cells, not jittered sample positions.
    # A rectangle is only the broad phase: the radial narrow phase tests
    # the whole voxel against the open cylindrical stud interior.
    low = np.array((x - STUD_RADIUS, y - height, z - STUD_RADIUS))
    high = np.array((x + STUD_RADIUS, y, z + STUD_RADIUS))
    lo = np.maximum(0, np.floor((low - shape.origin) / shape.step).astype(int))
    hi = np.minimum(shape.grid.shape,
                    np.ceil((high - shape.origin) / shape.step).astype(int))
    if np.any(hi <= lo):
        return True
    occupied = np.argwhere(shape.grid[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]) + lo
    cell_low = shape.origin + occupied * shape.step
    cell_high = cell_low + shape.step

    # Distance from the stud axis to the closest point of each voxel's
    # X/Z rectangle, rather than to its centre (which can miss intrusion).
    axis = np.array((x, z))
    near = np.maximum(0, np.maximum(cell_low[:, (0, 2)] - axis,
                                      axis - cell_high[:, (0, 2)]))
    radial_squared = np.sum(near * near, axis=1)
    epsilon = 1e-8  # numerical roundoff only, not a physical clearance tolerance
    axial_overlap = (cell_low[:, 1] < y - epsilon) & (cell_high[:, 1] > y - height + epsilon)
    if not np.any(axial_overlap & (radial_squared < STUD_RADIUS**2 - epsilon)):
        return True
    # The conservative cylinder can cut into matching 16-sided recesses.
    # Only use the exact source proof when both geometries and the original
    # native stud pose are available. Never loosen the socket guard above.
    return (service is not None and stud_owner is not None and stud_owner_pose is not None
            and clears_faceted_stud(service,other,pose,stud,stud_owner,stud_owner_pose))
