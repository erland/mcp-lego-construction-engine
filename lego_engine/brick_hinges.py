"""Hinge brick tops that FormBlocks records no pivot for.

The 2 x 2 top 6134 is drawn from the same body as the 1 x 2 top 3938, with the
same two pins, so it turns on the same base 3937.
"""
from dataclasses import replace

from app.connect.connector import make

from .connector_family import Family

# Parts drawing s/3938s01.dat, besides 3938 itself.
TOPS = frozenset({'6134.dat'})


def augment(info):
    if info.name not in TOPS:
        return info
    pivot = make('hinge_brick_top', (0, 10, 0), (1, 0, 0), ref=(0, -1, 0), source='hinge_body')
    return replace(info, connectors=(*info.connectors, pivot))


FAMILY = Family(augment)
