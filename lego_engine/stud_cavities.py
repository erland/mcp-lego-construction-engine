"""Find stud sockets at explicit recessed mounting faces in LDraw."""
from collections import OrderedDict
from dataclasses import replace
from functools import lru_cache
from itertools import product

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.geometry import Footprint
from app.connect.kinds.stud import DATA, grid_cells
from .stud_geometry import STUD_RADIUS, cardinal_probes, vertical_clear
from app.ldraw import Bfc, SubfileRef, parse_text
from app.library.names import normalise_reference

GRID = DATA['grid']
BRACKET_BOXES = ('box5.dat', 'box4-1.dat', 'box4-4a.dat', 'box5-1.dat')
BRACKET_SOURCE = 'cavity:bracket_box'


def open_boxes(path, primitives=('box5.dat',)):
    """Yield downward-facing openings made with the inverted box primitives."""
    invert_next = False
    for record in parse_text(path.read_bytes()):
        if isinstance(record, Bfc) and record.statement == 'INVERTNEXT':
            invert_next = True
        if not isinstance(record, SubfileRef):
            continue
        inverted = invert_next
        invert_next = False
        if not inverted or normalise_reference(record.name) not in primitives:
            continue
        # The box is open at local Y=0. Only use rectangular horizontal
        # openings with vertical walls, including quarter-turns about Y.
        xx, xy, xz, yx, yy, yz, zx, zy, zz = record.matrix
        if yy >= -GRID['probe_depth'] or any((xy, yx, yz, zy)):
            continue
        if not ((xx and zz and not (xz or zx)) or (xz and zx and not (xx or zz))):
            continue
        pose = Pose.from_ldraw(record.position, record.matrix)
        corners = [pose.point((x, 0, z)) for x, z in product((-1, 1), repeat=2)]
        xs, _, zs = zip(*corners)
        yield Footprint(min(xs), max(xs), min(zs), max(zs), record.position[1])


def underside_sockets(path, service, info, *, primitives=('box5.dat',)):
    boxes = tuple(open_boxes(path, primitives))
    if not boxes:
        return ()
    stud_centres = {
        (c.position[0], c.position[2])
        for c in info.connectors if c.kind == 'stud' and c.axis[1] < -0.99
    }
    if not stud_centres:
        return ()
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh = walk.mesh
    bottom = mesh.bottom()
    if bottom is None:
        return ()

    half_pitch = GRID['pitch'] / 2
    radius = GRID['probe_radius']
    sockets = set()
    for box in boxes:
        y = box.bottom
        for x, z in stud_centres:
            if not (box.x0 + radius < x < box.x1 - radius and box.z0 + radius < z < box.z1 - radius):
                continue
            cell = Footprint(x - half_pitch, x + half_pitch, z - half_pitch, z + half_pitch, y)
            # Check the entry from below as well as the cavity in the full mesh.
            probes = cardinal_probes(x, z, radius)
            if y + GRID['probe_start'] < bottom and not vertical_clear(
                mesh, probes, y + GRID['probe_start'], bottom
            ):
                continue
            sockets.update(grid_cells(mesh, cell, GRID))
    source = BRACKET_SOURCE if primitives == BRACKET_BOXES else 'cavity:box5.dat'
    return tuple(make('anti_stud', p, (0, 1, 0), source=source) for p in sorted(sockets))


def clear_bracket_cavity(shape, path, service, info):
    """Clear voxel fill only within a source-proven open mounting cavity."""
    boxes = tuple(open_boxes(path, BRACKET_BOXES))
    if not boxes:
        return shape
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return shape
    mesh = walk.mesh
    if info.shape.bounds is None:
        return shape
    bottom = info.shape.bounds[1][1]
    grid = shape.grid.copy()
    # Restrict to openings for which the stud-socket probe succeeded.
    for box in boxes:
        if not any(c.source == BRACKET_SOURCE and c.position[1] == box.bottom
                   and box.x0 < c.position[0] < box.x1 and box.z0 < c.position[2] < box.z1
                   for c in info.connectors):
            continue
        cells = np.argwhere(grid)
        points = shape.centre(cells)
        mask = ((points[:, 0] > box.x0) & (points[:, 0] < box.x1)
                & (points[:, 2] > box.z0) & (points[:, 2] < box.z1)
                & (points[:, 1] > box.bottom - GRID['probe_depth']))
        # From the interior point down to the outside, the full mesh must
        # have no intervening surface. In particular retain internal ribs.
        for cell, (x, y, z) in zip(cells[mask], points[mask]):
            if not mesh.crosses_vertical(x, z, y, bottom + shape.step):
                grid[tuple(cell)] = False
    return replace(shape, grid=grid)

SHEET_CELLS = 2
CACHED_REFINEMENTS = 256
_refined = OrderedDict()


def _clear_seam_sheet(grid, shape, mesh, plane, probes, outside, inset):
    """Drop filled cells that are clearly voxel artefacts under a mounting plane.

    All three must hold: within two cells below the plane, at most two cells
    thick along X or Z, and no mesh surface anywhere between cell and outside.
    """
    filled = shape.grid
    cells = np.argwhere(filled)
    points = shape.origin+(cells+.5)*shape.step
    top = points[:,1]-shape.step/2
    for cell,(px,py,pz) in zip(cells[(top >= plane-1e-8) & (top < plane+SHEET_CELLS*shape.step-1e-8)],
                               points[(top >= plane-1e-8) & (top < plane+SHEET_CELLS*shape.step-1e-8)]):
        if not any(_run(filled, cell, axis) <= SHEET_CELLS for axis in (0,2)):
            continue
        if not any(mesh.crosses_vertical(px+dx,pz+dz,py-inset,outside) for dx,dz in probes):
            grid[tuple(cell)] = False


