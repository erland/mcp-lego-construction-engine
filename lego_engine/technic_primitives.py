"""Axle holes and pins drawn with LDraw primitives that FormBlocks does not read.

FormBlocks knows a Technic hole or pin by one primitive for the whole of it.
Some parts instead build a hole from four quarter teeth or from the perimeter of
a reduced hole, and the type 2 pins are drawn free hand between two end collars.
"""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from app.connect.connector import make

QUARTER_TEETH = frozenset({'axlehol6.dat', 'axl3hol6.dat'})
# The perimeter of a reduced or rounded hole, as under the round 2x2 plate.
# The plain one, axlehol8, also draws axles.
HOLE_PERIMETERS = frozenset({'axl2hol8.dat', 'axl3hol8.dat', 'axl5hol8.dat'})
END_COLLARS = 'connectcollar'
STOP_COLLAR = '3-16cylo.dat'
FRICTION_RIB = 'confricrib'
SOURCE = 'technic'
# Pin halves drawn without any pin primitive or end collar: tip, inward axis, length.
RECORDED_PINS = {
    '61184.dat': (((-20, 0, 0), (1, 0, 0), 20),),
}

# Gear hubs whose holes are drawn face by face: kind, centre, axis, length.
_FOUR_PIN_HOLES = tuple(('pin_hole', (x, y, 0), (0, 0, 1), 20) for x in (-10, 10) for y in (-10, 10))
RECORDED_HOLES = {
    '3648a.dat': tuple(('axle_hole', (x, 0, 0), (0, 0, 1), 20) for x in (-16, 0, 16)) + _FOUR_PIN_HOLES,
    '3648b.dat': (('axle_hole', (0, 0, 0), (0, 0, 1), 20),) + _FOUR_PIN_HOLES,
    # A clutch turns freely on its axle, as a round hole does.
    '6542a.dat': (('pin_hole', (0, 0, 0), (0, 0, 1), 20),),
}


@lru_cache(maxsize=4096)
def _references(path):
    """(name, 3x3 rows, origin) of every file a file places."""
    rows = []
    for line in Path(path).read_text(encoding='utf-8', errors='ignore').splitlines():
        fields = line.split()
        if len(fields) >= 15 and fields[0] == '1':
            v = [float(x) for x in fields[2:14]]
            rows.append((' '.join(fields[14:]).lower().replace('\\', '/'),
                         (v[3:6], v[6:9], v[9:12]), v[0:3]))
    return tuple(rows)


def _point(matrix, origin, vector):
    return tuple(sum(matrix[r][c] * vector[c] for c in range(3)) + origin[r] for r in range(3))


def _placed(root, path, matrix, origin, depth=0):
    """Primitives as the part places them, looking through subparts and other parts."""
    for name, m, o in _references(path):
        combined = tuple(tuple(sum(matrix[r][k] * m[k][c] for k in range(3)) for c in range(3)) for r in range(3))
        at = _point(matrix, origin, o)
        sub = root / 'parts' / name
        if depth < 6 and sub.is_file():
            yield from _placed(root, sub, combined, at, depth + 1)
        else:
            yield name, combined, at


def _unit(vector):
    length = sum(v * v for v in vector) ** .5
    return tuple(round(v / length, 6) + 0.0 for v in vector), length


def _line(point, axis):
    """A key for the infinite line through a point, whichever way it is walked."""
    if next(v for v in axis if abs(v) > 1e-3) < 0:
        axis = tuple(-v for v in axis)
    along = sum(p * a for p, a in zip(point, axis))
    return tuple(round(a, 3) for a in axis), tuple(round(p - along * a) for p, a in zip(point, axis))


def _along(point, axis):
    return sum(p * a for p, a in zip(point, axis))


def _axle_holes(found, connectors):
    teeth, segments = {}, {}
    for name, matrix, origin in found:
        if name not in QUARTER_TEETH and name not in HOLE_PERIMETERS:
            continue
        axis, length = _unit([matrix[r][1] for r in range(3)])
        ref, _ = _unit([matrix[r][0] for r in range(3)])
        key = _line(origin, axis)
        ends = sorted((_along(origin, key[0]), _along(origin, key[0]) + length * _along(axis, key[0])))
        if name in QUARTER_TEETH:
            teeth.setdefault((key, round(ends[0]), round(ends[1])), []).append(ref)
        else:
            segments.setdefault(key, []).append((*ends, ref))
    for (key, low, high), refs in teeth.items():
        if len(set(refs)) >= 2:  # Teeth facing different ways around one centre.
            segments.setdefault(key, []).append((low, high, refs[0]))
    for (axis, foot), parts in segments.items():
        joined = []
        for low, high, ref in sorted(parts):
            if joined and low <= joined[-1][1] + .5:
                joined[-1][1] = max(joined[-1][1], high)
            else:
                joined.append([low, high, ref])
        for low, high, ref in joined:
            if any(c.kind == 'axle_hole' and _line(c.position, c.axis) == (axis, foot)
                   and low - .5 < _along(c.position, axis) < high + .5 for c in connectors):
                continue
            middle = (low + high) / 2
            along = _along(foot, axis)
            yield make('axle_hole', tuple(f + (middle - along) * a for f, a in zip(foot, axis)),
                       axis, ref=ref, length=high - low, source=SOURCE)


