"""Wheel-pin interfaces and coaxial rim/tyre seats from LDraw geometry."""
from collections import defaultdict
from dataclasses import dataclass, replace
from math import atan2, cos, hypot, isclose, pi
from re import fullmatch

import numpy as np

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds import Freedom, Kind, Mate, axial_mate
from app.connect.vec import add, apply, column, distance, dot, length, scale, sub
from app.ldraw import Bfc, SubfileRef, parse_text
from app.library.names import normalise_reference
from app.library.categories import category_of
from app.library.index import KIND_PART, kind_of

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
FLAT_PIN = '40687s02.dat'
WIDE_BORE = 'wide_counterbore'


class WheelPin(Kind):
    name = PIN
    version = '3'
    mates_with = frozenset({BORE})

    def claims(self, file_name):
        return file_name in PIN_SPANS or file_name == FLAT_PIN

    def from_reference(self, file_name, transform):
        if file_name == FLAT_PIN:
            axis = apply(transform.rotation, (1, 0, 0))
            if not isclose(length(axis), 1, abs_tol=EPSILON) or not unit_radial_plane(transform, (1, 0, 0), axis):
                return []
            return [make(PIN, transform.point((40, 10, 0)), axis, length=20, source=file_name)]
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
        if (a.source == FLAT_PIN) != (b.source == WIDE_BORE):
            return None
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
    # Shared 6.4 x 11 rim body: rear face at +8, retaining lip at -3.
    '93593s01.dat': (((0, 0, 8), (0, 0, -3)),),
    '4624s01.dat': (((0, 0, 8), (0, 0, -2)),),
    'wpinhol2.dat': (((0, -1, 0), (0, 0, 0)),),
}


class WheelBore(Kind):
    name = BORE
    version = '3'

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
    bore_bands: tuple = ()
    center_z: float = 0

    def connector(self, kind):
        # The snap engine stores this profile with the connector through placement.
        return make(kind, (0, 0, self.center_z), Z, length=2 * self.half_width,
                    source=f'{self.radius}:{self.lip_start}')


class TyreSeat(Kind):
    name = RIM
    mates_with = frozenset({TYRE})

    def mate(self, a, b):
        if a.source.startswith(PAIR) or b.source.startswith(PAIR):
            # An official assembly's own pair: only these two, where it puts them.
            if a.source == b.source and abs(dot(a.axis, b.axis)) >= 1 - 1e-8:
                return Mate(Pose(translation=sub(b.position, a.position)),
                            distance(a.position, b.position), Freedom.spin(0))
            return None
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
        match = fullmatch(r'(?:(8|48)/)?(4-4|1-8)(cylo|cyli|con([1-9][0-9]*))\.dat', name)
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
    surfaces = complete | {surface for surface, covered in sectors.items() if len(covered) == 8}
    # A continuous cylinder (or cone) may be represented by adjacent bands.
    # Join only when their endpoints and slopes agree.
    for _ in range(len(surfaces)):
        joined = {(a, ra, d, rd, n)
                  for a, ra, b, rb, n in surfaces
                  for c, rc, d, rd, m in surfaces
                  if n == m and b == c and rb == rc
                  and isclose((rb-ra)/(b-a), (rd-rc)/(d-c), abs_tol=EPSILON)}
        if not joined - surfaces:
            break
        surfaces |= joined
    return surfaces


def wide_bores(path):
    # Recessed hub: radius 8 entry for 2 LDU, then radius 6 for 16 LDU
    # and a retaining groove. This is not a standard small wheel-pin bore.
    surfaces = radial_surfaces(path, inverted=True)
    for n in (16, 48, 8):
        if {(-20, 8, -18, 8, n), (-18, 6, -2, 6, n),
            (-2, 7, 2, 7, n), (2, 6, 18, 6, n),
            (18, 8, 20, 8, n)} <= surfaces:
            return tuple(make(BORE, (0, 0, z), (0, 0, sign),
                              length=20, source=WIDE_BORE)
                         for sign, z in ((-1, -20), (1, 20)))
    return ()