def _run(grid, cell, axis):
    """Length of the filled run through a cell, counted up to one past a sheet."""
    length = 1
    for direction in (-1,1):
        index = list(cell)
        while length <= SHEET_CELLS:
            index[axis] += direction
            if not 0 <= index[axis] < grid.shape[axis] or not grid[tuple(index)]:
                break
            length += 1
    return length


def clear_seated_stud_cavities(shape, service, receiver, pose, other, other_pose):
    """Refine false voxel fill inside source-proven, exactly mated stud cavities.

    Only modify a private copy for this pair, and only cells inside a standard
    stud entry cylinder at an identified downward-facing socket. Require an
    unobstructed ray to the exterior at the centre and four inset cell corners.
    Also drop the thin voxel sheet that an LDraw seam can leave across an
    open underside, just below the mounting plane.

    This is not a general exemption for overlap at mating connectors.
    """
    if shape is None or shape.step > 1.0:
        return shape
    sockets = [c for c in receiver.connectors
               if c.kind == 'anti_stud' and all(abs(a-b)<=1e-8 for a,b in zip(c.axis,(0,1,0)))]
    if not sockets:
        return shape
    seats = _seats(service, sockets, pose, other, other_pose)
    if not seats or not shape.grid.any():
        return shape
    # A search tries many poses that seat the same sockets; refine each set once.
    key = (id(shape), tuple(seats))
    if key in _refined:
        _refined.move_to_end(key)
        return _refined[key][1]
    result = _clear_seats(shape, service, receiver.name, seats)
    _refined[key] = shape, result  # Holding the shape keeps its id from being reused.
    if len(_refined) > CACHED_REFINEMENTS:
        _refined.popitem(last=False)
    return result


@lru_cache(maxsize=256)
def _studs(connectors):
    """A part's studs and their positions, which every pose tried against it needs."""
    studs = [c for c in connectors if c.kind == 'stud']
    return studs, np.array([c.position for c in studs])


def _seats(service, sockets, pose, other, other_pose):
    """Positions of the sockets that a stud of the other part is exactly seated in."""
    studs, local = _studs(other.connectors)
    if not studs:
        return []
    inverse, other_inverse = pose.inverse(), other_pose.inverse()
    placed = [socket.placed(pose) for socket in sockets]
    # Place only the studs that could coincide; a baseplate has over a thousand.
    targets = np.array([other_inverse.point(fixed.position) for fixed in placed])
    close = (np.abs(local[None, :, :] - targets[:, None, :]) < .01).all(axis=2)
    seats = []
    for row in np.flatnonzero(close.any(axis=1)):
        socket, fixed = sockets[row], placed[row]
        for stud in (studs[i].placed(other_pose) for i in np.flatnonzero(close[row])):
            if any(abs(a-b)>1e-6 for a,b in zip(stud.position,fixed.position)):
                continue
            if any(abs(a-b)>1e-8 for a,b in zip(inverse.direction(stud.axis),(0,-1,0))):
                continue
            mate = service.registry.mate(stud,fixed)
            if mate is not None and mate.residual < 1e-6:
                seats.append(socket.position)
                break
    return seats


@lru_cache(maxsize=64)
def _part_walk(service, name):
    walker, _ = service.walker()
    return walker.walk(name)


def _clear_seats(shape, service, name, seats):
    walk = _part_walk(service, name)
    if not walk.found or walk.missing or walk.cycles:
        return shape
    mesh = walk.mesh
    bottom = mesh.bottom()
    if bottom is None:
        return shape

    grid = shape.grid.copy()
    height = DATA['stud']['height']
    step = shape.step
    inset = .49 * step
    probes = ((0,0),(-inset,-inset),(-inset,inset),(inset,-inset),(inset,inset))
    for x,y,z in seats:
        low = np.array((x-STUD_RADIUS,y-height,z-STUD_RADIUS))
        high = np.array((x+STUD_RADIUS,y,z+STUD_RADIUS))
        lo = np.maximum(0,np.floor((low-shape.origin)/step).astype(int))
        hi = np.minimum(grid.shape,np.ceil((high-shape.origin)/step).astype(int))
        if np.any(hi <= lo):
            continue
        cells = np.argwhere(grid[lo[0]:hi[0],lo[1]:hi[1],lo[2]:hi[2]])+lo
        points = shape.origin+(cells+.5)*step
        radial = (points[:,0]-x)**2+(points[:,2]-z)**2
        eligible = ((radial < STUD_RADIUS**2) & (points[:,1]-step/2 >= y-height-1e-8)
                    & (points[:,1]+step/2 <= y+1e-8))
        # Trace through the whole remaining mesh, not just to the socket
        # plane: a lower wall or rib must not be erased under a recess.
        outside = bottom+step
        for cell,(px,py,pz) in zip(cells[eligible],points[eligible]):
            if not any(mesh.crosses_vertical(px+dx,pz+dz,py-inset,outside)
                       for dx,dz in probes):
                grid[tuple(cell)] = False
    _clear_seam_sheet(grid, shape, mesh, min(y for _,y,_ in seats), probes, bottom+step, inset)
    return shape if np.array_equal(grid,shape.grid) else replace(shape,grid=grid)
