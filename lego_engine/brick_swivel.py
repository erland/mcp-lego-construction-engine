"""The 1x4 swivel hinge brick, whose halves FormBlocks does not describe.

3830 and 3831 share their origin: an upright pin of the top half turns in
the base. No complete shortcut records it, so the two source files are named.
"""
from dataclasses import replace

from app.connect.connector import make

from .connector_family import Family

SOURCE = 'brick_swivel'
HALVES = {'3830.dat': ('hinge_swivel_top', (1, 0, 0)),
          '3831.dat': ('hinge_swivel_base', (-1, 0, 0))}
PIVOT = (0, 8, 0)


def augment(info):
    if info.name not in HALVES:
        return info
    kind, ref = HALVES[info.name]
    pivot = make(kind, PIVOT, (0, 1, 0), ref=ref, source=SOURCE)
    return replace(info, connectors=(*info.connectors, pivot))


def mismatched(a, b):
    """This brick pivot does not fit the thinner swivel plates."""
    return (a.source == SOURCE) != (b.source == SOURCE)


FAMILY = Family(augment, pairs=(('hinge_swivel_base', 'hinge_swivel_top'),), vetoes=mismatched)
