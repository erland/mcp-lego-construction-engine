"""FormBlocks integration for supported LEGO connection families."""
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from itertools import permutations, product
from math import ceil
from re import fullmatch, search
from pathlib import Path
from threading import RLock

from app.connect import ConnectService, OverlapSettings, Pose, SnapSettings, neighbours
from app.connect import solid
from app.connect.connector import merge
from app.connect.kinds import Registry, load
from app.connect.overlap import measure
from app.connect.shape import Placed
from app.connect.snap import candidates, choose
from app.connect.vec import add, apply, determinant, dot, rotation_about, scale, sub
from app.library import LibraryService
from app.library.categories import category_of
from app.library.headers import read_header
from app.library.index import KIND_ALIAS, KIND_MOVED, KIND_PART, kind_of, moved_target

from . import bar_sockets, city_wheels, claw_clips, click_hinges, curved_sockets, headwear, minifig_body, raised_studs, rigid_assemblies, stud_cavities, stud_clearance

FORMBLOCKS_COMMIT = '792ae9e274b6dd62220626e7ab301c2a181bffb2'
ADDITIONAL_RIGID_CATEGORIES = frozenset({
    'cone', 'cylinder', 'dish', 'exhaust', 'fence', 'plane', 'plant', 'rock', 'support', 'tail',
})
CATALOG_CATEGORIES = ADDITIONAL_RIGID_CATEGORIES | frozenset({
    'antenna', 'arch', 'bar', 'baseplate', 'bracket', 'brick', 'car', 'container', 'door',
    'hinge', 'minifig accessory', 'minifig', 'minifig headwear', 'minifig upper', 'minifig lower', 'panel', 'plate', 'slope', 'tap', 'technic',
    'tile', 'tyre', 'vehicle', 'wedge', 'wheel', 'window', 'windscreen', 'wing',
})
AXLE_RECEPTACLES = frozenset({'axle_hole', 'pin_hole'})
PIN_KINDS = frozenset({'pin', 'pin_friction'})
STUD_MATES = {'stud': 'anti_stud', 'anti_stud': 'stud'}
SHAFT_KINDS = PIN_KINDS | {'axle', 'bar'}
ROTATIONS = tuple(rotation_about((0.0, 1.0, 0.0), turn) for turn in range(4))
SNAP = SnapSettings(reach=0.1, ground=False)
OVERLAP = OverlapSettings(enabled=True)
_SOLID_LOCK = RLock()


@dataclass(frozen=True)
class CatalogPart:
    part_id: str
    description: str
    category: str
    ldraw_id: str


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


def top_stud(connector):
    return connector.kind == 'stud' and connector.axis[1] < -0.99


def underside_stud_socket(connector):
    return connector.kind == 'anti_stud' and connector.axis[1] > 0.99


def side_axis(axis):
    return max(abs(axis[0]), abs(axis[2])) >= 1 - 1e-8


def side_stud_pair(moving, anchor):
    return (STUD_MATES.get(moving.kind) == anchor.kind
            and side_axis(anchor.axis) and dot(moving.axis, anchor.axis) <= -1 + 1e-8)


def square_rotations():
    for axes in permutations(range(3)):
        for signs in product((1, -1), repeat=3):
            matrix = tuple(signs[row] if axes[row] == col else 0
                           for row in range(3) for col in range(3))
            if determinant(matrix) == 1:
                yield matrix


ORTHOGONAL_ROTATIONS = tuple(square_rotations())


def linear_connection(moving, anchor):
    shaft, bore = (moving, anchor) if moving.kind in SHAFT_KINDS else (anchor, moving)
    if not shaft.length >= bore.length > 0:
        return None
    if shaft.kind == 'axle' and bore.kind in AXLE_RECEPTACLES:
        return 'axle'
    if shaft.kind in PIN_KINDS and bore.kind == 'pin_hole':
        return 'pin'
    if shaft.kind == 'bar' and bore.kind in {'clip', bar_sockets.SOCKET}:
        return bore.kind
    return None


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


