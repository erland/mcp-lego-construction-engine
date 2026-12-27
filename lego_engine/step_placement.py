"""Exact poses from a stud to build on, a facing and rotational repeats.

Nothing here decides what is allowed: it only turns intent into a pose, which
the ordinary build step then checks.
"""
from app.connect import Pose
from app.connect.vec import add, apply, dot, sub

from .connector_profiles import underside_stud_socket
from .mechanics import ROTATIONS
from .model_frame import ModelFrame

# LDraw's own directions, used until the model has a reference frame: -Z is the front.
DEFAULT_FRAME = ModelFrame(forward='-z', up='-y', right='+x')
STUD_PITCH = 20
FRONT = (0, 0, -1)  # A part's front in its own coordinates, such as the low side of a slope.


def frame_of(model):
    return model.reference_frame or DEFAULT_FRAME


def facing_rotation(frame, facing):
    """The upright orientation that turns a part's front the given way."""
    right, _, forward = frame.vectors
    wanted = {'forward': forward, 'back': tuple(-v for v in forward),
              'right': right, 'left': tuple(-v for v in right)}[facing]
    for turn in ROTATIONS:
        rotation = frame.ldraw_pose().compose(Pose(turn)).rotation
        if dot(apply(rotation, FRONT), wanted) > .999:
            return tuple(round(v, 9) + 0.0 for v in rotation)
    raise ValueError('No upright orientation faces that way')


def grid(frame, positions):
    """[column, row] of each position: studs to the right of and in front of the first."""
    local = [frame.coordinates(p) for p in positions]
    if not local:
        return []
    left, rear = min(p[0] for p in local), min(p[2] for p in local)
    return [(round((p[0] - left) / STUD_PITCH, 2), round((p[2] - rear) / STUD_PITCH, 2)) for p in local]


def studs_and_sockets(frame, info, pose, *, under=False):
    """World positions of a placed part's upward studs, or of its downward sockets."""
    up = frame.vectors[1]
    wanted = -1 if under else 1
    placed = (c.placed(pose) for c in info.connectors
              if (underside_stud_socket(c) if under else c.kind == 'stud'))
    return [c.position for c in placed if dot(c.axis, up) * wanted > .999]


def _own_seat(frame, info, rotation, wanted, under):
    """Where the moving part's chosen seat is from its origin, once turned.

    Built on top, a part sits on its underside sockets; hung under, on its studs.
    """
    offsets = studs_and_sockets(frame, info, Pose(rotation, (0, 0, 0)), under=not under)
    kind = 'stud on top' if under else 'underside socket'
    if not offsets:
        raise ValueError(f'The part has no {kind} to build with here; give a position instead')
    local = [frame.coordinates(add(frame.origin_ldu, p)) for p in offsets]
    # The rear-most, then left-most one is own_stud [0, 0].
    corner = min(range(len(local)), key=lambda i: (round(local[i][2], 2), round(local[i][0], 2)))
    matches = [i for i, p in enumerate(local)
               if abs((p[0] - local[corner][0]) / STUD_PITCH - wanted[0]) < .01
               and abs((p[2] - local[corner][2]) / STUD_PITCH - wanted[1]) < .01]
    if not matches:
        raise ValueError(f'The part has no {kind} at own_stud {list(wanted)}')
    return offsets[min(matches, key=lambda i: local[i][1])]


def on_stud(frame, anchor_info, anchor_pose, moving_info, rotation, stud, own_stud, *, under=False):
    """The pose that seats the moving part on a stud of the anchor, or hangs it under."""
    points = studs_and_sockets(frame, anchor_info, anchor_pose, under=under)
    kind = 'underside sockets' if under else 'studs pointing up'
    if not points:
        raise ValueError(f'The part to build on has no {kind}')
    matches = [points[i] for i, cell in enumerate(grid(frame, points))
               if abs(cell[0] - stud[0]) < .01 and abs(cell[1] - stud[1]) < .01]
    if not matches:
        cells = sorted(set(grid(frame, points)), key=lambda c: (c[1], c[0]))
        shown = ', '.join(f'[{c:g}, {r:g}]' for c, r in cells[:24])
        raise ValueError(f'No stud at {list(stud)}; [column, row] of its {kind}: {shown}'
                         + (' and more' if len(cells) > 24 else ''))
    # The outermost of those that share a cell: the highest on top, the lowest under.
    target = (min if under else max)(matches, key=lambda p: frame.coordinates(p)[1])
    position = sub(target, _own_seat(frame, moving_info, rotation, own_stud, under))
    return Pose.from_ldraw([round(v, 6) + 0.0 for v in position], rotation)


def turned_about_up(frame, center, quarter_turns, pose):
    """The pose turned about the vertical through center, given as [right, forward]."""
    reference = frame.ldraw_pose()
    point = (center[0], 0, -center[1])  # The frame's own LDraw coordinates: Z points back.
    turn = ROTATIONS[quarter_turns % 4]
    about = Pose(turn, sub(point, apply(turn, point)))
    turned = reference.compose(about).compose(reference.inverse()).compose(pose)
    return Pose.from_ldraw([round(v, 6) + 0.0 for v in turned.translation],
                           [round(v, 9) + 0.0 for v in turned.rotation])
