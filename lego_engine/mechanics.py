"""FormBlocks integration for supported LEGO connection families."""
from collections import defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import cached_property, lru_cache
from itertools import permutations, product
from math import ceil
from re import fullmatch, search
from pathlib import Path

from app.connect import ConnectService, Pose, neighbours
from app.connect import solid
from app.connect.kinds import Registry, load
from app.connect.shape import Placed
from app.connect.vec import add, apply, determinant, dot, rotation_about, scale, sub
from app.library import LibraryService
from app.library.categories import category_of
from app.library.headers import read_header
from app.library.index import KIND_ALIAS, KIND_MOVED, KIND_PART, kind_of, moved_target

from .tilted_rotations import inward, tilted_rotations
from . import (axle_engagement, ball_links, bar_holes, bar_sockets, city_wheels, click_hinges, joints, minifig_body, rigid_assemblies, telescopic, universal_joint,
               connector_profiles, connector_registry, mechanical_collision, mechanical_contacts)
# Preserve existing imports and facade constants.
from .connector_profiles import (AXLE_RECEPTACLES, PIN_KINDS, STUD_MATES, SHAFT_KINDS,
                                 top_stud, underside_stud_socket, side_axis, side_stud_pair, linear_connection, PIVOT_PAIRS)
from .mechanical_collision import OVERLAP
from .mechanical_contacts import SNAP

FORMBLOCKS_COMMIT = '792ae9e274b6dd62220626e7ab301c2a181bffb2'
ADDITIONAL_RIGID_CATEGORIES = frozenset({
    'cone', 'cylinder', 'dish', 'exhaust', 'fence', 'plane', 'plant', 'rock', 'support', 'tail',
})
CATALOG_CATEGORIES = ADDITIONAL_RIGID_CATEGORIES | frozenset({
    'animal', 'antenna', 'arch', 'arm', 'figure', 'bar', 'baseplate', 'bracket', 'brick', 'car', 'container', 'door',
    'hinge', 'turntable', 'minifig accessory', 'minifig', 'minifig headwear', 'minifig upper', 'minifig lower', 'panel', 'plate', 'slope', 'tap', 'technic',
    'tile', 'tyre', 'vehicle', 'wedge', 'wheel', 'window', 'windscreen', 'wing',
})
ROTATIONS = tuple(rotation_about((0.0, 1.0, 0.0), turn) for turn in range(4))


@dataclass(frozen=True)
class CatalogPart:
    part_id: str
    description: str
    category: str
    ldraw_id: str


class ProposalKind(StrEnum):
    """Generation path, not a claim about verified physical contacts."""

    TOP_STUD = 'top_stud'
    SIDE_STUD = 'side_stud'
    SEATED = 'seated'
    LINEAR = 'linear'
    HINGE = 'hinge'
    REVERSE_STUD = 'reverse_stud'


@dataclass(frozen=True, slots=True)
class PlacementProposal:
    pose: Pose
    kind: ProposalKind


def supported_category(header, category):
    category = category.casefold()
    if category not in CATALOG_CATEGORIES:
        return False
    name = header.description.casefold()
    if category in {'minifig', 'minifig headwear', 'minifig upper', 'minifig lower'}:
        if rigid_assemblies.admitted(header, category):
            return True
        # Only named physical body families may enter the catalog.
        if header.org_type.casefold() != 'part':
            return False
        return category == 'minifig headwear' or minifig_body.family(name) is not None
    if category in ADDITIONAL_RIGID_CATEGORIES and search(
        r'^~?\s*(?:duplo|quatro|primo)\b', name
    ):
        return False
    if category == 'minifig accessory' or category in ADDITIONAL_RIGID_CATEGORIES:
        # The engine places rigid transforms only. Exclude flexible assemblies
        # named as such in the official LDraw description, not individual IDs.
        if (search(r'^(?:minifig (?:tool )?)?(?:string|cord|rope|net|whip)\b', name)
                or search(r'^(?:minifig )?chain\b(?! (?:link|end)\b)', name)
                or search(r'\b(?:flexible|formed|with hose)\b', name)):
            return False
    return True


