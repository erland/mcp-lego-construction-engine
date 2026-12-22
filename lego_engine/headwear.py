"""Recover recessed minifigure headwear sockets from LDraw tube primitives."""
from .stud_geometry import (
    GRID, STUD_RADIUS, CONTACT_TOLERANCE, radial_contacts, surrounds,
    bearing_contacts, ring_probes, entry_clear,
)


def sockets(service, info):
    """Retain the actual primitive opening, not the skirt's bounding bottom.

    The standard downward-facing tube already supplies the seat and axis.
    Require clearance through the entire mesh, a mounting annulus and
    surrounding radial grip at two depths before exposing that seat.
    """
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh = walk.mesh
    bottom = mesh.bottom()
    if bottom is None:
        return ()
    found = []
    for c in walk.connectors:
        if c.kind != 'anti_stud' or c.axis[1] < 1-1e-8 or not c.source.startswith('tube:'):
            continue
        x,y,z = c.position
        if y > bottom+GRID['plane_tolerance']:
            continue
        # The tube opening must be inside an actual annular bearing surface.
        # Split tubes have opposed bearing faces rather than a full ring.
        bearing = list(bearing_contacts(mesh, x, y, z, radius=7))
        if not (all(bearing[:2]) or all(bearing[2:])):
            continue
        radius = STUD_RADIUS-CONTACT_TOLERANCE
        probes = [(x,z)]
        probes.extend(point for r in (3, radius) for point in ring_probes(x, z, r))
        if not entry_clear(mesh, probes, y, bottom):
            continue
        contacts = [radial_contacts(mesh,x,y-depth,z) for depth in (1,3)]
        if not all(r is not None and surrounds(r) and len(r)>=10 for r in contacts):
            continue
        found.append(c)
    return tuple(found)
