"""Recognize inline 3.2 mm clip jaws and interrupted bar shafts.

Only called for Bar parts described as having clips. Native FormBlocks
connectors take precedence. The same geometry checks apply to every variant.
"""
from collections import defaultdict
from math import inf
from pathlib import PureWindowsPath

from app.connect.connector import make
from app.connect.geometry import _ray_hit
from app.connect.kinds._probe import ring
from app.connect.kinds.clip import DATA, BarKind
from app.connect.vec import Pose, add, column, dot, length, normalise, scale

BAR = DATA['bar']
RADIUS = BAR['radius']
WIDTH = 8.0
TOLERANCE = 0.3  # polygonal circular wall (4 LDU nominal radius)
AXES = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
DIRECTIONS = 16


def radial_distances(mesh, centre, directions):
    return [min((d for tri in mesh.triangles
                 if (d := _ray_hit(tri, centre, direction)) is not None),
                default=inf) for direction in directions]


def jaw_candidates(mesh):
    # A standard 8 LDU wide extruded jaw has diametrically opposed
    # vertices on both end planes. Find centres from those actual vertices.
    points = {tuple(round(t[i + j], 2) for j in range(3))
              for t in mesh.triangles for i in (0, 3, 6)}
    for k, axis in enumerate(AXES):
        transverse = [j for j in range(3) if j != k]
        sections = defaultdict(set)
        for p in points:
            other = list(p)
            other[k] += WIDTH
            if tuple(other) in points:
                sections[p[k]].add(tuple(p[j] for j in transverse))
        for low, section in sections.items():
            centres = set()
            for u, v in section:
                for du, dv in ((2 * RADIUS, 0), (0, 2 * RADIUS)):
                    if (u + du, v + dv) in section:
                        centres.add((u + du / 2, v + dv / 2))
            for u, v in sorted(centres):
                xyz = [0., 0., 0.]
                xyz[k] = low + WIDTH / 2
                xyz[transverse[0]], xyz[transverse[1]] = u, v
                yield tuple(xyz), axis


def inline_clips(mesh):
    for centre, axis in jaw_candidates(mesh):
        directions = ring(axis, DIRECTIONS)
        openings = None
        # The bore and open throat must persist across the full clip width.
        for along in (-3., 0., 3.):
            distances = radial_distances(mesh, add(centre, scale(axis, along)), directions)
            contacts = {i for i, d in enumerate(distances) if abs(d - RADIUS) <= TOLERANCE}
            if min(distances) < RADIUS - TOLERANCE or len(contacts) < 8:
                break
            # A clip needs an opening, plus opposed bearing walls on either
            # side of it. Do not treat a closed bore or a single edge as a jaw.
            available = {i for i in range(0, DIRECTIONS, 4)
                         if all(distances[(i + j) % DIRECTIONS] == inf for j in (-1, 0, 1))
                         and (i + 4) % DIRECTIONS in contacts
                         and (i - 4) % DIRECTIONS in contacts}
            openings = available if openings is None else openings & available
            if not openings:
                break
        else:
            if len(openings) == 1:
                yield make('clip', centre, axis, ref=directions[next(iter(openings))],
                           length=WIDTH, source='mesh:inline_clip')


def partial_cylinders(walker, reference, pose=Pose()):
    data = walker.source.get(reference)
    if data is None:
        return
    for name, local in data.refs:
        transform = pose.compose(local)
        if PureWindowsPath(name).name.casefold() == '3-4cyli.dat':
            a, run, b = (column(transform.rotation, i) for i in range(3))
            if (abs(length(a) - RADIUS) <= BAR['radius_tolerance']
                    and abs(length(b) - RADIUS) <= BAR['radius_tolerance']
                    and length(run) >= BAR['least_free']
                    and all(abs(dot(u, v)) < 1e-5 for u, v in ((a, b), (a, run), (b, run)))):
                yield transform.translation, normalise(run), length(run)
        else:
            yield from partial_cylinders(walker, name, transform)


def interrupted_bars(mesh, walker, name):
    kind = BarKind()
    for origin, axis, size in partial_cylinders(walker, name):
        directions = ring(axis, DIRECTIONS)
        # Keep only continuous intact 3.2 mm exterior circumference; the
        # interrupted/hollow sections are not declared grippable.
        run = []
        step = BAR['sample_step']
        for i in range(int(size / step) + 1):
            t = (i + 0.5) * step
            if t + step / 2 <= size and all(abs(d - RADIUS) <= TOLERANCE
                    for d in radial_distances(mesh, add(origin, scale(axis, t)), directions)):
                run.append(t)
                continue
            if len(run) * step >= BAR['least_free']:
                # Reuse FormBlocks' bar clearance probe for the intact span.
                yield from kind._free(mesh, origin, axis, run[0] - step / 2, run[-1] + step / 2)
            run = []


def connectors(service, info):
    walker, _ = service.walker()
    walk = walker.walk(info.name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    result = []
    if not any(c.kind == 'clip' for c in info.connectors):
        result.extend(inline_clips(walk.mesh))
    if not any(c.kind == 'bar' for c in info.connectors):
        result.extend(interrupted_bars(walk.mesh, walker, info.name))
    return tuple(result)
