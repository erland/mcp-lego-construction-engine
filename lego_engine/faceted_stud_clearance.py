"""Narrow-phase clearance against a source-proven LDraw stud primitive.

The standard stud has 16 faceted sides, not a perfect cylinder. A matching
faceted cutout may therefore fail the conservative voxel/cylinder test.
Only an identified native primitive with a rigid source transform is
admitted; test every receiver triangle against its open convex envelope.
"""
from functools import lru_cache
from math import atan2, hypot

import numpy as np

from app.connect import Pose
from app.library.names import normalise_reference

PRIMITIVES = frozenset({'stud.dat', 'stud2.dat'})
# LDraw primitives use decimal coordinates; this only admits the tiny
# rounding difference between equivalent transformed facets, not .1 LDU
# of radial intrusion into the actual stud polygon.
FACET_EPSILON = .002
HEIGHT = 4.0
RADIUS = 6.0


@lru_cache(maxsize=64)
def native_studs(service, name):
    """Collect full source poses (including rotations/mirrors in subparts)."""
    walker, _ = service.walker()
    poses = []

    def visit(reference, pose, stack):
        key = normalise_reference(reference)
        if key in stack or len(stack) >= 64:
            return False
        if key in PRIMITIVES:
            poses.append((key, pose))
            return True
        data = walker.source.get(reference)
        if data is None:
            return False
        return all(visit(ref, pose.compose(local), (*stack,key))
                   for ref,local in data.refs)

    return tuple(poses) if visit(name,Pose(),()) else ()


@lru_cache(maxsize=4)
def primitive_planes(service, name):
    """Read the actual standard primitive outer polygon, not an ideal circle."""
    walker, _ = service.walker()
    result = walker.walk(name)
    if not result.found or result.missing or result.cycles:
        return ()
    if {y for tri in result.mesh.triangles for y in tri[1::3]} != {-HEIGHT,0.0}:
        return ()
    points = { (round(x,10),round(z,10)) for tri in result.mesh.triangles
               for x,y,z in zip(tri[::3],tri[1::3],tri[2::3])
               if abs(hypot(x,z)-RADIUS) < .002 }
    if len(points)!=16:
        return ()
    vertices = sorted(points,key=lambda p:atan2(p[1],p[0]))
    planes = []
    for (x,z),(qx,qz) in zip(vertices,vertices[1:]+vertices[:1]):
        nx,nz = qz-z,x-qx
        length = hypot(nx,nz)
        if length <= FACET_EPSILON:
            return ()
        nx,nz = nx/length,nz/length
        limit = nx*x+nz*z
        if not 5.88 < limit < 5.89 or any(nx*a+nz*b > limit+1e-8 for a,b in vertices):
            return ()
        planes.append(((nx,0,nz),limit))
    return tuple(planes) + (((0,1,0),0),((0,-1,0),HEIGHT))


def intersects_open_prism(tri, planes):
    """Clip a triangle by all prism halfspaces, inset by source roundoff.

    Empty intersection proves the triangle is outside the actual open
    stud volume. No surface sampling, so thin ribs cannot slip between probes.
    """
    poly = list(tri)
    for normal, limit in planes:
        limit -= FACET_EPSILON
        clipped = []
        prev = poly[-1]
        prev_d = float(np.dot(normal,prev))-limit
        for point in poly:
            d = float(np.dot(normal,point))-limit
            if (d<=0) != (prev_d<=0):
                clipped.append(prev+(point-prev)*(prev_d/(prev_d-d)))
            if d<=0:
                clipped.append(point)
            prev,prev_d = point,d
        if not clipped:
            return False
        poly = clipped
    return True


@lru_cache(maxsize=256)
def mesh_clear(service, receiver_name, primitive, stud_in_receiver):
    planes = primitive_planes(service,primitive)
    if not planes:
        return False
    walker, _ = service.walker()
    result = walker.walk(receiver_name)
    if not result.found or result.missing or result.cycles:
        return False
    mesh = result.mesh
    bottom = mesh.bottom()
    x,y,z = stud_in_receiver.translation
    if bottom is None or abs(y-bottom)>1e-6:
        return False
    # Ensure the centre of the prism communicates with the exterior below
    # the receiver, so absence of surface intersections cannot mistake a
    # fully embedded stud for an empty cavity.
    if mesh.crosses_vertical(x,z,y-HEIGHT+FACET_EPSILON,bottom+1):
        return False
    triangles = np.asarray(mesh.triangles,dtype=float).reshape(-1,3,3)
    if not len(triangles):
        return False
    inv = stud_in_receiver.inverse()
    triangles = triangles @ np.asarray(inv.rotation).reshape(3,3).T + inv.translation
    lo,hi = triangles.min(axis=1),triangles.max(axis=1)
    bounds_lo = np.array((-RADIUS,-HEIGHT,-RADIUS))
    bounds_hi = np.array((RADIUS,0,RADIUS))
    near = np.all(hi>=bounds_lo,axis=1) & np.all(lo<=bounds_hi,axis=1)
    return not any(intersects_open_prism(tri,planes) for tri in triangles[near])


def clears_faceted_stud(service, receiver, receiver_pose, stud, owner, owner_pose):
    if stud.source not in PRIMITIVES:
        return False
    # Match the connector to a unique native primitive occurrence. A
    # connector alone does not carry its faceting orientation.
    found = []
    for primitive,local in native_studs(service,owner.name):
        if primitive != stud.source:
            continue
        world = owner_pose.compose(local)
        if any(abs(a-b)>1e-6 for a,b in zip(world.translation,stud.position)):
            continue
        matrix = np.asarray(world.rotation).reshape(3,3)
        if not np.allclose(matrix.T @ matrix,np.eye(3),atol=1e-6,rtol=0):
            continue
        if any(abs(a-b)>1e-8 for a,b in zip(world.direction((0,-1,0)),stud.axis)):
            continue
        found.append((primitive,receiver_pose.inverse().compose(world)))
    return len(found)==1 and mesh_clear(service,receiver.name,*found[0])