def radial_seat(path, is_tyre):
    """Recognize equal lips and, on a tyre, the bore between them."""
    surfaces = radial_surfaces(path, inverted=is_tyre)
    if not is_tyre:
        # Some rims have an open recess between the flange and shoulder
        # on one side. The matching outer edges still define the seat.
        for start, r0, end, radius, sides in sorted(surfaces):
            if not (start < end < 0 and radius == r0):
                continue
            low, high = -end, -start
            if ((low, radius, high, radius, sides) not in surfaces
                    and any(a == low and ra == rb == radius and low < b < high and n == sides
                            for a, ra, b, rb, n in surfaces)
                    and any(b == high and ra == rb == radius and low < a < high and n == sides
                            for a, ra, b, rb, n in surfaces)
                    and any(a == -low and b < 0 and ra == radius and rb < radius and n == sides
                            and (-b, rb, low, radius, sides) in surfaces
                            for a, ra, b, rb, n in surfaces)):
                return RadialSeat(radius, high, low)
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
    return compound_tyre_seat(surfaces) if is_tyre else None



def assembly_seats(root, catalog_headers):
    """Index only official, rigid two-part wheel/tyre shortcuts."""
    result = defaultdict(list)
    for part_id, header in catalog_headers.items():
        if (kind_of(header) != KIND_PART or header.org_type.casefold() != 'shortcut'
                or not fullmatch(r'Wheel Rim .+ with Tyre .+', header.description)):
            continue
        path = root / 'parts' / f'{part_id}.dat'
        try:
            lines = [line.split(maxsplit=14) for line in path.read_text(
                encoding='utf-8-sig',errors='replace').splitlines()
                if line.strip() and line.split()[0] in ('1','2','3','4','5')]
        except OSError:
            continue
        if len(lines) != 2 or any(len(line) != 15 or line[0] != '1' for line in lines):
            continue
        try:
            poses = [tuple(float(v) for v in line[2:14]) for line in lines]
        except ValueError:
            continue
        if any(p[:2] != (0,0) or p[3:] != (1,0,0,0,1,0,0,0,1)
               for p in poses):
            continue
        names = [line[14].casefold().removesuffix('.dat') for line in lines]
        if any(not fullmatch(r'[a-z0-9][a-z0-9_-]*',name)
               or name not in catalog_headers for name in names):
            continue
        headers = [catalog_headers[name] for name in names]
        if (any(kind_of(h) != KIND_PART or h.org_type.casefold() != 'part' for h in headers)
                or [category_of(h).casefold() for h in headers] != ['wheel','tyre']):
            continue
        result[names[0]].append((names[1],poses[1][2]-poses[0][2]))
    return result


PAIR = 'pair:'


def wheel_pairs(root, catalog_headers):
    """Every wheel and tyre that an official two-part assembly puts together.

    Returns {rim: {(tyre, offset along the rim's axle)}}. Unlike assembly_seats,
    which seats are derived from, this takes any name and either line order, and
    allows either part to be turned over on the shared axle.
    """
    result = defaultdict(set)
    for part_id, header in catalog_headers.items():
        if (kind_of(header) != KIND_PART or header.org_type.casefold() != 'shortcut'
                or 'tyre' not in header.description.casefold()):
            continue
        try:
            references = tuple(oriented_references(root / 'parts' / f'{part_id}.dat'))
        except OSError:
            continue
        parts = {}
        for name, pose, _ in references:
            name = name.removesuffix('.dat')
            child = catalog_headers.get(name)
            if child is not None:
                parts[category_of(child).casefold()] = (name, pose)
        if len(references) != 2 or set(parts) != {'wheel', 'tyre'}:
            continue
        (rim, rim_pose), (tyre, tyre_pose) = parts['wheel'], parts['tyre']
        offset = sub(tyre_pose.translation, rim_pose.translation)
        axles = [column(pose.rotation, 2) for pose in (rim_pose, tyre_pose)]
        if (any(abs(abs(axle[2]) - 1) > EPSILON for axle in axles)
                or max(abs(offset[0]), abs(offset[1])) > EPSILON):
            continue
        result[rim].add((tyre, offset[2] * axles[0][2]))
    return result


