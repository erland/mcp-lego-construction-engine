"""Wheel-pin interfaces and coaxial rim/tyre seats from LDraw geometry."""
from dataclasses import dataclass, replace
from math import cos, isclose, pi
from re import fullmatch

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds import Freedom, Kind, Mate, axial_mate
from app.connect.vec import column, distance, dot, length, scale, sub
from app.ldraw import Bfc, SubfileRef, parse_text
from app.library.names import normalise_reference

PIN = 'wheel_pin'
BORE = 'wheel_pin_bore'
RIM = 'tyre_seat'
TYRE = 'tyre_bore'
WHEEL_PAIRS = {frozenset({PIN, BORE}): 'wheel_pin', frozenset({RIM, TYRE}): 'tyre_seat'}
WHEEL_CONTACTS = frozenset({PIN, BORE, RIM, TYRE})
Z = (0, 0, 1)
EPSILON = 0.001


class WheelPin(Kind):
    name = PIN
    mates_with = frozenset({BORE})

    def claims(self, file_name):
        return file_name in {'wpin.dat', 'wpin2.dat', 'wpin2a.dat'}

    def from_reference(self, file_name, transform):
        axis = transform.direction((0, -1, 0))
        if not isclose(length(axis), 1, abs_tol=EPSILON):
            return []
        # The shaft in wpin.dat runs from its mounting face to Y=-12.
        return [make(PIN, transform.translation, axis, length=12, source=file_name)]

    def mate(self, a, b):
        if a.length >= b.length:
            return axial_mate(a, b, spin_step=0, cos_limit=1 - 1e-8)
        return None


# Each profile describes the mounting face and the inward end of its bore
# in source-primitive coordinates. The two rim fragments are not full parts.
BORE_PROFILES = {
    '11208s02.dat': (
        ((0, 0, -12.5), (0, 0, -2.419)),
        ((0, 0, 12.5), (0, 0, 2.419)),
    ),
    '4624s01.dat': (((0, 0, 8), (0, 0, -2)),),
    'wpinhol2.dat': (((0, -1, 0), (0, 0, 0)),),
}


class WheelBore(Kind):
    name = BORE
    version = '2'

    def claims(self, file_name):
        return file_name in BORE_PROFILES

    def from_reference(self, file_name, transform):
        contacts = []
        for face, inner in BORE_PROFILES[file_name]:
            mouth = transform.point(face)
            outward = sub(mouth, transform.point(inner))
            depth = length(outward)
            if depth <= EPSILON or not unit_radial_plane(transform, sub(face, inner), outward):
                continue
            contacts.append(make(BORE, mouth, outward, length=depth, source=file_name))
        return contacts


def unit_radial_plane(transform, local_axis, placed_axis):
    radial = [column(transform.rotation, i) for i in range(3) if not local_axis[i]]
    a, b = radial
    axis = scale(placed_axis, 1 / length(placed_axis))
    return (all(isclose(length(vector), 1, abs_tol=EPSILON) for vector in radial)
            and max(abs(dot(a, b)), abs(dot(a, axis)), abs(dot(b, axis))) < EPSILON)


@dataclass(frozen=True)
class RadialSeat:
    radius: float
    half_width: float
    lip_start: float
    channel_radius: float | None = None
    sides: int = 0

    def connector(self, kind):
        # The snap engine stores this profile with the connector through placement.
        return make(kind, (0, 0, 0), Z, length=2 * self.half_width,
                    source=f'{self.radius}:{self.lip_start}')


class TyreSeat(Kind):
    name = RIM
    mates_with = frozenset({TYRE})

    def mate(self, a, b):
        ra, la = map(float, a.source.split(':'))
        rb, lb = map(float, b.source.split(':'))
        if (isclose(ra, rb, abs_tol=EPSILON) and isclose(a.length, b.length, abs_tol=EPSILON)
                and abs(la - lb) <= 0.2 and abs(dot(a.axis, b.axis)) >= 1 - 1e-8):
            # The bead is symmetric. Align the equatorial planes in either orientation.
            return Mate(Pose(translation=sub(b.position, a.position)),
                        distance(a.position, b.position), Freedom.spin(0))
        return None


class TyreBore(Kind):
    name = TYRE


def cylinders(path, inverted):
    """Read full circular coaxial primitive spans with the requested BFC orientation."""
    invert_next = False
    for record in parse_text(path.read_bytes()):
        if isinstance(record, Bfc) and record.statement == 'INVERTNEXT':
            invert_next = True
        if not isinstance(record, SubfileRef):
            continue
        invert = invert_next
        invert_next = False
        reference = normalise_reference(record.name)
        match = fullmatch(r'(?:(8|48)/)?4-4cylo\.dat', reference)
        if invert != inverted or match is None or record.position[:2] != (0, 0):
            continue
        a, axis, b = (column(record.matrix, i) for i in range(3))
        radius = length(a)
        if (not radius or abs(a[2]) > EPSILON or abs(b[2]) > EPSILON
                or not isclose(length(b), radius, abs_tol=EPSILON)
                or abs(dot(a, b)) > EPSILON or axis[:2] != (0, 0) or not axis[2]):
            continue
        start = record.position[2]
        low, high = sorted((start, start + axis[2]))
        sides = int(match[1] or 16)
        yield round(low, 4), round(high, 4), round(radius, 4), sides


def radial_seat(path, is_tyre):
    """Recognize opposed equal lips and, on a tyre, its narrower central bore."""
    spans = set(cylinders(path, inverted=is_tyre))
    for low, high, radius, sides in sorted(spans, reverse=True):
        if not 0 < low < high or (-high, -low, radius, sides) not in spans:
            continue
        if not is_tyre:
            return RadialSeat(radius, high, low)
        for start, end, neck, segments in sorted(spans):
            if (start, end) == (-low, low) and 0 < neck < radius:
                return RadialSeat(radius, high, low, neck, min(sides, segments))
    return None


def clear_tyre_bore(solid, profile):
    """Remove voxel fill from the proven empty bore of a BFC-inverted tyre."""
    cells = np.argwhere(solid.grid)
    points = solid.centre(cells)
    axial = np.abs(points[:, 2])
    radius = np.linalg.norm(points[:, :2], axis=1)
    # Inscribed radius clears only space inside the faceted LDraw cylinders.
    bore = np.where(axial < profile.lip_start, profile.channel_radius, profile.radius)
    empty = (axial < profile.half_width) & (radius < bore * cos(pi / profile.sides))
    grid = solid.grid.copy()
    grid[tuple(cells[empty].T)] = False
    return replace(solid, grid=grid)
