"""3.2 mm bar sockets: blind ones from inverted LDraw cylinders, and hollow studs
whose bore runs right through the part, where a bar passes at any depth."""
from dataclasses import replace
from math import isclose

from app.connect import Pose
from app.connect.connector import make, merge
from app.connect.geometry import _ray_hit
from app.connect.kinds import Freedom, Kind, Mate, parallel
from app.connect.kinds._probe import ring
from app.connect.vec import add, column, distance, dot, length, normalise, scale, sub

from .city_wheels import oriented_references
from .claw_clips import radial_distances, RADIUS, TOLERANCE

SOCKET = 'bar_socket'
THROUGH = 'through:'
HOLLOW_STUDS = frozenset({'stud2.dat', 'stud2a.dat'})
STUD_HEIGHT = 4.0


class BarSocket(Kind):
    name = SOCKET
    mates_with = frozenset({'bar'})

    def mate(self, socket, bar):
        if socket.source.startswith(THROUGH):
            return _slide(socket, bar)
        depth = socket.length
        if not 0 < depth <= bar.length:
            return None
        alignment = dot(socket.axis, bar.axis)
        if alignment >= 1 - 1e-8:
            at = depth / 2
            mouth = add(bar.position, scale(bar.axis, depth))
        elif alignment <= -1 + 1e-8:
            at = bar.length - depth / 2
            mouth = add(bar.position, scale(bar.axis, bar.length - depth))
        else:
            return None
        return Mate(Pose(translation=sub(mouth, socket.position)),
                    distance(mouth, socket.position), Freedom.spin(0),
                    at=at, span=depth / 2)


def _slide(socket, bar):
    """The whole bore sits on the bar, as near as possible to where it is."""
    half = socket.length / 2
    if not parallel(socket.axis, bar.axis) or not 0 < socket.length <= bar.length + .01:
        return None
    centre = sub(socket.position, scale(socket.axis, half))
    t = min(max(dot(sub(centre, bar.position), bar.axis), half), max(half, bar.length - half))
    move = sub(add(bar.position, scale(bar.axis, t)), centre)
    return Mate(Pose(translation=move), length(move), Freedom.hinge(bar.axis, -180.0, 180.0), t, half)


def through_studs(service, info):
    """A socket in every hollow stud that nothing closes anywhere behind it."""
    studs = [c for c in info.connectors if c.kind == 'stud' and c.source in HOLLOW_STUDS]
    if not studs:
        return info
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return info
    found = []
    for stud in studs:
        mouth = add(stud.position, scale(stud.axis, STUD_HEIGHT))
        start, inward = add(mouth, stud.axis), scale(stud.axis, -1)
        probes = [start] + [add(start, scale(v, RADIUS * 0.75)) for v in ring(stud.axis, 16)]
        if all(_ray_hit(tri, origin, inward) is None for origin in probes for tri in walk.mesh.triangles):
            found.append(make(SOCKET, mouth, stud.axis, length=STUD_HEIGHT, source=THROUGH + stud.source))
    return replace(info, connectors=tuple(merge((*info.connectors, *found)))) if found else info


def connectors(path, service, info):
    # A closed cylinder's cap is at local y=0, its open mouth at y=1.
    # Require inverted winding, circular radius and orthogonal basis.
    refs = [(name, pose) for name, pose, inverted in oriented_references(path)
            if inverted and name in {'4-4cylc.dat', '48/4-4cylc.dat'}]
    if not refs:
        return
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return
    mesh = walk.mesh
    for name, pose in refs:
        a, run, b = (column(pose.rotation, i) for i in range(3))
        depth = length(run)
        if (depth < 4 or any(not isclose(length(v), RADIUS, abs_tol=0.01) for v in (a, b))
                or any(abs(dot(u, v)) > 1e-5 for u, v in ((a, run), (b, run), (a, b)))):
            continue
        axis = normalise(run)
        mouth = add(pose.translation, run)
        directions = ring(axis, 16)
        # Full cylindrical bearing at three depths, not a clip or a solid pin.
        if not all(abs(d - RADIUS) <= TOLERANCE
                   for fraction in (0.1, 0.5, 0.9)
                   for d in radial_distances(mesh, add(mouth, scale(run, -fraction)), directions)):
            continue
        # The mouth must admit the bar and the interior must end at the cap.
        # Probe both centre and a ring inside the nominal radius.
        inward = scale(axis, -1)
        if not all(isclose(min((d for tri in mesh.triangles
                                if (d := _ray_hit(tri, origin, inward)) is not None),
                               default=float('inf')), depth + 1, abs_tol=0.15)
                   for origin in [add(mouth, axis)] +
                   [add(add(mouth, axis), scale(v, RADIUS * 0.75)) for v in directions]):
            continue
        yield make(SOCKET, mouth, axis, length=depth, source='cavity:' + name)
