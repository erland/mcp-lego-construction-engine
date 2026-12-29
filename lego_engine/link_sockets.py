"""Tow ball sockets at the ends of Technic links, which FormBlocks does not describe.

LDraw draws each socket of these links with one of two shared subfiles: an eye
with a bore of radius 8 about its own Y axis. A part that references one holds
a ball there.
"""
from app.connect.connector import make
from app.connect.kinds.ball import SOCKET

from .city_wheels import oriented_references

SOCKET_FILES = frozenset({'s/32005s01.dat', 's/2739as01.dat'})
BALL_RADIUS = 8


def sockets(path):
    return tuple(make(SOCKET, pose.translation, pose.rotation[1::3], length=BALL_RADIUS, source=name)
                 for name, pose, _ in oriented_references(path) if name in SOCKET_FILES)
