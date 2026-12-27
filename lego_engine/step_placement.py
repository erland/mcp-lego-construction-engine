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


def top_studs(frame, info, pose):
    """World positions of the studs of a mounted part that point up."""
    up = frame.vectors[1]
    placed = (c.placed(pose) for c in info.connectors if c.kind == 'stud')
    return [c.position for c in placed if dot(c.axis, up) > .999]


def _own_socket(frame, info, rotation, wanted):
    """Where the moving part's chosen underside socket is from its origin, once turned."""
    up = frame.vectors[1]
    offsets = [apply(rotation, c.position) for c in info.connectors
               if underside_stud_socket(c) and dot(apply(rotation, c.axis), up) < -.999]
    if not offsets:
        raise ValueError('The part has no underside socket to set on a stud; give a position instead')
    local = [frame.coordinates(add(frame.origin_ldu, p)) for p in offsets]
    # The rear-most, then left-most socket is own_stud [0, 0].
    corner = min(range(len(local)), key=lambda i: (round(local[i][2], 2), round(local[i][0], 2)))
    matches = [i for i, p in enumerate(local)
               if abs((p[0] - local[corner][0]) / STUD_PITCH - wanted[0]) < .01
               and abs((p[2] - local[corner][2]) / STUD_PITCH - wanted[1]) < .01]
    if not matches:
        raise ValueError(f'The part has no underside socket at own_stud {list(wanted)}')
    return offsets[min(matches, key=lambda i: local[i][1])]


def on_stud(frame, anchor_info, anchor_pose, moving_info, rotation, stud, own_stud):
    """The pose that seats the moving part on a stud of the anchor."""
    studs = top_studs(frame, anchor_info, anchor_pose)
    if not studs:
        raise ValueError('The part to build on has no studs pointing up')
    matches = [studs[i] for i, cell in enumerate(grid(frame, studs))
               if abs(cell[0] - stud[0]) < .01 and abs(cell[1] - stud[1]) < .01]
    if not matches:
        cells = sorted(set(grid(frame, studs)), key=lambda c: (c[1], c[0]))
        shown = ', '.join(f'[{c:g}, {r:g}]' for c, r in cells[:24])
        raise ValueError(f'No stud at {list(stud)}; [column, row] of its studs: {shown}'
                         + (' and more' if len(cells) > 24 else ''))
    target = max(matches, key=lambda p: frame.coordinates(p)[1])
    position = sub(target, _own_socket(frame, moving_info, rotation, own_stud))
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
