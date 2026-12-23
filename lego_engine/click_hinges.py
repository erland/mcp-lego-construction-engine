"""Generate discrete click-hinge poses from LDraw tooth primitives."""
from functools import lru_cache

from app.connect import Pose
from app.connect.connector import make
from app.connect.held import turning
from app.connect.kinds.hinge import DATA, opening
from app.connect.vec import apply, cross, matmul, scale, sub, transpose
from app.connect.walk import read_file, short_name

SINGLE, DOUBLE = DATA['families']['click']
CLICK_KINDS = frozenset({SINGLE, DOUBLE})
# Arm sockets model their detents on the side walls instead of as finger
# primitives. They click in the same positions as these finger-modelled halves.
ARM_VARIANTS = {'clh5.dat': 'clh4.dat', 'clh14.dat': 'clh10.dat'}


@lru_cache(maxsize=32)
def click_angles(root, source):
    """Read the actual teeth on the double half; missing teeth give no angle."""
    source = ARM_VARIANTS.get(source, source)
    half = DATA['halves'].get(source)
    if half is None or half['kind'] != DOUBLE:
        return ()
    primitive = root / 'p' / source
    if not primitive.is_file():
        return ()
    axis = tuple(half['axis'])
    reference = make(DOUBLE, (0, 0, 0), axis, ref=tuple(half['ref']))
    angles = set()
    for name, pose in read_file(source, primitive).refs:
        if short_name(name) != 'clh-finger.dat':
            continue
        # The tooth tip of clh-finger.dat points down primitive Y.
        tooth = make(DOUBLE, (0, 0, 0), axis, ref=pose.direction((0, -1, 0)))
        angle = opening(reference, tooth)
        if angle is not None:
            angles.add(round(angle, 1))
    return tuple(sorted(angles))


def is_click_pair(a, b):
    return (a.kind in CLICK_KINDS and b.kind in CLICK_KINDS and a.kind != b.kind
            and a.ref is not None and b.ref is not None)


def frame(axis, ref):
    across = cross(axis, ref)
    return tuple(value for row in zip(axis, ref, across) for value in row)


def proposals(root, moving, fixed):
    """Align the pivot and try the tooth angles in both mounting orientations."""
    if not is_click_pair(moving, fixed):
        return
    double = moving if moving.kind == DOUBLE else fixed
    source = frame(moving.axis, moving.ref)
    for sign in (1, -1):
        aligned = matmul(frame(scale(fixed.axis, sign), fixed.ref), transpose(source))
        for angle in click_angles(root, double.source):
            for signed in (angle, -angle):
                turn = matmul(turning(fixed.axis, signed), aligned)
                rotation = tuple(round(v, 12) + 0.0 for v in turn)
                yield Pose(rotation, sub(fixed.position, apply(rotation, moving.position)))


def seated_angle(root, a, b):
    """Confirm the native mating pair is in a tooth position of its own geometry."""
    if not is_click_pair(a, b):
        return None
    double = a if a.kind == DOUBLE else b
    observed = opening(a, b)
    if observed is not None:
        return next((angle for angle in click_angles(root, double.source) if abs(angle - observed) < 0.1), None)
    return None
