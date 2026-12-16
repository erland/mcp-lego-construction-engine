"""Find stud sockets at explicit recessed mounting faces in LDraw."""
from dataclasses import replace
from itertools import product

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.geometry import Footprint
from app.connect.kinds.stud import DATA, grid_cells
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
            probes = ((x, z), (x + radius, z), (x - radius, z), (x, z + radius), (x, z - radius))
            if y + GRID['probe_start'] < bottom and any(
                mesh.crosses_vertical(px, pz, y + GRID['probe_start'], bottom) for px, pz in probes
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
