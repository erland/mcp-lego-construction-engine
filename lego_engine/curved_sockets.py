"""Recover stud sockets on partial-wall plates/tiles/wedges and recessed planes.

Use the nominal stud grid and the actual flattened LDraw mesh, including
mirrored references and patterned subparts. No part-ID profiles.
"""
from itertools import product
from math import cos, sin, tau

from app.connect.connector import make
from app.connect.geometry import _ray_hit
from app.connect.kinds.stud import DATA

GRID = DATA['grid']
# Standard stud radius is 6 LDU; allow the small contact tolerances of
# LDraw's segmented walls (not a general-purpose proximity test).
STUD_RADIUS = 6.0
CONTACT_TOLERANCE = 0.5
RAY_COUNT = 16
BRICK_HEIGHT = 24.0
PLATE_HEIGHT = 8.0
RECESSED_PLATE_SOURCE = 'cavity:recessed_plate_grid'
FLAT_PLATE_SOURCE = 'cavity:flat_plate_grid'


def grid_centres(low, high):
    pitch = GRID['pitch']
    half = pitch / 2
    # Anchor to a nominal outer grid edge, not the midpoint of a cutout.
    edges = [(low, 1), (high, -1)]
    points = set()
    for edge, sign in edges:
        if abs(edge / half - round(edge / half)) > 1e-6:
            continue
        x = edge + sign * half
        while low + half - 1e-6 <= x <= high - half + 1e-6:
            points.add(x)
            x += sign * pitch
    return sorted(points)


def radial_contacts(mesh, x, y, z):
    """Sample radial clearance at an actual slice of the mesh."""
    contacts = []
    for i in range(RAY_COUNT):
        a = i * tau / RAY_COUNT
        direction = (cos(a), 0, sin(a))
        distance = min((d for tri in mesh.triangles
                        if (d := _ray_hit(tri, (x, y, z), direction)) is not None),
                       default=float('inf'))
        if distance < STUD_RADIUS - CONTACT_TOLERANCE:
            return None
        if distance <= STUD_RADIUS + CONTACT_TOLERANCE:
            contacts.append(i)
    return contacts


def surrounds(contacts):
    return len(contacts) >= 3 and max(
        b - a for a, b in zip(contacts, contacts[1:] + [contacts[0] + RAY_COUNT])
    ) < RAY_COUNT / 2


def supported_socket(mesh, x, y, z, bottom, *, partial, deep_bottom=False):
    r = GRID['probe_radius']
    probes = ((x, z), (x + r, z), (x - r, z), (x, z + r), (x, z - r))
    if mesh.covered(x, z, y, GRID['plane_tolerance']):
        return False
    # A full-height stud must enter from below, and have a roof above.
    if any(mesh.crosses_vertical(px, pz, y - GRID['probe_depth'],
                                 bottom + GRID['probe_start'])
           for px, pz in probes):
        return False
    shallow_roof = mesh.crosses_vertical(x, z, y - GRID['probe_depth'], y - 6)
    if not shallow_roof:
        # A normal brick-height inverted slope may have a deep open cavity:
        # its mounting walls/ribs grip a stud near the bottom, not its roof.
        # Only the actual bottom plane qualifies, with a roof within one
        # brick height and stricter multi-height radial/entry evidence.
        if (not deep_bottom or abs(y-bottom) > 1e-6
                or not mesh.crosses_vertical(x, z, y - GRID['probe_depth'], y - BRICK_HEIGHT)):
            return False
        # Probe additional points inside the stud entry disk, including the
        # rim neighbourhood, rather than accepting a blocked cavity.
        for i in range(RAY_COUNT):
            a = i * tau / RAY_COUNT
            if mesh.crosses_vertical(x + (STUD_RADIUS-CONTACT_TOLERANCE)*cos(a),
                                     z + (STUD_RADIUS-CONTACT_TOLERANCE)*sin(a),
                                     y-GRID['probe_depth'], bottom+GRID['probe_start']):
                return False
    # Require a bearing face at the proposed mounting plane.
    if not any(mesh.covered(x + dx, z + dz, y, GRID['plane_tolerance'])
               for dx, dz in ((8, 0), (-8, 0), (0, 8), (0, -8))):
        return False
    contacts = radial_contacts(mesh, x, y - GRID['ray_height'], z)
    if contacts is None:
        return False
    if not shallow_roof:
        entrance = radial_contacts(mesh, x, y-.5, z)
        upper = radial_contacts(mesh, x, y - (DATA['stud']['height'] - .5), z)
        # No intrusion at any slice. Require actual surrounding grip at
        # two depths and three cardinal contacts: the fourth may be a
        # round bottom pin or a wall shared with the neighbouring cell.
        return (entrance is not None and upper is not None
                and all(surrounds(c) and len(set(c) & {0,4,8,12}) >= 3
                        for c in (contacts, upper)))
    if not partial:
        return all(i in contacts for i in (0, 4, 8, 12))
    # A partial-wall socket needs close contacts surrounding the stud, not
    # merely one wall or a nearby edge. No open semicircle is permitted.
    return surrounds(contacts)