def seats_fit(rim, tyre, offset):
    """Whether the two seats as read already mount this tyre at this offset."""
    return bool(rim and tyre and isclose(rim.radius, tyre.radius, abs_tol=EPSILON)
                and isclose(rim.half_width, tyre.half_width, abs_tol=EPSILON)
                and abs(rim.lip_start - tyre.lip_start) <= 0.2 and abs(rim.center_z - offset) <= 0.5)


def pair_connector(kind, rim, tyre, offset):
    return make(kind, (0, 0, offset if kind == RIM else 0), Z, source=f'{PAIR}{rim}/{tyre}')


def assembled_tyre_seat(tyre_id, assemblies, rim_seat):
    """Seat of a tyre whose beads LDraw draws unlike any other, taken from its rim.

    Only when every official assembly mounts it centred on a rim with one and
    the same seat. The tyre is hollow inside that seat.
    """
    seats = {rim_seat(rim) if abs(center) < EPSILON else None
             for rim, tyres in assemblies.items() for tyre, center in tyres if tyre == tyre_id}
    if len(seats) != 1 or None in seats:
        return None
    seat = seats.pop()
    return replace(seat, channel_radius=seat.radius, sides=48)


def offset_rim_seat(path, tyre, center):
    """Corroborate a non-origin seat from an explicit two-part assembly.

    A source assembly alone is not enough. Require equal outer radius bands
    running inward from both tyre ends, with at least one full bead reaching
    the proven tyre shoulder. Discontinuous second beads remain subject to
    the unchanged final mesh collision check.
    """
    if not center or tyre is None or tyre.channel_radius is None or tyre.center_z:
        return None
    bands = radial_surfaces(path, inverted=False)
    radius, half, lip = tyre.radius, tyre.half_width, tyre.lip_start
    left, right = center-half, center+half
    for a, ra, b, rb, n in bands:
        if not (a == left and ra == rb == radius and left < b <= center-lip):
            continue
        for c, rc, d, rd, m in bands:
            if (d == right and rc == rd == radius and center+lip <= c < right
                    and n == m and (b == center-lip or c == center+lip)):
                return RadialSeat(radius,half,lip,center_z=center)
    return None


def grooved_rim_seat(rim, tyre, center):
    """The seat of a rim whose own reading is the floor of the tyre's bead grooves.

    An official assembly mounts the tyre centred, and the tyre reaches inward
    with exactly the two bands read as the rim's seat. Those hold its beads;
    the tyre rests on its own radius outside them.
    """
    if center or rim is None or tyre is None or not rim.radius < tyre.radius:
        return None
    reached = {(a, ra, b, rb) for a, ra, b, rb, _ in tyre.bore_bands}
    half, lip, radius = rim.half_width, rim.lip_start, rim.radius
    if {(-half, radius, -lip, radius), (lip, radius, half, radius)} <= reached:
        return RadialSeat(tyre.radius, tyre.half_width, tyre.lip_start)
    return None


def compound_tyre_seat(surfaces):
    """Match end beads, allowing separate shoulders and an asymmetric bore."""
    for low, r0, high, radius, sides in sorted(surfaces, key=lambda b: b[2], reverse=True):
        if not (0 < low < high and r0 == radius):
            continue
        for a, ra, b, rb, n in sorted(surfaces):
            if not (a == -high and a < b < 0 and ra == rb == radius):
                continue
            lip = max(low, -b)
            if lip >= high:
                continue
            bands = tuple(sorted(surfaces))
            # Both shoulders must retain the bead. The full axial interval
            # must be covered by inward, complete rings, with no guessed gaps.
            if not all(any(x < hi and y > lo and min(rx, ry) < radius
                           for x, rx, y, ry, _ in bands)
                       for lo, hi in ((-lip, 0), (0, lip))):
                continue
            end = -high
            for x, _, y, _, _ in bands:
                if x > end + EPSILON:
                    break
                end = max(end, y)
            if end >= high:
                return RadialSeat(radius, high, lip,
                                  min(min(rx, ry) for _, rx, _, ry, _ in bands),
                                  sides=min(s[4] for s in bands), bore_bands=bands)
    return None


