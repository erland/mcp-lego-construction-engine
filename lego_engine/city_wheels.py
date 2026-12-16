"""Wheel-pin interfaces and coaxial rim/tyre seats from LDraw geometry."""
from dataclasses import dataclass, replace
from math import atan2, cos, isclose, pi
from re import fullmatch

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds import Freedom, Kind, Mate, axial_mate
from app.connect.vec import add, apply, column, distance, dot, length, scale, sub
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


PIN_SPANS = {'wpin.dat': 12, 'wpin2.dat': 12, 'wpin2a.dat': 12, 'wpin5a.dat': 8, 'wpin5e.dat': 1}
HOLLOW_PIN = 'wpin5a.dat'
PIN_POCKET = 'wpin5e.dat'


class WheelPin(Kind):
    name = PIN
    version = '2'
    mates_with = frozenset({BORE})

    def claims(self, file_name):
        return file_name in PIN_SPANS

    def from_reference(self, file_name, transform):
        axis = apply(transform.rotation, (0, -1, 0))
        depth = length(axis) * PIN_SPANS[file_name]
        if depth <= EPSILON or not unit_radial_plane(transform, (0, 1, 0), axis):
            return []
        return [make(PIN, transform.translation, axis, length=depth, source=file_name)]

    def settle(self, mesh, own):
        # The bottom pocket only extends a hollow pin when its outer end
        # meets the shaft base in the same direction. It cannot hold a wheel alone.
        pockets = [c for c in own if c.source == PIN_POCKET]
        pins = []
        for pin in own:
            if pin.source == PIN_POCKET:
                continue
            if pin.source == HOLLOW_PIN:
                pocket = next((c for c in pockets
                               if dot(c.axis, pin.axis) > 1 - 1e-8
                               and distance(add(c.position, scale(c.axis, c.length)), pin.position) < EPSILON),
                              None)
                if pocket is not None:
                    pin = replace(pin, position=pocket.position, length=pin.length + pocket.length)
            pins.append(pin)
        return pins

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
    channel_end: float = 0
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


def oriented_references(path):
    invert_next = False
    for record in parse_text(path.read_bytes()):
        if isinstance(record, Bfc) and record.statement == 'INVERTNEXT':
            invert_next = True
        if isinstance(record, SubfileRef):
            yield normalise_reference(record.name), Pose.from_ldraw(record.position, record.matrix), invert_next
            invert_next = False


def radial_surfaces(path, inverted):
    """Return full concentric bands, including bands tiled by eighth sectors."""
    references = []
    subparts = {}
    for name, pose, flip in oriented_references(path):
        child = path.parent / name
        if fullmatch(r's/[a-z0-9_-]+\.dat', name) and child.is_file():
            if name not in subparts:
                subparts[name] = tuple(oriented_references(child))
            references.extend((ref, pose.compose(local), flip != invert)
                              for ref, local, invert in subparts[name])
        else:
            references.append((name, pose, flip))

    complete = set()
    sectors = {}
    for name, pose, flip in references:
        match = fullmatch(r'(?:(8|48)/)?(4-4|1-8)(cylo|con([1-9][0-9]*))\.dat', name)
        if flip != inverted or match is None or pose.translation[:2] != (0, 0):
            continue
        a, axis, b = (column(pose.rotation, i) for i in range(3))
        radius = length(a)
        if (not radius or abs(a[2]) > EPSILON or abs(b[2]) > EPSILON
                or not isclose(length(b), radius, abs_tol=EPSILON)
                or abs(dot(a, b)) > EPSILON or axis[:2] != (0, 0) or not axis[2]):
            continue
        start = pose.translation[2]
        r0, r1 = radius, radius
        if match[4]:
            # conN has base radius N+1 at Y=0 and tip radius N at Y=1.
            ratio = int(match[4])
            r0, r1 = radius * (ratio + 1), radius * ratio
        band = sorted(((start, r0), (start + axis[2], r1)))
        surface = tuple(round(v, 4) for point in band for v in point) + (int(match[1] or 16),)
        if match[2] == '4-4':
            complete.add(surface)
            continue
        eighth = atan2(a[1], a[0]) / (pi / 4)
        sector = round(eighth)
        if abs(eighth - sector) <= EPSILON:
            if a[0] * b[1] - a[1] * b[0] < 0:
                sector -= 1
            sectors.setdefault(surface, set()).add(sector % 8)
    return complete | {surface for surface, covered in sectors.items() if len(covered) == 8}


def radial_seat(path, is_tyre):
    """Recognize equal lips and, on a tyre, the bore between them."""
    surfaces = radial_surfaces(path, inverted=is_tyre)
    for low, r0, high, radius, sides in sorted(surfaces, reverse=True):
        if not (0 < low < high and r0 == radius and (-high, radius, -low, radius, sides) in surfaces):
            continue
        if not is_tyre:
            return RadialSeat(radius, high, low)
        for start, neck, end, neck_end, segments in sorted(surfaces):
            if not (start == -end and 0 < end <= low and 0 < neck == neck_end < radius):
                continue
            if end == low:
                return RadialSeat(radius, high, low, neck, end, min(sides, segments))
            for facet_count in (16, 48, 8):
                if ((end, neck, low, radius, facet_count) in surfaces
                        and (-low, radius, -end, neck, facet_count) in surfaces):
                    return RadialSeat(radius, high, low, neck, end, min(sides, segments, facet_count))
    return None


def clear_tyre_bore(solid, profile):
    """Remove voxel fill from the proven empty bore of a BFC-inverted tyre."""
    cells = np.argwhere(solid.grid)
    points = solid.centre(cells)
    axial = np.abs(points[:, 2])
    radius = np.linalg.norm(points[:, :2], axis=1)
    # Inscribed radius clears only space inside the faceted LDraw cylinders.
    if profile.channel_end == profile.lip_start:
        bore = np.where(axial < profile.lip_start, profile.channel_radius, profile.radius)
    else:
        bore = np.interp(axial, (profile.channel_end, profile.lip_start), (profile.channel_radius, profile.radius))
    empty = (axial < profile.half_width) & (radius < bore * cos(pi / profile.sides))
    grid = solid.grid.copy()
    grid[tuple(cells[empty].T)] = False
    return replace(solid, grid=grid)
