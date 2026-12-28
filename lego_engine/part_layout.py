"""Where a part's studs, sockets and other connectors are, in the words of build_step.

Everything is for the part as built with facing=forward, measured from its
origin as [right, up, forward].
"""
from app.connect import Pose
from app.connect.vec import dot

from . import step_placement
from .connector_inspection import profile_identity
from .connector_profiles import underside_stud_socket

MAX_ROWS = 64
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)


def _clean(values):
    return [round(v, 2) + 0.0 for v in values]


def _points(frame, axis):
    names = ('right', 'left'), ('up', 'down'), ('forward', 'back')
    for vector, (positive, negative) in zip(frame.vectors, names):
        along = dot(axis, vector)
        if abs(along) > .999:
            return positive if along > 0 else negative
    return _clean(frame.coordinates(axis))


def layout(mechanics, info):
    valid, _, status = profile_identity(mechanics, info)
    if status == 'unavailable' or status == 'not_identified':
        return {'connector_metadata': status}
    frame = step_placement.DEFAULT_FRAME
    pose = Pose(IDENTITY, (0, 0, 0))

    def cells(under):
        points = step_placement.studs_and_sockets(frame, info, pose, under=under)
        rows = [[*cell, round(frame.coordinates(p)[1], 2) + 0.0]
                for cell, p in zip(step_placement.grid(frame, points), points)]
        return sorted(rows, key=lambda row: (row[1], row[0], row[2]))

    top, under = cells(False), cells(True)
    up = frame.vectors[1]
    others = [{'connector': f'c{i+1}', 'kind': c.kind, 'points': _points(frame, c.axis),
               'position': _clean(frame.coordinates(c.position))}
              for i, c in valid
              if not (c.kind == 'stud' and dot(c.axis, up) > .999)
              and not (underside_stud_socket(c) and dot(c.axis, up) < -.999)]
    result = {'basis': 'facing=forward; [right,up,forward] in LDU from the part origin',
              'connector_metadata': status}
    if info.shape.bounds is not None:
        low, high = info.shape.bounds
        corners = [frame.coordinates((x, y, z)) for x in (low[0], high[0])
                   for y in (low[1], high[1]) for z in (low[2], high[2])]
        result['bounds'] = {'min': _clean(min(c[i] for c in corners) for i in range(3)),
                            'max': _clean(max(c[i] for c in corners) for i in range(3))}
    result.update(
        top_studs=top[:MAX_ROWS], underside_sockets=under[:MAX_ROWS],
        cells='[column, row, height]: column and row as in on.stud and on.own_stud',
        other_connectors=others[:MAX_ROWS],
        truncated=max(len(top), len(under), len(others)) > MAX_ROWS)
    return result