def full_ring(arcs):
    """Check that the measured polygon edges cover the complete circumference."""
    spans = []
    for a, b in arcs:
        a, b = a % (2 * pi), b % (2 * pi)
        if (b - a) % (2 * pi) > pi:
            a, b = b, a
        span = (b - a) % (2 * pi)
        if not EPSILON < span <= pi / 2:
            continue
        if a + span > 2 * pi:
            spans.extend(((a, 2 * pi), (0, a + span - 2 * pi)))
        else:
            spans.append((a, a + span))
    end = 0.
    for a, b in sorted(spans):
        if a > end + EPSILON:
            return False
        end = max(end, b)
    return end >= 2 * pi - EPSILON


def mesh_rim_seat(mesh):
    """Find matched full polygon bead rings and smaller adjacent shoulders."""
    groups = defaultdict(lambda: defaultdict(list))
    for tri in mesh.triangles:
        points = [tri[i:i+3] for i in (0, 3, 6)]
        radii = [hypot(x, y) for x, y, z in points]
        if max(radii) - min(radii) > 0.01:
            continue
        radius = round(sum(radii) / 3, 2)
        levels = defaultdict(list)
        for x, y, z in points:
            levels[round(z, 3)].append(atan2(y, x))
        if len(levels) != 2:
            continue
        a, b = sorted(levels)
        for level, angles in levels.items():
            if len(angles) == 2:
                groups[a, radius, b][level].append(tuple(angles))
    rings = {key for key, levels in groups.items()
             if len(levels) == 2 and all(full_ring(arcs) for arcs in levels.values())}
    for lo, radius, hi in sorted(rings, key=lambda r: r[2], reverse=True):
        if not (0 < lo < hi and (-hi, radius, -lo) in rings):
            continue
        if any(0 <= start < lo and neck < radius and end == lo
               and (-lo, neck, -start) in rings for start, neck, end in rings):
            return RadialSeat(radius, hi, lo)
    return None


def clear_tyre_bore(solid, profile):
    """Remove voxel fill from the proven empty bore of a BFC-inverted tyre."""
    cells = np.argwhere(solid.grid)
    points = solid.centre(cells)
    axial = np.abs(points[:, 2])
    radius = np.linalg.norm(points[:, :2], axis=1)
    # Inscribed radius clears only space inside the faceted LDraw cylinders.
    if profile.bore_bands:
        # Keep the smallest inscribed radius where inward surfaces overlap.
        z = points[:, 2]
        bore = np.full(len(z), np.inf)
        for a, ra, b, rb, n in profile.bore_bands:
            covered = (a <= z) & (z <= b)
            limit = (ra + (rb - ra) * (z[covered] - a) / (b - a)) * cos(pi / n)
            bore[covered] = np.minimum(bore[covered], limit)
        empty = np.isfinite(bore) & (radius < bore)
        grid = solid.grid.copy()
        grid[tuple(cells[empty].T)] = False
        return replace(solid, grid=grid)
    if profile.channel_end == profile.lip_start:
        bore = np.where(axial < profile.lip_start, profile.channel_radius, profile.radius)
    else:
        bore = np.interp(axial, (profile.channel_end, profile.lip_start), (profile.channel_radius, profile.radius))
    empty = (axial < profile.half_width) & (radius < bore * cos(pi / profile.sides))
    grid = solid.grid.copy()
    grid[tuple(cells[empty].T)] = False
    return replace(solid, grid=grid)