def square_rotations():
    for axes in permutations(range(3)):
        for signs in product((1, -1), repeat=3):
            matrix = tuple(signs[row] if axes[row] == col else 0
                           for row in range(3) for col in range(3))
            if determinant(matrix) == 1:
                yield matrix


ORTHOGONAL_ROTATIONS = tuple(square_rotations())


def exact_connectors(placed):
    return replace(placed, model_connectors=tuple(
        replace(world, position=placed.pose.point(local.position))
        for world, local in zip(placed.model_connectors, placed.info.connectors)))


def turned_frames(anchor):
    """Grid orientations of an anchor (or its joint halves) that are not square to the world."""
    frames = []
    for _, pose in joints.bodies(anchor.info, anchor.pose):
        rotation = pose.rotation
        if any(max(abs(a - b) for a, b in zip(rotation, square)) <= 1e-8
               for square in ORTHOGONAL_ROTATIONS):
            continue
        frames.append(rotation)
    return tuple(frames)


def placement_probes(shaft, connector, family):
    if family != 'clip':
        return (0.0, shaft.length / 2, shaft.length)
    # Probe the usable span at up to half a clip width, capped for long bars.
    half = connector.length / 2
    span = shaft.length - connector.length
    steps = min(16, max(1, ceil(span / half)))
    positions = dict.fromkeys((half, shaft.length / 2, shaft.length - half))
    positions.update(dict.fromkeys(half + span * step / steps for step in range(1, steps)))
    return tuple(positions)


def _inside(box, position):
    return box is None or all(lo <= value <= hi for value, lo, hi in zip(position, *box))


def _may_reach(box, fixed, movers):
    """Whether seating any mover on this connector could put its part in the box.

    Turning keeps a connector's distance from its part's origin, so the origin
    of a seated part is never farther than that from the fixed connector.
    """
    if box is None:
        return True
    reach = max((dot(c.position, c.position) ** .5 for c in movers), default=0) + 1e-6
    return all(lo - reach <= value <= hi + reach for value, lo, hi in zip(fixed.position, *box))



