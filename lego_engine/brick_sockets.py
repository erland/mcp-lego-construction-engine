"""Complete standard-height brick profiles from the actual stud lattice.

Deep cavities can have curved grip walls or open diagonal spaces between
tubes. Only the former become sockets; the latter can accommodate a stud
without independently securing a connection.
"""
from dataclasses import replace
from functools import lru_cache

from app.connect.connector import make

from .stud_geometry import (
    BRICK_HEIGHT, CONTACT_TOLERANCE, GRID, STUD_RADIUS,
    radial_contacts, surrounds, opposed_contacts, ring_probes,
    mounting_open, entry_clear, has_roof, bearing_contacts,
    wall_contacts, encircles,
)

SOURCE = 'cavity:brick_grid'
GRID_ROUNDOFF = .002
PLANE_ROUNDOFF = .001


def lattice(info):
    if info.shape.bounds is None:
        return set()
    bottom = info.shape.bounds[1][1]
    return {(x, y+BRICK_HEIGHT, z) for c in info.connectors
            if c.kind == 'stud' and c.axis[1] < -.99
            for x,y,z in (c.position,) if abs(y+BRICK_HEIGHT-bottom) <= PLANE_ROUNDOFF}


def classify(mesh, x, y, z):
    """Return grip, passive tangent clearance, or neither."""
    bottom = mesh.bottom()
    if bottom is None or abs(y-bottom) > PLANE_ROUNDOFF:
        return None
    if not mounting_open(mesh, x, y, z):
        return None
    # Probe the entire entry depth at the centre, inner disk and rim.
    probes = [(x,z)] + [
        point for radius in (GRID['probe_radius'], STUD_RADIUS-CONTACT_TOLERANCE)
        for point in ring_probes(x, z, radius)]
    if not entry_clear(mesh, probes, y, bottom):
        return None
    if not has_roof(mesh, x, y, z, BRICK_HEIGHT):
        return None
    slices = [radial_contacts(mesh,x,y-offset,z)
              for offset in (.5,GRID['ray_height'],3.5)]
    if any(c is None for c in slices):
        return None
    bearing = any(bearing_contacts(mesh, x, y, z))
    if bearing and all(surrounds(c) for c in slices):
        return 'grip'
    # A skirt notched at the diagonals has no wall on the cardinal axes:
    # the notch edges and the centre tube hold the stud instead. Require
    # those exact contacts to encircle it at every depth.
    if all((c := wall_contacts(mesh,x,y-offset,z)) is not None and encircles(c)
           for offset in (.5,GRID['ray_height'],3.5)):
        return 'grip'
    # Opposed tangent contacts, without full surrounding grip, can
    # accommodate an unmatched stud. Never count them as a connection.
    if all(opposed_contacts(c) for c in slices):
        return 'passive'
    return None


def augment(service, info):
    centres = lattice(info)
    if not centres:
        return info
    # Upstream grid extraction can shift a curved bounding box by .001
    # LDU. Restore only existing grid sockets on a proven top-stud
    # lattice, not arbitrary offsets or native tube positions.
    connectors = []
    for c in info.connectors:
        if c.kind == 'anti_stud' and c.axis[1] > .99 and c.source == 'grid':
            matches = [p for p in centres if all(abs(a-b)<=GRID_ROUNDOFF for a,b in zip(p,c.position))]
            if len(matches)==1:
                c = replace(c,position=matches[0])
        connectors.append(c)
    missing = centres - {c.position for c in connectors if c.kind=='anti_stud' and c.axis[1]>.99}
    if missing:
        walker, _ = service.walker()
        walk = walker.walk(info.name)
        if walk.found and not walk.missing and not walk.cycles:
            connectors.extend(make('anti_stud',p,(0,1,0),source=SOURCE)
                              for p in sorted(missing) if classify(walk.mesh,*p)=='grip')
    return replace(info,connectors=tuple(connectors))


@lru_cache(maxsize=256)
def passive_at(service, name, position):
    walker, _ = service.walker()
    walk = walker.walk(name)
    return (walk.found and not walk.missing and not walk.cycles
            and classify(walk.mesh,*position)=='passive')


def clears_passive(mechanics, info, pose, stud, mate_distance):
    if stud.kind != 'stud':
        return False
    part = mechanics.catalog_part(info.name.removesuffix('.dat'))
    if part is None or part.category.casefold() != 'brick':
        return False
    inverse = pose.inverse()
    if any(abs(a-b)>1e-8 for a,b in zip(inverse.direction(stud.axis),(0,-1,0))):
        return False
    local = inverse.point(stud.position)
    matches = [p for p in lattice(info) if all(abs(a-b)<1e-6 for a,b in zip(p,local))]
    if len(matches)!=1:
        return False
    # A compatible socket which failed pairing may be occupied. Never
    # reinterpret it as a passive opening.
    for socket in info.connectors:
        if socket.kind=='anti_stud':
            mate = mechanics.service.registry.mate(stud,socket.placed(pose))
            if mate is not None and mate.residual<=mate_distance:
                return False
    return passive_at(mechanics.service,info.name,matches[0])
