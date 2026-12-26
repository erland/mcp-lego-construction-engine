"""Orientations for shafts and holes that no quarter turn can line up.

An angle connector such as 32015 has an axle hole at 22.5 degrees or more to its
own grid, so a part only fits it turned to the connector's own direction.
"""
import numpy as np

PARALLEL = 1 - 1e-8


def inward(distance, probes, margin=.02):
    """A hair towards the middle from an outermost position along a shaft.

    At odd angles LDraw's rounded coordinates can put an end position just past
    the end of the hole, where it no longer counts as contact.
    """
    middle = (min(probes) + max(probes)) / 2
    return margin if distance < middle else -margin if distance > middle else 0


def tilted_rotations(moving, fixed, orthogonal):
    """Rotations laying moving's axis along fixed's, when no orthogonal one does.

    Both directions along the line are offered, each at the four quarter turns
    that keep a cross-shaped axle and hole aligned.
    """
    source, target = np.asarray(moving.axis, float), np.asarray(fixed.axis, float)
    if any(abs(np.asarray(rotation, float).reshape(3, 3) @ source @ target) >= PARALLEL for rotation in orthogonal):
        return ()
    found = []
    base = _frame(source, moving.ref).T
    for direction in (target, -target):
        frame = _frame(direction, fixed.ref)
        for _ in range(4):
            found.append(tuple(round(float(value), 12) + 0.0 for value in (frame @ base).ravel()))
            frame = frame[:, (0, 2, 1)] * (1, 1, -1)
    return tuple(found)


def _frame(axis, ref):
    """Right-handed columns: the axis, its reference direction and their cross."""
    axis = axis / np.linalg.norm(axis)
    side = np.asarray(ref, float) if ref is not None else np.eye(3)[np.argmin(np.abs(axis))]
    side = side - axis * (side @ axis)
    side = side / np.linalg.norm(side)
    return np.column_stack((axis, side, np.cross(axis, side)))
