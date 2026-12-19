"""Recover a standard exposed stud from a source-proven elongated stud primitive."""
from math import cos, sin, tau
from re import fullmatch

from app.connect import Pose
from app.connect.connector import make
from app.connect.geometry import _ray_hit
from app.connect.vec import column, distance
from .city_wheels import oriented_references

# These primitives have the same 4 LDU height and 6 LDU external radius.
STUDS = frozenset({'stud2.dat', 'stud2a.dat'})


def candidates(root, reference, pose=Pose(), inverted=False, stack=()):
    if len(stack) >= 16 or reference in stack:
        return
    path = root / 'parts' / reference
    if not path.is_file():
        return
    for name, local, flip in oriented_references(path):
        transformed = pose.compose(local)
        if name in STUDS and not (inverted ^ flip):
            a, run, b = [column(transformed.rotation, i) for i in range(3)]
            if (1 < run[1] <= 3 and abs(run[0])+abs(run[2]) < 1e-6
                    and abs(a[1])+abs(b[1]) < 1e-6
                    and abs(sum(v*v for v in a)-1) < 1e-6
                    and abs(sum(v*v for v in b)-1) < 1e-6
                    and abs(sum(x*y for x,y in zip(a,b))) < 1e-6):
                x,y,z = transformed.point((0,-4,0))
                yield x,y+4,z
        elif fullmatch(r'(?:s/)?[a-z0-9][a-z0-9_-]*\.dat', name):
            yield from candidates(root,name,transformed,inverted ^ flip,(*stack,reference))


def connectors(root, service, info):
    positions = set(candidates(root, info.name))
    if not positions:
        return ()
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh = walk.mesh
    result = []
    for x,y,z in sorted(positions):
        if any(c.kind == 'stud' and distance(c.position,(x,y,z)) < .01
               for c in info.connectors):
            continue
        # The actual mounting plane must have at least three cardinal
        # bearing faces. The exterior cylinder must remain free at two
        # heights, and the ring around it must be accessible from above.
        if sum(mesh.covered(x+dx,z+dz,y,.05) for dx,dz in ((8,0),(-8,0),(0,8),(0,-8))) < 3:
            continue
        rays = [(cos(i*tau/16), sin(i*tau/16)) for i in range(16)]
        if any(mesh.crosses_vertical(x+r*dx,z+r*dz,y-4.1,y-.05)
               for dx,dz in rays for r in (6.5,7.5)):
            continue
        if not all(abs(min((d for t in mesh.triangles if
                    (d:=_ray_hit(t,(x+8*dx,y-depth,z+8*dz),(-dx,0,-dz))) is not None),
                    default=float('inf'))-2)<.15
                   for dx,dz in rays for depth in (1,3)):
            continue
        result.append(make('stud',(x,y,z),(0,-1,0),source='mesh:exposed_elongated_stud'))
    return tuple(result)
