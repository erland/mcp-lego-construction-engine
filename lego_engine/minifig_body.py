"""Source-evidenced rigid minifigure neck, waist, foot and grip interfaces."""
from math import inf
from re import search
from pathlib import PureWindowsPath

from app.connect import Pose
from app.connect.connector import make, POSITION_STEP
from app.connect.kinds import Kind, axial_mate
from app.connect.kinds._probe import ring
from app.connect.geometry import _ray_hit
from app.connect.vec import (add, column, cross, distance, dot, length, matmul,
                             normalise, scale, sub, transpose)
from .city_wheels import oriented_references
from .claw_clips import radial_distances

NECK = 'minifig_neck'
HEAD = 'minifig_neck_socket'
HIP = 'minifig_hip'
WAIST = 'minifig_waist_socket'
PAIRS = {frozenset((NECK, HEAD)): NECK, frozenset((HIP, WAIST)): HIP}
KINDS = frozenset((NECK, HEAD, HIP, WAIST))
GRIP_POSITION_EPSILON = POSITION_STEP
UP = (0., -1., 0.)
DOWN = (0., 1., 0.)
X = (1., 0., 0.)


class Neck(Kind):
    name = NECK
    mates_with = frozenset((HEAD,))

    def mate(self, a, b):
        if a.length <= b.length:
            return axial_mate(a, b, 90, cos_limit=1-1e-8)
        return None


class NeckSocket(Kind):
    name = HEAD


class Hip(Kind):
    name = HIP
    mates_with = frozenset((WAIST,))

    def mate(self, a, b):
        # The paired pegs form one interface, not two independent studs.
        if (a.length <= b.length and a.ref is not None and b.ref is not None
                and dot(a.ref, b.ref) >= 1-1e-8):
            return axial_mate(a, b, 0, cos_limit=1-1e-8)
        return None


class Waist(Kind):
    name = WAIST


def family(description):
    match = search(r'^minifig (torso|hips|leg|hand|head)\b', description.casefold())
    return match[1] if match else None


def source_refs(root, reference, pose=Pose(), inverted=False, stack=()):
    """Walk physical part and subpart references, retaining mirrored geometry."""
    if reference in stack or len(stack) >= 16:
        return
    path = root / 'parts' / reference
    if not path.is_file():
        return
    for name, local, flip in oriented_references(path):
        transformed = pose.compose(local)
        if (root / 'parts' / name).is_file():
            yield from source_refs(root, name, transformed, inverted ^ flip, (*stack, reference))
        else:
            yield PureWindowsPath(name).name, transformed, inverted ^ flip


def circular(pose, radius):
    a, run, b = [column(pose.rotation, i) for i in range(3)]
    if not all(abs(length(v)-radius) < .02 for v in (a,b)) or not length(run):
        return False
    return all(abs(dot(u,v)) < .02 for u,v in ((a,b),(a,run),(b,run)))


def wall(mesh, centre, axis, depth, radius, *, rectangular=False, bearings=None):
    for d in (1., depth/2, depth-1.):
        distances = radial_distances(mesh, add(centre, scale(axis,-d)), ring(axis,16))
        if min(distances) < radius-.25:
            return False
        indices = range(0, 16, 4) if rectangular else range(16)
        required = bearings if bearings is not None else len(indices)
        if sum(abs(distances[i]-radius)<.25 for i in indices) < required:
            return False
    return True


def clear_entry(mesh, centre, axis, depth, radius):
    inward = scale(axis,-1)
    starts = [add(centre,axis)]
    starts.extend(add(starts[0],scale(v,radius-.6)) for v in ring(axis,16))
    return all(min((d for t in mesh.triangles if (d:=_ray_hit(t,p,inward)) is not None),
                   default=inf) >= depth+1-.05 for p in starts)


