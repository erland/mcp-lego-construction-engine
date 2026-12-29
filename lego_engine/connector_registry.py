"""The source-recorded connector families and the hooks the engine calls on them.

To add a family, write a module with a ``FAMILY`` value and list it here; the
connector profiles, placement search, contact check and collision check follow.
The order is the order parts are augmented in.
"""
from . import brick_hinges, brick_swivel, differentials, driving_rings, engine_cylinders, figure_seats, flower_seats, pin_hinges
from .connector_family import aligned_pose, grips_explain_overlap

FAMILIES = tuple(module.FAMILY for module in (
    brick_swivel, pin_hinges, flower_seats, figure_seats, engine_cylinders,
    differentials, driving_rings,
    brick_hinges))
PAIRS = tuple(pair for family in FAMILIES for pair in family.pairs)
MOUNT_KINDS = frozenset().union(*(family.mounts for family in FAMILIES))
_ALIGNED = frozenset(frozenset(pair) for family in FAMILIES if family.aligns for pair in family.pairs)


def augment(info):
    for family in FAMILIES:
        info = family.augment(info)
    return info


def proposals(moving, fixed):
    """Poses only a family knows how to orient."""
    if frozenset({moving.kind, fixed.kind}) in _ALIGNED:
        yield aligned_pose(moving, fixed)


def vetoes(moving, anchor):
    return any(family.vetoes(moving, anchor) for family in FAMILIES if family.vetoes)


def grip_refinement(mechanics, a, a_pose, b, b_pose, tolerance):
    """Name the family whose grips explain this overlap, or None."""
    for family in FAMILIES:
        if family.grips and grips_explain_overlap(mechanics, a, a_pose, b, b_pose, family.grips, tolerance):
            return family.refinement
    return None
