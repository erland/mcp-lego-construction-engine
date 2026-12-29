"""How far an axle has to reach into a hole, and what stays free beside it.

FormBlocks keeps the whole hole on the axle and counts a hole with any axle in
it as full. Real axles may end inside a hole: two meet in an axle joiner, and
an axle with a stop is short of the last module by the thickness of the stop.
The contact check looks for an axle at the middle of a hole, so a partly
filled hole is described to it as the stretch each axle fills and the rest.
"""
from dataclasses import replace

from app.connect.connector import make
from app.connect.kinds import Freedom
from app.connect.kinds._shaft import placed_on, quarter_off, seat, slide_place
from app.connect.kinds.axle import AXLE_HOLE, AxleKind, parallel
from app.connect.vec import add, dot, scale, sub

# One module less the 2 LDU that a stop takes from an axle.
ENGAGEMENT = 18.0
HOLES = frozenset({AXLE_HOLE, 'pin_hole'})


def engagement(hole_length):
    return min(hole_length, ENGAGEMENT)


def reaches(axle, hole):
    """True when the axle is long enough to hold in the hole at all."""
    return axle.length + .01 >= engagement(hole.length) > 0


class EngagedAxleKind(AxleKind):
    """The pinned axle rule, sliding until only the engagement is left in the hole."""

    def mate(self, a, b, step=0.0):
        need = engagement(b.length)
        if not parallel(a.axis, b.axis) or a.length + .01 < need or step > 0:
            return super().mate(a, b, step)
        half = b.length / 2
        low, high = need - half, max(need - half, a.length - need + half)
        along = placed_on(a, b)
        t = min(max(along, low), high)
        if b.kind == AXLE_HOLE:
            if quarter_off(a.ref, b.ref, a.axis) > self.cross:
                return None
            return seat(a, b, t, Freedom.slide(low - t, high - t))
        return seat(a, b, t, Freedom.hinge(a.axis, -180.0, 180.0))


def probes(axle, hole):
    """Places along the axle to try, measured from its start to the hole's middle.

    First the ones with all of the hole on the axle. A hole longer than the
    engagement is also tried with the axle ending inside it.
    """
    half, full = hole.length / 2, axle.length
    found = [half, full / 2, full - half] if full >= hole.length else [full / 2]
    lead = engagement(hole.length) - half
    if hole.length > ENGAGEMENT:
        for end in (0.0, lead / 2, lead):
            found += [end, full - end]
    else:
        found += [lead, full - lead]
    return tuple(dict.fromkeys(found))


PINS = frozenset({'pin', 'pin_friction'})


def fitted(info, pose, near):
    """The moving part and its neighbours with partly filled holes split up.

    Returns them with two maps from the added connector numbers to the real
    ones: one for the moving part and one per changed neighbour.
    """
    # A pin fills only part of a hole longer than one stud, which leaves the
    # other mouth for a second pin.
    placed = [c for piece in near for c in piece.model_connectors if c.kind == 'axle' or c.kind in PINS]
    moving = [c.placed(pose) for c in info.connectors if c.kind == 'axle']
    held = {}
    if placed and any(c.kind in HOLES for c in info.connectors):
        connectors = list(info.connectors)
        back = pose.inverse()
        for index, connector in enumerate(info.connectors):
            if connector.kind not in HOLES:
                continue
            hole = connector.placed(pose)
            parts = [_stretch(hole, *span) for span in _filled(hole, placed) if _holds(hole, span)]
            if not parts:
                continue
            connectors[index] = parts[0].placed(back)
            for part in parts[1:]:
                held[len(connectors)] = index
                connectors.append(part.placed(back))
            held.setdefault(index, index)
        if held:
            info = replace(info, connectors=tuple(connectors))
    if not placed and not moving:
        return info, near, held, {}
    result, maps = [], {}
    for piece in near:
        connectors, added = list(piece.model_connectors), {}
        for index, hole in enumerate(piece.model_connectors):
            if hole.kind not in HOLES:
                continue
            parts = _split(hole, placed, moving)
            if parts is None:
                continue
            connectors[index] = parts[0]
            for part in parts[1:]:
                added[len(connectors)] = index
                connectors.append(part)
            added.setdefault(index, index)
        if added:
            maps[piece.key] = added
            piece = replace(piece, model_connectors=tuple(connectors))
        result.append(piece)
    return info, result, held, maps


