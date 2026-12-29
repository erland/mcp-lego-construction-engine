"""Balls and ball sockets FormBlocks does not describe.

A ball is read from its sphere: LDraw draws the larger joint balls with sphere
primitives of radii used for nothing else. Sockets have no common primitive,
and each mould draws its cup its own way, so their centres are recorded here
per LDraw file, read from that file's vertices or from the official assembly
that puts a ball in it.
"""
from math import dist, isclose
import re

from app.connect.connector import make
from app.connect.kinds.ball import BALL, SOCKET

from .city_wheels import oriented_references

# Radius 8 towballs are found by FormBlocks. Radius 12.8 is the larger joint,
# also drawn as a half sphere. The castor balls are whole spheres: a half one of
# that size is a dome.
JOINT_RADIUS = 12.8
CASTOR_RADII = (22.5, 24.0)
SPHERE = re.compile(r'(?:48/)?([48])-8sphe\.dat')

# Balls drawn without sphere primitives. The C-shaped pivot frame 92910 carries
# a round body about its origin, which sits in receptacle 92911.
# The CV joint driver 32494 does have a sphere, of a size used for domes too.
BALL_PARTS = {'92910.dat': 22.5, '32494.dat': 6}

# file: (ball radius, socket axis towards the opening, centres)
SOCKETS = {
    # Both ends of Technic links: one eye each.
    's/32005s01.dat': (8, (0, 1, 0), ((0, 0, 0),)),
    's/2739as01.dat': (8, (0, 1, 0), ((0, 0, 0),)),
    # The rounded end of suspension arm 57515, opening downwards.
    's/57515s01.dat': (8, (0, 1, 0), ((0, 0, -20),)),
    # Brick 2 x 2 with a socket on one side, types 1 to 4.
    '57910.dat': (JOINT_RADIUS, (1, 0, 0), ((40, 10, 0),)),
    '62712.dat': (JOINT_RADIUS, (1, 0, 0), ((40, 10, 0),)),
    '67696.dat': (JOINT_RADIUS, (1, 0, 0), ((40, 10, 0),)),
    '92013.dat': (JOINT_RADIUS, (1, 0, 0), ((40, 10, 0),)),
    '32172.dat': (JOINT_RADIUS, (0, 0, -1), ((0, 0, 0),)),
    # The engine piston holds the connecting rod's ball from below.
    '2851.dat': (8, (0, 1, 0), ((0, 0, 0),)),
    # The female half of the CV joint, about the driver's ball.
    '92906.dat': (6, (0, 0, 1), ((0, 0, 0),)),
    # Ball castors, placed as in assemblies 92911c01 and 39370c01.
    '92911.dat': (22.5, (0, 0, -1), ((0, 0, 0),)),
    '39370.dat': (24, (0, 1, 0), ((0, 46, 0),)),
}


def balls(path):
    found = []
    for name, pose, _ in oriented_references(path):
        match = SPHERE.fullmatch(name)
        if match is None:
            continue
        radii = [sum(pose.rotation[3 * row + column]**2 for row in range(3))**.5 for column in range(3)]
        radius = radii[0]
        allowed = (JOINT_RADIUS,) + (CASTOR_RADII if match[1] == '8' else ())
        if (not all(isclose(other, radius, abs_tol=.05) for other in radii)
                or not any(isclose(radius, size, abs_tol=.05) for size in allowed)
                or any(dist(pose.translation, other.position) < .5 for other in found)):
            continue
        found.append(make(BALL, pose.translation, (0, 1, 0), length=radius, source=name))
    if path.name in BALL_PARTS:
        found.append(make(BALL, (0, 0, 0), (0, 1, 0), length=BALL_PARTS[path.name], source=path.name))
    return tuple(found)


def sockets(path):
    """Sockets of a part file, its own or those of the subfiles it is drawn with."""
    own = [(path.name, None)]
    own += [(name, pose) for name, pose, _ in oriented_references(path) if name in SOCKETS]
    found = []
    for name, pose in own:
        if name not in SOCKETS:
            continue
        radius, axis, centres = SOCKETS[name]
        for centre in centres:
            position = centre if pose is None else pose.point(centre)
            direction = axis if pose is None else tuple(
                sum(pose.rotation[3 * row + i] * axis[i] for i in range(3)) for row in range(3))
            if not any(dist(position, other.position) < .5 for other in found):
                found.append(make(SOCKET, position, direction, length=radius, source=name))
    return tuple(found)


def is_link(path):
    return any(name in ('s/32005s01.dat', 's/2739as01.dat') for name, _, _ in oriented_references(path))