def _pins(found, connectors):
    if any(c.kind in ('pin', 'pin_friction') for c in connectors):
        return
    lines, stops = {}, {}
    for name, matrix, origin in found:
        if name.startswith(END_COLLARS):
            axis, _ = _unit([matrix[r][1] for r in range(3)])
            key = _line(origin, axis)
            lines.setdefault(key, {})[round(_along(origin, key[0]), 2)] = (origin, axis)
        elif name == STOP_COLLAR:
            height = [matrix[r][1] for r in range(3)]
            axis, _ = _unit(height)
            middle = tuple(o + h / 2 for o, h in zip(origin, height))
            key = _line(middle, axis)
            stops.setdefault(key, []).append(_along(middle, key[0]))
    kind = 'pin_friction' if any(name.startswith(FRICTION_RIB) for name, _, _ in found) else 'pin'
    for key, tips in lines.items():
        if len(tips) != 2:
            continue
        low, high = sorted(tips)
        # Both collars point into the pin.
        if not (_along(tips[low][1], key[0]) > .99 and _along(tips[high][1], key[0]) < -.99):
            continue
        if key in stops:
            stop = sum(stops[key]) / len(stops[key])
        elif abs(high - low - 40) < .5:
            stop = (low + high) / 2
        else:
            continue
        for tip in (low, high):
            origin, axis = tips[tip]
            yield make(kind, tuple(origin), axis, length=round(abs(stop - tip), 2), source=SOURCE)


# A notch is a short break in an axle; the pieces on either side are one axle.
NOTCH = 4
# Shorter than one module it is not an axle that a hole can take.
MODULE = 20


def _join_notched_axles(connectors):
    """Read the pieces of a notched axle, such as 32062, as the one axle they are."""
    lines = defaultdict(list)
    for connector in connectors:
        if connector.kind != 'axle':
            continue
        along = next(i for i in range(3) if abs(connector.axis[i]) > .999) \
            if max(map(abs, connector.axis)) > .999 else None
        if along is None:
            continue
        across = tuple(round(v, 3) for i, v in enumerate(connector.position) if i != along)
        ends = sorted((connector.position[along], connector.position[along] + connector.axis[along] * connector.length))
        lines[along, across].append((*ends, connector))
    joined, replaced = [], []
    for (along, _), pieces in lines.items():
        pieces.sort(key=lambda piece: piece[:2])
        runs = [[pieces[0]]]
        for piece in pieces[1:]:
            if piece[0] - max(p[1] for p in runs[-1]) <= NOTCH:
                runs[-1].append(piece)
            else:
                runs.append([piece])
        for run in runs:
            start, end = run[0][0], max(p[1] for p in run)
            if len(run) < 2 or end - start < MODULE:
                continue
            first = run[0][2]
            position = tuple(start if i == along else v for i, v in enumerate(first.position))
            axis = tuple(1.0 if i == along else 0.0 for i in range(3))
            joined.append(make('axle', position, axis, ref=first.ref, length=end - start, source=SOURCE))
            replaced.extend(p[2] for p in run)
    return (*(c for c in connectors if not any(c is old for old in replaced)), *joined)


def augment(root, info):
    root = Path(root)
    path = root / 'parts' / info.name
    if not path.is_file():
        return info
    identity = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    found = tuple(_placed(root, path, identity, (0, 0, 0)))
    recorded = (make('pin', tip, axis, length=length, source=SOURCE)
                for tip, axis, length in RECORDED_PINS.get(info.name, ()))
    holes = (make(kind, centre, axis, length=length, source=SOURCE)
             for kind, centre, axis, length in RECORDED_HOLES.get(info.name, ()))
    added = (*_axle_holes(found, info.connectors), *_pins(found, info.connectors), *recorded, *holes)
    connectors = _join_notched_axles((*info.connectors, *added))
    return replace(info, connectors=connectors) if connectors != tuple(info.connectors) else info