def sockets(service, info, category, *, tube_only=False, recessed_only=False, deep_bottom=False):
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh = walk.mesh
    outline = mesh.footprint()
    if outline is None:
        return ()
    if category == 'tile':
        if outline.whole_cells(GRID['pitch'], GRID['cell_tolerance']) is None:
            return ()
        levels = (outline.bottom,)
    elif category == 'wedge':
        # Tapered corners can have partial surrounding walls even when
        # FormBlocks already identified the regular bottom row. Recover
        # only missing sockets at the existing lowest mounting plane.
        levels = (outline.bottom,)
    else:
        # Recessed plate-height mounting planes must actually occur in the
        # mesh; don't search arbitrary heights or offsets.
        levels = sorted({t[1] for t in mesh.triangles
                         if t[1] == t[4] == t[7]
                         and abs((outline.bottom - t[1]) / 8 - round((outline.bottom - t[1]) / 8)) < 1e-6})
    if recessed_only:
        levels = [y for y in levels if y < outline.bottom - 1e-6]
        if not levels:
            return ()
    if tube_only:
        # The tapered ends can shorten the mesh footprint near its bottom.
        # Use the known stud lattice to locate cells in the open underside.
        centres = sorted({(c.position[0], c.position[2]) for c in info.connectors
                          if c.kind == 'stud' and c.axis[1] < -0.99})
    else:
        centres = tuple(product(grid_centres(outline.x0, outline.x1),
                                grid_centres(outline.z0, outline.z1)))
        if category == 'slope' and not centres:
            # Inverted/tapered slopes may have a non-grid bottom outline:
            # e.g. the sloped wall intersects the footprint sampling band
            # between nominal stud edges. Use the actual upper stud lattice
            # as *candidate* X/Z positions, not as evidence of a socket.
            # The same entry, roof, bearing and surrounding-wall tests below
            # still have to pass at every real mounting plane independently.
            centres = sorted({(c.position[0], c.position[2]) for c in info.connectors
                              if c.kind == 'stud' and c.axis[1] < -0.99})
    existing = {c.position for c in info.connectors
                if c.kind == 'anti_stud' and c.axis[1] > 0.99} if category in {'wedge', 'tile'} else set()
    return tuple(make('anti_stud', (x, y, z), (0, 1, 0), source='cavity:curved_grid')
                 for x, z in centres for y in levels
                 if (x, y, z) not in existing
                 and supported_socket(mesh, x, y, z, outline.bottom,
                                      partial=category in {'tile', 'wedge'} or tube_only,
                                      deep_bottom=deep_bottom))


def plate_sockets(service, info, *, recessed=False):
    """Recover missing standard plate seats on an existing top-stud lattice.

    Each candidate is one plate below an actual upward stud. The full
    flattened mesh must independently prove a bearing face, entry, roof
    and radial grip. Existing native and offset tube connectors remain.
    """
    if info.shape.bounds is None:
        return ()
    bottom = info.shape.bounds[1][1]

    def mounting_plane(y, lowest):
        return y < lowest-1e-6 if recessed else abs(y-lowest) < 1e-6

    existing = {c.position for c in info.connectors
                if c.kind == 'anti_stud' and c.axis[1] > .99}
    candidates = {(x,y+PLATE_HEIGHT,z) for c in info.connectors
                  if c.kind == 'stud' and c.axis[1] < -.99
                  for x,y,z in (c.position,) if mounting_plane(y+PLATE_HEIGHT,bottom)}
    candidates -= existing
    if not candidates:
        return ()
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh = walk.mesh
    bottom = mesh.bottom()
    if bottom is None:
        return ()
    source = RECESSED_PLATE_SOURCE if recessed else FLAT_PLATE_SOURCE
    return tuple(make('anti_stud',(x,y,z),(0,1,0),source=source)
                 for x,y,z in sorted(candidates)
                 if mounting_plane(y,bottom) and supported_socket(mesh,x,y,z,bottom,partial=True))


def recessed_plate_sockets(service, info):
    return plate_sockets(service, info, recessed=True)



def clears_lower_stud(info, pose, stud):
    """A stud below a proven recessed socket does not reach its mounting face.

    Only used after exact-pose solid overlap checks have passed. FormBlocks'
    footprint blocker treats the lowest plane as a filled rectangle, even
    under a recess. Keep the exception confined to that socket's vertical
    entry column; it is not permission to ignore an actual overlap.
    """
    if stud.kind != 'stud' or info.shape.bounds is None:
        return False
    inverse = pose.inverse()
    x, y, z = inverse.point(stud.position)
    axis = inverse.direction(stud.axis)
    if axis[1] > -1 + 1e-8:
        return False
    return any(c.kind == 'anti_stud' and c.source in {'cavity:curved_grid', RECESSED_PLATE_SOURCE}
               and c.axis[1] > 1 - 1e-8
               and c.position[1] < info.shape.bounds[1][1] - 1e-6
               and abs(x - c.position[0]) < 1e-6
               and abs(z - c.position[2]) < 1e-6
               and y - c.position[1] >= DATA['stud']['height']
               for c in info.connectors)