def connectors(root, service, info, name):
    """Only enable well-constrained official geometry families."""
    group = family(name)
    if group is None:
        return ()
    walker,_ = service.walker()
    walk=walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    mesh=walk.mesh
    refs=list(source_refs(root,info.name))
    result=[]
    if group == 'head':
        for c in info.connectors:
            if c.kind=='anti_stud' and wall(mesh,c.position,c.axis,12,6) and clear_entry(mesh,c.position,c.axis,12,6):
                result.append(make(HEAD,c.position,c.axis,length=12,source='mesh:deep_head_socket'))
    elif group == 'torso':
        # The lower cylindrical band and top cap prove a 12-LDU neck;
        # independently verify the full radial surface at intermediate depths.
        for ref,p,inv in refs:
            if ref!='4-4cyli.dat' or inv or not circular(p,6):
                continue
            run=column(p.rotation,1)
            if distance(run,(0,-4,0))>.01:
                continue
            centre=p.translation
            if (any(r=='4-4disc.dat' and not f and distance(q.translation,add(centre,(0,-12,0)))<.02
                    and circular(q,6) for r,q,f in refs)
                    and all(abs(v-6)<.25 for d in (1,5,10) for v in
                            radial_distances(mesh,add(centre,(0,-d,0)),ring(UP,16)))):
                result.append(make(NECK,centre,UP,length=12,source='mesh:neck_cylinder'))
        # Standard two-peg waist. The central mould split leaves the inner
        # edge open, but opposed front/back walls and the insertion envelope
        # must hold at both peg locations.
        y=info.shape.bounds[1][1]
        centres=[(x,y,0) for x in (-10,10)]
        if all(wall(mesh,c,DOWN,11,6,rectangular=True,bearings=3)
               and clear_entry(mesh,c,DOWN,11,5.5) for c in centres):
            result.append(make(WAIST,(0,y,0),DOWN,ref=X,length=11,source='mesh:paired_waist'))
    elif group == 'hips':
        pegs=[p for ref,p,inv in refs if ref=='hipstud.dat' and not inv
              and all(abs(length(column(p.rotation,i))-1)<.001 for i in range(3))
              and dot(p.direction(UP),UP)> .99999]
        if len(pegs)==2 and distance(pegs[0].translation,pegs[1].translation) == 20:
            a,b=sorted(pegs,key=lambda p:p.translation[0])
            if (distance(sub(b.translation,a.translation),(20,0,0))<.001
                    and dot(a.direction(X),X)<-.99999 and dot(b.direction(X),X)>.99999):
                result.append(make(HIP,scale(add(a.translation,b.translation),.5),UP,
                                   ref=X,length=11,source='hipstud.dat:pair'))
    elif group == 'leg':
        for ref,p,inv in refs:
            if ref=='recte3.dat':
                a,_,b=[column(p.rotation,i) for i in range(3)]
                if (abs(length(a)-6)<.02 and abs(length(b)-6)<.02
                        and abs(p.translation[1]-info.shape.bounds[1][1])<.02
                        and wall(mesh,p.translation,DOWN,4,6,rectangular=True)
                        and clear_entry(mesh,p.translation,DOWN,4,6)):
                    result.append(make('anti_stud',p.translation,DOWN,source='mesh:foot_socket'))
            elif ref=='4-4cylo.dat' and inv and circular(p,6):
                run=column(p.rotation,1)
                if abs(length(run)-4)<.02:
                    axis=scale(normalise(run),-1)
                    if wall(mesh,p.translation,axis,4,6) and clear_entry(mesh,p.translation,axis,4,6):
                        result.append(make('anti_stud',p.translation,axis,source='mesh:leg_back_socket'))
    elif group == 'hand':
        for ref,p,inv in refs:
            if ref!='2-4cylo.dat' or not inv or not circular(p,4):
                continue
            run=column(p.rotation,1)
            span=length(run)
            if not 8<=span<=12:
                continue
            axis=normalise(run); centre=add(p.translation,scale(run,.5))
            directions=ring(axis,16)
            distances=[radial_distances(mesh,add(centre,scale(axis,d)),directions)
                       for d in (-span*.35,0,span*.35)]
            openings=[i for i in range(16) if all(all(ds[(i+j)%16]==inf for j in (-1,0,1))
                      and min(ds)>=3.75 and sum(abs(v-4)<.25 for v in ds)>=8 for ds in distances)]
            if openings:
                opening=normalise(tuple(sum(directions[i][j] for i in openings) for j in range(3)))
                result.append(make('clip',centre,axis,ref=opening,length=span,source='mesh:minifig_grip'))
    return tuple(result)


def frame(axis):
    axis=normalise(axis)
    helper=(1.,0.,0.) if abs(axis[0])<.8 else (0.,1.,0.)
    radial=normalise(cross(axis,helper))
    tangent=cross(axis,radial)
    return tuple(v for row in zip(radial,axis,tangent) for v in row)


def is_grip(c):
    return c.kind == 'clip' and 'mesh:minifig_grip' in c.source


def grip_pair(a,b):
    return ((is_grip(a) and b.kind=='bar') or (is_grip(b) and a.kind=='bar'))


def aligned_rotations(moving, fixed):
    """Align arbitrary clip/bar axes; sample four spins in each direction."""
    from app.connect.vec import rotation_about
    for sign in (-1,1):
        axis=scale(fixed.axis,sign)
        for turn in range(4):
            # Apply local Y quarter turns in the constructed orthonormal frame.
            yield matmul(matmul(frame(axis),rotation_about(DOWN,turn)),transpose(frame(moving.axis)))