def _split(hole, placed, moving):
    """What a neighbour's hole looks like to the part being placed, or None to keep it."""
    spans = _filled(hole, placed)
    if any(not _partial(hole, span) and span[1] - span[0] > 0 for span in spans):
        return None
    half = hole.length / 2
    low, high = -half, half
    for start, stop in spans:
        # Keep the longer of what the axle leaves on either side of itself.
        if start + half >= half - stop:
            high = min(high, start)
        else:
            low = max(low, stop)
    taken = [_stretch(hole, *span) for span in spans if _partial(hole, span)]
    free = []
    if high - low >= engagement(hole.length) - .001:
        rest = _stretch(hole, low, high) if spans else hole
        # A new axle that only reaches into the hole fills that stretch of it.
        entering = [span for span in _filled(rest, moving) if _holds(rest, span, hole.length)]
        free = [_stretch(rest, *entering[0]) if entering else rest]
        if not spans and not entering:
            return None
    parts = taken + free
    return parts or None


def _partial(hole, span):
    return .001 < span[1] - span[0] < hole.length - .001


def _holds(hole, span, length=None):
    """True when an axle ends inside the hole but far enough in to hold."""
    return _partial(hole, span) and span[1] - span[0] >= engagement(length or hole.length) - .001


def _filled(hole, axles):
    """The stretches of the hole, measured from its middle, that axles are in."""
    half, spans = hole.length / 2, []
    for axle in axles:
        if axle.kind in PINS and hole.length <= MODULE + .01:
            continue
        if not parallel(axle.axis, hole.axis):
            continue
        offset = sub(hole.position, axle.position)
        across = sub(offset, scale(axle.axis, dot(offset, axle.axis)))
        if dot(across, across) > .25:
            continue
        ends = sorted(dot(sub(add(axle.position, scale(axle.axis, t)), hole.position), hole.axis)
                      for t in (0.0, axle.length))
        start, stop = max(ends[0], -half), min(ends[1], half)
        if stop > start:
            spans.append((start, stop))
    return spans


def _stretch(hole, low, high):
    return make(hole.kind, add(hole.position, scale(hole.axis, (low + high) / 2)), hole.axis,
                ref=hole.ref, length=high - low, source=hole.source)


# One stud along a shaft.
MODULE = 20.0


def stations(shaft, part, neighbours):
    """Places along a long shaft besides its ends and middle.

    Every stud counted from either end, and against whatever already sits on
    the shaft. Measured from the shaft's start to the middle of the part.
    """
    half, full = part.length / 2, shaft.length
    last = full - half
    found = []
    step = half
    while step <= last + .001:
        found += [step, full - step]
        step += MODULE
    for other in neighbours:
        if other.length <= 0 or not parallel(shaft.axis, other.axis):
            continue
        offset = sub(other.position, shaft.position)
        along = dot(offset, shaft.axis)
        across = sub(offset, scale(shaft.axis, along))
        if dot(across, across) <= .25:
            reach = other.length / 2 + half
            found += [along - reach, along + reach]
    return tuple(dict.fromkeys(round(d, 4) for d in found if -.001 <= d <= full + .001))


def asked_distances(start, step, wanted):
    """How far along a shaft each requested position lies.

    start is the part's position at the shaft's end and step the unit
    direction it slides. A wanted position may leave coordinates open (None).
    """
    found = []
    for position in wanted:
        known = [i for i in range(3) if position[i] is not None and abs(step[i]) > .5]
        if known:
            i = max(known, key=lambda i: abs(step[i]))
            found.append((position[i] - start[i]) / step[i])
    return tuple(dict.fromkeys(round(d, 4) for d in found))