class Mechanics:
    def __init__(self, library_root: Path, cache: Path):
        self.library = LibraryService(cache, folder=library_root)
        self.root = self.library.require().root
        registry = Registry(dict(load().kinds))
        for kind in (city_wheels.WheelPin(), city_wheels.WheelBore(), city_wheels.TyreSeat(), city_wheels.TyreBore(), bar_sockets.BarSocket()):
            registry.register(kind)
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
        part = self.catalog_part(part_id)
        if part is None:
            return ()
        info = self.info(part_id)
        if not info.found or info.shape.bounds is None:
            return ()
        studs = tuple(name for name, match in (
            ('top_stud', top_stud), ('underside_stud_socket', underside_stud_socket),
            ('side_stud', lambda c: c.kind == 'stud' and side_axis(c.axis)),
            ('side_stud_socket', lambda c: c.kind == 'anti_stud' and side_axis(c.axis)),
        ) if any(match(connector) for connector in info.connectors))
        # Vehicle bodies and bases may mount through ordinary LEGO studs
        # without providing a wheel pin. Keep the existing pin gate for
        # vehicles with neither a supported stud nor a stud socket.
        if part.category.casefold() == 'vehicle' and not studs and not any(
            c.kind == city_wheels.PIN for c in info.connectors
        ):
            return ()
        shafts = {c.kind for c in info.connectors if c.length > 0 and c.kind in AXLE_RECEPTACLES | SHAFT_KINDS | {'clip', bar_sockets.SOCKET}}
        hinges = {c.kind for c in info.connectors if c.kind in click_hinges.CLICK_KINDS
                  and c.ref is not None
                  and (c.kind == click_hinges.SINGLE or click_hinges.click_angles(self.root, c.source))}
        wheels = {c.kind for c in info.connectors if c.kind in city_wheels.WHEEL_CONTACTS | minifig_body.KINDS}
        return studs + tuple(sorted(shafts | hinges | wheels))

    @lru_cache(maxsize=1024)
    def catalog_size(self, part_id):
        """Actual local geometry extents, including protrusions such as studs."""
        lower, upper = self.info(part_id).shape.bounds
        return tuple(hi - lo for lo, hi in zip(lower, upper))

    @lru_cache(maxsize=32)
    def info(self, part_id):
        part = self.catalog_part(part_id)
        if part is not None and part.ldraw_id != part_id:
            return self.info(part.ldraw_id)
        info = self.service.info(f'{part_id}.dat')
        if (part is not None and info.found and part.category.casefold() in
                {'minifig', 'minifig headwear', 'minifig upper', 'minifig lower'}):
            canonical = self.canonical_part_id(part_id)
            header = read_header(self.root / 'parts' / f'{canonical}.dat')
            if rigid_assemblies.admitted(header, part.category.casefold()):
                # Preserve native alias/move poses, not the canonical file's pose.
                contacts = rigid_assemblies.external_contacts(self, f'{part_id}.dat')
                return replace(info, connectors=contacts)
            if part.category.casefold() != 'minifig headwear':
                body = minifig_body.connectors(self.root, self.service, info, part.description)
                # Body leaf contacts require explicit source evidence; heads
                # retain their existing verified standard studs.
                existing = info.connectors if minifig_body.family(part.description) == 'head' else ()
                return replace(info, connectors=tuple(merge((*existing, *body))))
        if (part is not None and info.found
                and (part.category.casefold() == 'wing'
                     or (part.category.casefold() in {'car', 'bracket'}
                         and not any(underside_stud_socket(c) for c in info.connectors)))):
            source = self.root / 'parts' / f'{part_id}.dat'
            primitives = ('box5.dat',)
            if part.category.casefold() == 'bracket':
                # The flange can extend below the mounting plate. Partial
                # cavity primitives still require the complete mesh checks.
                primitives = stud_cavities.BRACKET_BOXES
            sockets = stud_cavities.underside_sockets(source, self.service, info, primitives=primitives)
            if sockets:
                combined = (*info.connectors, *sockets)
                if part.category.casefold() == 'wing':
                    combined = tuple(merge(combined))
                return replace(info, connectors=combined)
        if part is not None and info.found and part.category.casefold() in {'tile', 'slope', 'wedge'}:
            category = part.category.casefold()
            underside = tuple(c for c in info.connectors if underside_stud_socket(c))
            # Tube centres can hold offset studs but don't describe the
            # standard stud rows between the tubes and the outer walls.
            tube_only = category == 'slope' and bool(underside) and all(
                c.source.startswith('tube:') for c in underside
            )
            # Existing sockets can cover only the lowest mounting plane.
            # Recover recessed sockets independently of that partial result.
            recessed_only = category == 'slope' and bool(underside) and not tube_only
            if category == 'wedge' or not underside or tube_only or recessed_only:
                sockets = curved_sockets.sockets(
                    self.service, info, category, tube_only=tube_only,
                    recessed_only=recessed_only,
                    deep_bottom=(category == 'slope' and
                                 bool(search(r'\binverted\b', part.description.casefold()))))
                if sockets:
                    info = replace(info, connectors=tuple(merge((*info.connectors, *sockets))))
        if part is not None and info.found and part.category.casefold() == 'slope':
            studs = raised_studs.connectors(self.root,self.service,info)
            if studs:
                info = replace(info,connectors=tuple(merge((*info.connectors,*studs))))
        if part is not None and info.found and part.category.casefold() == 'minifig headwear':
            extra = headwear.sockets(self.service, info)
            # FormBlocks may settle a recessed tube down to the skirt,
            # inventing a second mounting plane. Use only source-proven
            # downward sockets in this newly enabled category.
            remaining = tuple(c for c in info.connectors if not underside_stud_socket(c))
            info = replace(info, connectors=tuple(merge((*remaining, *extra))))
        if (part is not None and info.found and part.category.casefold() == 'bar'
                and 'clip' in part.description.casefold()
                and not {'clip', 'bar'} <= {c.kind for c in info.connectors}):
            extra = claw_clips.connectors(self.service, info)
            if extra:
                info = replace(info, connectors=tuple(merge((*info.connectors, *extra))))
        if part is not None and info.found and part.category.casefold() in {'bar', 'minifig accessory', 'antenna'}:
            sockets = tuple(bar_sockets.connectors(self.root / 'parts' / f'{part_id}.dat', self.service, info))
            if sockets:
                info = replace(info, connectors=tuple(merge((*info.connectors, *sockets))))
        if part is not None and part.category.casefold() == 'wheel' and info.found:
            source = self.root / 'parts' / f'{part_id}.dat'
            bores = city_wheels.wide_bores(source)
            if bores:
                info = replace(info, connectors=(*info.connectors, *bores))
        profile = self.wheel_profile(part_id)
        if profile is not None:
            kind = city_wheels.TYRE if profile.channel_radius is not None else city_wheels.RIM
            return replace(info, connectors=(*info.connectors, profile.connector(kind)))
        return info

    @cached_property
    def wheel_assembly_seats(self):
        return city_wheels.assembly_seats(self.root,self.catalog_headers)

    @lru_cache(maxsize=256)
    def wheel_profile(self, part_id):
        part = self.catalog_part(part_id)
        if part is not None and part.category.casefold() in {'wheel', 'tyre'}:
            source = self.root / 'parts' / f'{part_id}.dat'
            is_tyre = part.category.casefold() == 'tyre'
            profile = city_wheels.radial_seat(source, is_tyre=is_tyre)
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
            return profile
        return None

    def placed(self, key, order, part_id, pose):
        return Placed.of(key, order, pose, self.info(part_id))

    @lru_cache(maxsize=16)
    def tyre_solid(self, part_id):
        profile = self.wheel_profile(part_id)
        if profile is None or profile.channel_radius is None:
            return None
        shape = self.solids.get(self.info(part_id).name)
        if shape is None:
            return None
        return city_wheels.clear_tyre_bore(shape, profile)

    def tyre_overlap(self, a, a_pose, b, b_pose):
        # The voxelizer can fill the open bore on some tyres. Recheck that
        # exact seated pair with only the source-proven empty bore removed.
        # Compound profiles prove the bore throughout its width; that same
        # empty space also permits an axle to pass through the mounted wheel.
        for tyre, tyre_pose, rim, rim_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
            registry = self.service.registry
            profile = self.wheel_profile(tyre.name.removesuffix('.dat'))
            if not (profile and profile.bore_bands) and not any(
                mate is not None and mate.residual < 1e-6
                for t in tyre.connectors if t.kind == city_wheels.TYRE
                for r in rim.connectors if r.kind == city_wheels.RIM
                for mate in (registry.mate(t.placed(tyre_pose), r.placed(rim_pose)),)
            ):
                continue
            tyre_sol = self.tyre_solid(tyre.name.removesuffix('.dat'))
            rim_sol = self.solids.get(rim.name)
            if tyre_sol is not None and rim_sol is not None:
                return solid.meet(tyre_sol, tyre_pose, rim_sol, rim_pose).depth > OVERLAP.tolerance
        return True

    @lru_cache(maxsize=16)
    def bracket_solid(self, part_id):
        info = self.info(part_id)
        shape = self.solids.get(info.name)
        part = self.catalog_part(part_id)
        if shape is None or part is None or part.category.casefold() != 'bracket':
            return shape
        if not any(c.source == stud_cavities.BRACKET_SOURCE for c in info.connectors):
            return shape
        return stud_cavities.clear_bracket_cavity(
            shape, self.root / 'parts' / f'{part_id}.dat', self.service, info)

    def bracket_overlap(self, a, a_pose, b, b_pose):
        a_id, b_id = a.name.removesuffix('.dat'), b.name.removesuffix('.dat')
        if not any(c.source == stud_cavities.BRACKET_SOURCE for info in (a, b) for c in info.connectors):
            return True
        a_sol, b_sol = self.bracket_solid(a_id), self.bracket_solid(b_id)
        if a_sol is None or b_sol is None:
            return True
        if b_sol.grid.size < a_sol.grid.size:
            return solid.meet(b_sol, b_pose, a_sol, a_pose).depth > OVERLAP.tolerance
        return solid.meet(a_sol, a_pose, b_sol, b_pose).depth > OVERLAP.tolerance

    def seated_stud_overlap(self, a, a_pose, b, b_pose):
        a_sol, b_sol = self.solids.get(a.name), self.solids.get(b.name)
        if a_sol is None or b_sol is None:
            return True
        a_clear = stud_cavities.clear_seated_stud_cavities(a_sol,self.service,a,a_pose,b,b_pose)
        b_clear = stud_cavities.clear_seated_stud_cavities(b_sol,self.service,b,b_pose,a,a_pose)
        if a_clear is a_sol and b_clear is b_sol:
            return True
        if b_clear.grid.size < a_clear.grid.size:
            return solid.meet(b_clear,b_pose,a_clear,a_pose).depth > OVERLAP.tolerance
        return solid.meet(a_clear,a_pose,b_clear,b_pose).depth > OVERLAP.tolerance

    def check(self, part_id, pose, index, *, side_anchor=None, top_anchor=None, evidence=None):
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

        with _SOLID_LOCK:
            previous = solid.current()
            solid.use(self.solids)
            try:
                collision = 'verified'
                for piece in near:
                    overlap = measure(info, pose, piece.info, piece.pose, OVERLAP)
                    if overlap is not None and overlap.kind == 'overlap':
                        # Preserve the exact existing refinement order and short-circuit.
                        reason = ('tyre_bore' if not self.tyre_overlap(info, pose, piece.info, piece.pose)
                                  else 'bracket_cavity' if not self.bracket_overlap(info, pose, piece.info, piece.pose)
                                  else 'seated_stud_cavity' if not self.seated_stud_overlap(info, pose, piece.info, piece.pose)
                                  else None)
                        if evidence is not None:
                            pair = {'instance_id':piece.key, 'ldraw_id':piece.info.name,
                                    'raw_overlap_depth_ldu':overlap.depth, 'raw_overlap_volume_ldu3':overlap.volume,
                                    'geometry_basis':'solid_overlap' if overlap.volume is not None else 'slab_fallback',
                                    'status':'rejected' if reason is None else 'cleared_by_refinement',
                                    'refinement':reason}
                            record('collision_pairs', pair)
                            if reason is None:
                                evidence['blocking_collision'] = pair
                        if reason is None:
                            return (), 'rejected', (), ()
                    if self.solids.get(info.name) is None or self.solids.get(piece.info.name) is None:
                        collision = 'unknown'
                        if evidence is not None:
                            record('unknown_geometry', {'instance_id':piece.key, 'ldraw_id':piece.info.name,
                                   'moving_solid_missing':self.solids.get(info.name) is None,
                                   'existing_solid_missing':self.solids.get(piece.info.name) is None})
                if evidence is not None:
                    evidence['collision_scan_complete'] = True
            finally:
                solid.use(previous)
        # Test the actual pose, before the editor snap rounds translations for display.
        options = candidates(info, pose, near, registry=self.service.registry, settings=SNAP)
        # Refine only exact-pose stud footprint blockers after verified solid
        # collision checks. Preserve all other connector/occupancy checks.
        nearby = {piece.key: piece for piece in near}
        if collision == 'verified':
            def clears(block):
                piece = nearby[block.key]
                if block.side == 'placed':
                    stud = piece.model_connectors[block.index]
                    other, other_pose = info, pose
                    if curved_sockets.clears_lower_stud(info, pose, stud):
                        return True
                else:
                    stud = info.connectors[block.index].placed(pose)
                    other, other_pose = piece.info, piece.pose
                return stud_clearance.clears_footprint(
                    stud, other, other_pose, self.solids.get(other.name),
                    self.service.registry, SNAP.mate_distance)

            options = [replace(option, rejected=False, blocked=())
                       if option.rejected and option.blocked
                       and all(abs(v) <= 1e-6 for v in option.correction)
                       and all(clears(block) for block in option.blocked)
                       else option for option in options]
        seat = choose(options, settings=SNAP)
        if evidence is not None:
            evidence['connector_options'] = len(options)
            for option in options:
                if option.rejected:
                    for block in option.blocked:
                        record('blocked_connectors', block.as_dict())
            evidence['seat_correction_ldu'] = None if seat is None else seat.correction
        # FormBlocks rounds transformed connector positions to 0.001 LDU.
        # Angled minifig grips use that numeric resolution, only for a
        # grip/bar-only seat. Other contacts retain the original exact gate.
        grip_seat = seat is not None and bool(seat.pairs) and all(
            pair.key is not None and minifig_body.grip_pair(
                info.connectors[pair.held], nearby[pair.key].model_connectors[pair.index])
            for pair in seat.pairs)
        correction_limit = minifig_body.GRIP_POSITION_EPSILON if grip_seat else 1e-6
        if seat is None or (sum(value**2 for value in seat.correction) > correction_limit**2
                            if grip_seat else any(abs(value) > 1e-6 for value in seat.correction)):
            if evidence is not None:
                evidence['contact_check'] = 'no_seat' if seat is None else 'nonzero_correction'
            return (), collision, (), ()
        contacts, kinds, hinge_angles, side_contacts = set(), set(), set(), set()
        touches_top_anchor = False
        for pair in seat.pairs:
            if pair.key is None:
                continue
            moving = info.connectors[pair.held].placed(pose)
            anchor = nearby[pair.key].model_connectors[pair.index]
            if underside_stud_socket(moving) and top_stud(anchor):
                kinds.add('stud')
                pair_kind = 'stud'
                touches_top_anchor |= pair.key == top_anchor
            elif side_stud_pair(moving, anchor):
                mate = self.service.registry.mate(moving, anchor)
                if mate is None or mate.residual >= 1e-6:
                    continue
                kinds.update(('stud', 'side_stud'))
                pair_kind = 'side_stud'
                side_contacts.add(pair.key)
            elif seated_family := (city_wheels.WHEEL_PAIRS | minifig_body.PAIRS).get(frozenset({moving.kind, anchor.kind})):
                mate = self.service.registry.mate(moving, anchor)
                if mate is None or mate.residual >= 1e-6:
                    continue
                kinds.add(seated_family)
                pair_kind = seated_family
            elif kind := linear_connection(moving, anchor):
                if kind == bar_sockets.SOCKET:
                    mate = self.service.registry.mate(moving, anchor)
                    if mate is None or mate.residual >= 1e-6:
                        continue
                if minifig_body.grip_pair(moving,anchor):
                    mate = self.service.registry.mate(moving,anchor)
                    if (mate is None or mate.residual > minifig_body.GRIP_POSITION_EPSILON
                            or abs(dot(moving.axis,anchor.axis)) < 1-1e-8):
                        continue
                kinds.add(kind)
                pair_kind = kind
            elif (angle := click_hinges.seated_angle(self.root, moving, anchor)) is not None:
                kinds.add('hinge')
                pair_kind = 'hinge'
                hinge_angles.add(angle)
            else:
                continue
            contacts.add(pair.key)
            if evidence is not None:
                record('matched_connections', {'instance_id':pair.key, 'kind':pair_kind,
                       'moving_connector_index':pair.held, 'existing_connector_index':pair.index,
                       'moving_kind':moving.kind, 'existing_kind':anchor.kind,
                       'moving_position_ldu':moving.position, 'existing_position_ldu':anchor.position,
                       'moving_axis':moving.axis, 'existing_axis':anchor.axis})
        if ((side_anchor is not None and side_anchor not in side_contacts)
                or (top_anchor is not None and not touches_top_anchor)):
            if evidence is not None:
                evidence['contact_check'] = 'required_anchor_contact_missing'
            return (), collision, (), ()
        if evidence is not None:
            evidence['contact_check'] = 'matched' if contacts else 'no_supported_contact'
        return tuple(sorted(contacts)), collision, tuple(sorted(kinds)), tuple(sorted(hinge_angles))

    def side_stud_proposals(self, connectors, anchors):
        studs = [c for c in connectors if c.kind in STUD_MATES]
        if not studs:
            return
        for anchor in anchors:
            for fixed in anchor.model_connectors:
                if fixed.kind not in STUD_MATES or not side_axis(fixed.axis):
                    continue
                for moving in studs:
                    if STUD_MATES[moving.kind] != fixed.kind:
                        continue
                    for rotation in ORTHOGONAL_ROTATIONS:
                        if dot(apply(rotation, moving.axis), fixed.axis) <= -1 + 1e-8:
                            yield Pose(rotation, sub(fixed.position, apply(rotation, moving.position)))

    def proposals(self, part_id, anchors, *, side_studs_only=False):
        connectors = self.info(part_id).connectors
        seen = set()
        if not side_studs_only:
            underside = [c for c in connectors if underside_stud_socket(c)]
            for anchor in anchors:
                for stud in anchor.model_connectors:
                    if not top_stud(stud):
                        continue
                    for rotation in ROTATIONS:
                        for connector in underside:
                            pose = Pose(rotation, sub(stud.position, apply(rotation, connector.position)))
                            if pose not in seen:
                                seen.add(pose)
                                yield pose

        for pose in self.side_stud_proposals(connectors, anchors):
            if pose not in seen:
                seen.add(pose)
                yield pose
        if side_studs_only:
            return

        registry = self.service.registry
        for anchor in anchors:
            for fixed in anchor.model_connectors:
                for moving in connectors:
                    if frozenset({moving.kind, fixed.kind}) in (city_wheels.WHEEL_PAIRS | minifig_body.PAIRS):
                        for rotation in ORTHOGONAL_ROTATIONS:
                            start = sub(fixed.position, apply(rotation, moving.position))
                            pose = Pose(rotation, start)
                            if registry.mate(moving.placed(pose), fixed) is not None and pose not in seen:
                                seen.add(pose)
                                yield pose
                    family = linear_connection(moving, fixed)
                    if family is None:
                        continue
                    rotations = ORTHOGONAL_ROTATIONS
                    if family == 'clip' and minifig_body.grip_pair(moving, fixed):
                        rotations = (*rotations, *minifig_body.aligned_rotations(moving, fixed))
                    for rotation in rotations:
                        start = sub(fixed.position, apply(rotation, moving.position))
                        initial = moving.placed(Pose(rotation, start))
                        shaft = fixed if fixed.kind in SHAFT_KINDS else initial
                        connector = initial if shaft is fixed else fixed
                        direction = 1 if shaft is fixed else -1
                        for distance in placement_probes(shaft, connector, family):
                            shift = scale(shaft.axis, direction * distance)
                            aligned = initial.moved(shift)
                            mate = registry.mate(aligned, fixed)
                            if mate is None:
                                continue
                            position = add(add(start, shift), mate.correction.translation)
                            pose = Pose(rotation, position)
                            if pose not in seen:
                                seen.add(pose)
                                yield pose

        hinges = [c for c in connectors if c.kind in click_hinges.CLICK_KINDS]
        if hinges:
            for anchor in anchors:
                for fixed in anchor.model_connectors:
                    for moving in hinges:
                        for pose in click_hinges.proposals(self.root, moving, fixed):
                            if pose not in seen:
                                seen.add(pose)
                                yield pose