class Mechanics:
    def __init__(self, library_root: Path, cache: Path):
        self.library = LibraryService(cache, folder=library_root)
        self.root = self.library.require().root
        registry = Registry(dict(load().kinds))
        for kind in (city_wheels.WheelPin(), city_wheels.WheelBore(), city_wheels.TyreSeat(), city_wheels.TyreBore(), bar_sockets.BarSocket()):
            registry.register(kind)
        # Replaces the pinned rule, so set it directly: register() refuses that.
        registry.kinds['axle'] = axle_engagement.EngagedAxleKind()
        registry.kinds['axle_hole'] = bar_holes.AxleHoleWithBar()
        for kind in (minifig_body.Neck(), minifig_body.NeckSocket(), minifig_body.Hip(), minifig_body.Waist()):
            registry.register(kind)
        self.service = ConnectService(self.library, cache, registry=registry)
        self.solids = solid.for_library(self.library, cache)

    @cached_property
    def catalog_headers(self):
        return {path.stem: read_header(path)
                for path in sorted((self.root / 'parts').glob('*.dat'))
                if fullmatch(r'[a-z0-9][a-z0-9_-]*', path.stem) and path.is_file()}

    @cached_property
    def external_ids(self):
        """Index only explicitly named exact external IDs, not inferred spellings."""
        matches = defaultdict(set)
        for part_id, header in self.catalog_headers.items():
            if kind_of(header) != KIND_PART:
                continue
            for keyword in header.keywords:
                match = fullmatch(r'(bricklink|rebrickable) ([a-z0-9][a-z0-9_-]*)',
                                  keyword.casefold())
                if match:
                    matches[match.groups()].add(part_id)
        return matches

    @cached_property
    def design_ids(self):
        """Explicit numeric LEGO keywords, without interpreting BI app or element IDs."""
        matches = defaultdict(set)
        for part_id, header in self.catalog_headers.items():
            if kind_of(header) != KIND_PART:
                continue
            for keyword in header.keywords:
                match = fullmatch(r'lego ([0-9]+)', keyword.casefold())
                if match:
                    matches[match.group(1)].add(part_id)
        return matches

    @lru_cache(maxsize=1024)
    def catalog_part(self, part_id):
        """Resolve metadata, keeping existing native LDraw references intact."""
        if fullmatch(r'[a-z0-9][a-z0-9_-]*', part_id):
            path = self.root / 'parts' / f'{part_id}.dat'
            if path.is_file():
                return self.native_part(part_id)
            source, external_id = 'bricklink', part_id
        else:
            match = fullmatch(r'(bricklink|rebrickable):([a-z0-9][a-z0-9_-]*)', part_id)
            if not match:
                return None
            source, external_id = match.groups()
        candidates = self.external_ids.get((source, external_id), set())
        # Do not choose a variant just because the other candidates are unsupported.
        if len(candidates) != 1:
            return None
        target = self.native_part(next(iter(candidates)))
        return replace(target, part_id=part_id) if target is not None else None

    def native_part(self, part_id):
        current = part_id
        seen = set()
        while current not in seen and fullmatch(r'[a-z0-9][a-z0-9_-]*', current):
            seen.add(current)
            path = self.root / 'parts' / f'{current}.dat'
            if not path.is_file():
                return None
            header = read_header(path)
            kind = kind_of(header)
            if kind in {KIND_MOVED, KIND_ALIAS}:
                if not header.first_reference:
                    return None
                current = moved_target(header)
                continue
            category = category_of(header)
            if kind == KIND_PART and supported_category(header, category):
                return CatalogPart(part_id, header.description, category, part_id)
            return None
        return None

    @lru_cache(maxsize=4096)
    def canonical_part_id(self, part_id):
        """Resolve explicit catalog aliases/moves for inventory identity, not export poses."""
        part = self.catalog_part(part_id)
        if part is None:
            raise ValueError(f'Unsupported part: {part_id}')
        current = part.ldraw_id
        seen = set()
        while current not in seen:
            seen.add(current)
            header = read_header(self.root / 'parts' / f'{current}.dat')
            if kind_of(header) == KIND_PART:
                return current
            if kind_of(header) not in {KIND_ALIAS, KIND_MOVED}:
                break
            current = moved_target(header)
            if not current or not self.native_part(current):
                break
        raise ValueError(f'Unresolved canonical part: {part_id}')

    @cached_property
    def catalog(self):
        """List canonical metadata once, without resolving meshes or duplicating aliases."""
        parts = []
        for part_id, header in self.catalog_headers.items():
            category = category_of(header)
            if kind_of(header) == KIND_PART and supported_category(header, category):
                parts.append(CatalogPart(part_id, header.description, category, part_id))
        return parts

    @lru_cache(maxsize=1024)
    def capabilities(self, part_id):
        return connector_profiles.capabilities(self, part_id)

    @lru_cache(maxsize=1024)
    def catalog_size(self, part_id):
        """Actual local geometry extents, including protrusions such as studs."""
        lower, upper = self.info(part_id).shape.bounds
        return tuple(hi - lo for lo, hi in zip(lower, upper))

    # A set holds a few hundred distinct parts; recovering heavy ones takes over a second.
    @lru_cache(maxsize=512)
    def info(self, part_id):
        if universal_joint.SEPARATOR in part_id:
            base, x, y = part_id.split(universal_joint.SEPARATOR)
            return self._bent_info(base, (float(x), float(y)))
        if telescopic.SEPARATOR in part_id:
            base, compression = part_id.split(telescopic.SEPARATOR)
            return self._telescopic_info(base, float(compression))
        if joints.SEPARATOR in part_id:
            base, angle = part_id.split(joints.SEPARATOR)
            return self._jointed_info(base, float(angle))
        part = self.catalog_part(part_id)
        if part is not None and part.ldraw_id != part_id:
            return self.info(part.ldraw_id)
        info = self.service.info(f'{part_id}.dat')
        return connector_profiles.augment_info(self, part_id, part, info)

    @lru_cache(maxsize=1024)
    def universal_joint(self, part_id):
        """The two ends and the centre of a universal joint, or None."""
        return universal_joint.describe(self, part_id)

    @lru_cache(maxsize=64)
    def _bent_info(self, part_id, bend):
        return universal_joint.info(self, part_id, bend)

    def telescope(self, part_id):
        """How the part is pushed together, or None."""
        return telescopic.describe(self, part_id)

    @lru_cache(maxsize=64)
    def _telescopic_info(self, part_id, compression):
        return telescopic.info(self, part_id, compression)

    @lru_cache(maxsize=64)
    def _jointed_info(self, part_id, angle):
        return joints.info(self, part_id, angle)

    @cached_property
    def wheel_assembly_seats(self):
        return city_wheels.assembly_seats(self.root,self.catalog_headers)

    @cached_property
    def wheel_pairs(self):
        return city_wheels.wheel_pairs(self.root,self.catalog_headers)

    @staticmethod
    def _mould(name):
        """A printed variant is the same mould as the plain part."""
        printed = fullmatch(r'(\d+[a-z]?)p[0-9a-z]{2,4}', name)
        return printed[1] if printed else name

    def official_wheel_pose(self, tyre_name, tyre_pose, rim_name, rim_pose):
        """Whether these two stand as an official wheel/tyre assembly puts them."""
        tyre = self._mould(tyre_name.removesuffix('.dat'))
        rim = self._mould(rim_name.removesuffix('.dat'))
        offsets = [offset for other, offset in self.wheel_pairs.get(rim, ()) if other == tyre]
        if not offsets:
            return False
        rim_axle = tuple(rim_pose.rotation[2::3])
        apart = sub(tyre_pose.translation, rim_pose.translation)
        along = dot(apart, rim_axle)
        return (abs(dot(rim_axle, tuple(tyre_pose.rotation[2::3]))) >= 1 - 1e-6
                and dot(apart, apart) - along * along < 1e-4
                and any(abs(along - offset) < .01 for offset in offsets))

    def wheel_pair_connectors(self, part_id):
        """Connectors for official wheel/tyre pairs whose seats alone do not fit."""
        part = self.catalog_part(part_id)
        category = part.category.casefold() if part is not None else ''
        if category not in {'wheel', 'tyre'}:
            return ()
        name = self._mould(part.ldraw_id)
        added = []
        for rim, tyres in sorted(self.wheel_pairs.items()):
            for tyre, offset in sorted(tyres):
                if name != (rim if category == 'wheel' else tyre):
                    continue
                if not city_wheels.seats_fit(self.wheel_profile(rim), self.wheel_profile(tyre), offset):
                    kind = city_wheels.RIM if category == 'wheel' else city_wheels.TYRE
                    added.append(city_wheels.pair_connector(kind, rim, tyre, offset))
        return tuple(added)

    @lru_cache(maxsize=256)
    def wheel_profile(self, part_id):
        part = self.catalog_part(part_id)
        if part is not None and part.category.casefold() in {'wheel', 'tyre'}:
            source = self.root / 'parts' / f'{part_id}.dat'
            is_tyre = part.category.casefold() == 'tyre'
            profile = city_wheels.radial_seat(source, is_tyre=is_tyre)
            if profile is None and is_tyre:
                profile = city_wheels.assembled_tyre_seat(part_id, self.wheel_assembly_seats, self._own_rim_seat)
            if profile is None and not is_tyre:
                walker, _ = self.service.walker()
                walk = walker.walk(f'{part_id}.dat')
                if walk.found and not walk.missing and not walk.cycles:
                    profile = city_wheels.mesh_rim_seat(walk.mesh)
                    if profile is None:
                        alternatives = {seat for tyre,center in self.wheel_assembly_seats.get(part_id,())
                                        if (seat := city_wheels.offset_rim_seat(
                                            source,self.wheel_profile(tyre),center)) is not None}
                        if len(alternatives) == 1:
                            profile = alternatives.pop()
            if profile is not None and not is_tyre:
                grooved = {seat for tyre, center in self.wheel_assembly_seats.get(part_id, ())
                           if (seat := city_wheels.grooved_rim_seat(profile, self.wheel_profile(tyre), center))}
                if len(grooved) == 1:
                    profile = grooved.pop()
            return profile
        return None

    def _own_rim_seat(self, part_id):
        """A rim's seat read from the rim alone, without looking at its tyres."""
        source = self.root / 'parts' / f'{part_id}.dat'
        seat = city_wheels.radial_seat(source, is_tyre=False)
        if seat is None:
            walker, _ = self.service.walker()
            walk = walker.walk(f'{part_id}.dat')
            if walk.found and not walk.missing and not walk.cycles:
                seat = city_wheels.mesh_rim_seat(walk.mesh)
        return seat

    def placed(self, key, order, part_id, pose):
        return Placed.of(key, order, pose, self.info(part_id))

    @lru_cache(maxsize=16)
    def tyre_solid(self, part_id):
        return mechanical_collision.tyre_solid(self, part_id)

    def tyre_overlap(self, a, a_pose, b, b_pose):
        return mechanical_collision.tyre_overlap(self, a, a_pose, b, b_pose)

    @lru_cache(maxsize=16)
    def bracket_solid(self, part_id):
        return mechanical_collision.bracket_solid(self, part_id)

    def bracket_overlap(self, a, a_pose, b, b_pose):
        return mechanical_collision.bracket_overlap(self, a, a_pose, b, b_pose)

    def seated_stud_overlap(self, a, a_pose, b, b_pose):
        return mechanical_collision.seated_stud_overlap(self, a, a_pose, b, b_pose)

    def check(self, part_id, pose, index, *, side_anchor=None, top_anchor=None, evidence=None, matched_pairs=None, extra_collision_checks=0):
        """Check the final pose against all relevant neighbours."""
        info = self.info(part_id)
        near = neighbours(index, info, pose, reach=SNAP.reach)
        if evidence is not None:
            evidence.update({'nearby_count':len(near), 'moving_connector_count':len(info.connectors),
                             'moving_geometry_found':info.found, 'collision_pairs':[],
                             'unknown_geometry':[], 'matched_connections':[],
                             'blocked_connectors':[], 'collision_scan_complete':False,
                             'contact_check':'not_run', 'evidence_truncated':False,
                             'collision_tolerance_ldu':OVERLAP.tolerance})

        def record(key, value):
            if evidence is not None:
                if len(evidence[key]) < 32:
                    evidence[key].append(value)
                else:
                    evidence['evidence_truncated'] = True

        collision = mechanical_collision.scan_collisions(self, info, pose, near, evidence, record,
            **({'extra_checks':extra_collision_checks} if extra_collision_checks else {}))
        if collision == 'rejected':
            return (), 'rejected', (), ()
        return mechanical_contacts.verify_contacts(
            self, info, pose, near, collision, side_anchor, top_anchor, evidence, record, matched_pairs)

    def bodies_overlap(self, a, a_pose, b, b_pose):
        return mechanical_collision.bodies_overlap(self, a, a_pose, b, b_pose)

    def turned_stud_proposals(self, connectors, anchors, box=None):
        """Stud and socket seats square to a turned anchor, in any direction."""
        for anchor in anchors:
            for frame in turned_frames(anchor):
                turned = tuple(tuple(round(v, 12) + 0.0 for v in Pose(frame).compose(Pose(q)).rotation)
                               for q in ORTHOGONAL_ROTATIONS)
                for fixed in anchor.model_connectors:
                    if fixed.kind not in STUD_MATES or not _may_reach(box, fixed, connectors):
                        continue
                    kind = ProposalKind.TOP_STUD if fixed.kind == 'stud' else ProposalKind.REVERSE_STUD
                    for moving in connectors:
                        if moving.kind != STUD_MATES[fixed.kind]:
                            continue
                        for rotation in turned:
                            if dot(apply(rotation, moving.axis), fixed.axis) <= -1 + 1e-8:
                                position = sub(fixed.position, apply(rotation, moving.position))
                                if _inside(box, position):
                                    yield PlacementProposal(Pose(rotation, position), kind)

    def side_stud_proposals(self, connectors, anchors, box=None):
        studs = [c for c in connectors if c.kind in STUD_MATES]
        if not studs:
            return
        for anchor in anchors:
            for fixed in anchor.model_connectors:
                if (fixed.kind not in STUD_MATES or not side_axis(fixed.axis)
                        or not _may_reach(box, fixed, studs)):
                    continue
                for moving in studs:
                    if STUD_MATES[moving.kind] != fixed.kind:
                        continue
                    for rotation in ORTHOGONAL_ROTATIONS:
                        if dot(apply(rotation, moving.axis), fixed.axis) <= -1 + 1e-8:
                            position = sub(fixed.position, apply(rotation, moving.position))
                            if _inside(box, position):
                                yield Pose(rotation, position)

    def proposals(self, part_id, anchors, *, side_studs_only=False, include_reverse=True, reverse_poses=None):
        """Legacy pose-only projection used by symmetry, transforms and submodels."""
        for proposal in self.typed_proposals(part_id, anchors, side_studs_only=side_studs_only,
                                             include_reverse=include_reverse):
            if reverse_poses is not None and proposal.kind is ProposalKind.REVERSE_STUD:
                reverse_poses.add(proposal.pose)
            yield proposal.pose

    def typed_proposals(self, part_id, anchors, *, side_studs_only=False, include_reverse=True, wanted=(),
                        box=None):
        """Yield deduplicated poses in the original order with their first generation path.

        A box of positions leaves out stud seats outside it, and does not work
        through the studs too far away to give one inside. Other families are
        yielded as always, so the caller still filters by position.
        """
        anchors = tuple(anchors)
        # Placed connectors are rounded to .001 LDU, which would be baked into
        # poses at odd angles. Propose from the exact positions there.
        anchors = tuple(exact_connectors(a) if turned_frames(a) else a for a in anchors)
        connectors = self.info(part_id).connectors
        seen = set()
        if not side_studs_only:
            underside = [c for c in connectors if underside_stud_socket(c)]
            for anchor in anchors:
                for stud in anchor.model_connectors:
                    if not top_stud(stud) or not _may_reach(box, stud, underside):
                        continue
                    for rotation in ROTATIONS:
                        for connector in underside:
                            position = sub(stud.position, apply(rotation, connector.position))
                            if not _inside(box, position):
                                continue
                            pose = Pose(rotation, position)
                            if pose not in seen:
                                seen.add(pose)
                                yield PlacementProposal(pose, ProposalKind.TOP_STUD)

        # Anchors turned or tilted by a joint have their own stud grid.
        for proposal in self.turned_stud_proposals(connectors, anchors, box):
            if (proposal.pose not in seen and not side_studs_only
                    and (include_reverse or proposal.kind is not ProposalKind.REVERSE_STUD)):
                seen.add(proposal.pose)
                yield proposal

        for pose in self.side_stud_proposals(connectors, anchors, box):
            if pose not in seen:
                seen.add(pose)
                yield PlacementProposal(pose, ProposalKind.SIDE_STUD)
        if side_studs_only:
            return

        # A link reaches between two balls at an angle no single anchor gives.
        for pose in ball_links.proposals(connectors, anchors):
            if pose not in seen:
                seen.add(pose)
                yield PlacementProposal(pose, ProposalKind.SEATED)

        registry = self.service.registry
        further = []
        for anchor in anchors:
            for fixed in anchor.model_connectors:
                for moving in connectors:
                    if frozenset({moving.kind, fixed.kind}) in (city_wheels.WHEEL_PAIRS.keys() | minifig_body.PAIRS.keys() | PIVOT_PAIRS):
                        for rotation in ORTHOGONAL_ROTATIONS:
                            start = sub(fixed.position, apply(rotation, moving.position))
                            pose = Pose(rotation, start)
                            if registry.mate(moving.placed(pose), fixed) is not None and pose not in seen:
                                seen.add(pose)
                                yield PlacementProposal(pose, ProposalKind.SEATED)
                    # Seats with a reference direction fit one way, however turned.
                    for pose in connector_registry.proposals(moving, fixed):
                        if pose not in seen:
                            seen.add(pose)
                            yield PlacementProposal(pose, ProposalKind.SEATED)
                    family = linear_connection(moving, fixed)
                    if family is None:
                        continue
                    rotations = ORTHOGONAL_ROTATIONS
                    tilted = tilted_rotations(moving, fixed, ORTHOGONAL_ROTATIONS)
                    rotations = (*rotations, *tilted)
                    if family == 'clip' and minifig_body.grip_pair(moving, fixed):
                        rotations = (*rotations, *minifig_body.aligned_rotations(moving, fixed))
                    for rotation in rotations:
                        start = sub(fixed.position, apply(rotation, moving.position))
                        initial = moving.placed(Pose(rotation, start))
                        shaft = fixed if fixed.kind in SHAFT_KINDS else initial
                        connector = initial if shaft is fixed else fixed
                        direction = 1 if shaft is fixed else -1
                        probes = (axle_engagement.probes(shaft, connector) if shaft.kind == 'axle' and family != 'clip'
                                  else placement_probes(shaft, connector, family))
                        ends = dict(family=family, shaft=shaft, fixed=fixed, rotation=rotation, start=start,
                                    initial=initial, direction=direction, probes=probes, tilted=rotation in tilted)
                        yield from self._along_shaft(probes, seen=seen, **ends)
                        if family != 'clip' and shaft.length > connector.length:
                            further.append((connector, ends))

        hinges = [c for c in connectors if c.kind in click_hinges.CLICK_KINDS]
        if hinges:
            for anchor in anchors:
                for fixed in anchor.model_connectors:
                    for moving in hinges:
                        for pose in click_hinges.proposals(self.root, moving, fixed):
                            if pose not in seen:
                                seen.add(pose)
                                yield PlacementProposal(pose, ProposalKind.HINGE)

        # Preserve the existing top-down proposal order, then allow an
        # upright moving stud to meet an existing downward socket.
        if include_reverse:
            tops = [c for c in connectors if top_stud(c)]
            for anchor in anchors:
                for socket in anchor.model_connectors:
                    if not underside_stud_socket(socket) or not _may_reach(box, socket, tops):
                        continue
                    for rotation in ROTATIONS:
                        for connector in tops:
                            position = sub(socket.position, apply(rotation, connector.position))
                            if not _inside(box, position):
                                continue
                            pose = Pose(rotation, position)
                            if pose not in seen:
                                seen.add(pose)
                                yield PlacementProposal(pose, ProposalKind.REVERSE_STUD)

        # Last, so that a search that runs out of budget keeps the usual places.
        neighbours = tuple(c for anchor in anchors for c in anchor.model_connectors
                           if c.kind.endswith('hole'))
        for connector, ends in further:
            fixed_shaft = ends['shaft'] is ends['fixed']
            stations = (axle_engagement.stations(ends['shaft'], connector, neighbours if fixed_shaft else ())
                        + axle_engagement.asked_distances(
                            ends['start'], scale(ends['shaft'].axis, ends['direction']), wanted))
            yield from self._along_shaft(stations, seen=seen, **ends)

    def _along_shaft(self, distances, *, seen, family, shaft, fixed, rotation, start, initial,
                     direction, probes, tilted):
        """Poses that slide the moving part along a shaft to the given places."""
        for distance in distances:
            shift = scale(shaft.axis, direction * distance)
            aligned = initial.moved(shift)
            mate = self.service.registry.mate(aligned, fixed)
            if mate is None:
                continue
            position = add(add(start, shift), mate.correction.translation)
            if tilted:
                position = add(position, scale(shaft.axis, direction * inward(distance, probes)))
            pose = Pose(rotation, position)
            if pose not in seen:
                seen.add(pose)
                yield PlacementProposal(pose, ProposalKind.LINEAR)
