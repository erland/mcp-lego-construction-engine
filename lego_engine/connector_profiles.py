"""Source-derived connector profiles and shared connection-family predicates."""
from dataclasses import replace
from re import search

from app.connect.connector import merge
from app.connect.vec import dot
from app.library.headers import read_header

from . import (bar_sockets, brick_sockets, brick_swivel, pin_hinges, flower_seats, figure_seats, city_wheels, claw_clips, click_hinges, curved_sockets,
               headwear, minifig_body, raised_studs, rigid_assemblies, stud_cavities)

AXLE_RECEPTACLES = frozenset({'axle_hole', 'pin_hole'})
PIN_KINDS = frozenset({'pin', 'pin_friction'})
STUD_MATES = {'stud': 'anti_stud', 'anti_stud': 'stud'}
SHAFT_KINDS = PIN_KINDS | {'axle', 'bar'}
ROUNDOFF = .05
# FormBlocks accepts outlines this far (0.025 stud pitch) from whole cells.
COLUMN_TOLERANCE = .5


def top_stud(connector):
    return connector.kind == 'stud' and connector.axis[1] < -0.99


def underside_stud_socket(connector):
    return connector.kind == 'anti_stud' and connector.axis[1] > 0.99


def side_axis(axis):
    return max(abs(axis[0]), abs(axis[2])) >= 1 - 1e-8


def side_stud_pair(moving, anchor):
    return (STUD_MATES.get(moving.kind) == anchor.kind
            and side_axis(anchor.axis) and dot(moving.axis, anchor.axis) <= -1 + 1e-8)


PIVOT_PAIRS = frozenset(map(frozenset, (
    ('hinge_swivel_base', 'hinge_swivel_top'), ('hinge_brick_base', 'hinge_brick_top'),
    ('hinge_plate_2', 'hinge_plate_3'), ('turntable_2_base', 'turntable_2_top'),
    ('turntable_4_base', 'turntable_4_top'), ('turntable_flat_4_base', 'turntable_flat_4_top'),
    ('ball', 'ball_socket'), ('hinge_arm_2', 'hinge_arm_3'),
    (pin_hinges.HOLE, pin_hinges.PIN), (flower_seats.STEM, flower_seats.HEAD),
    *figure_seats.PAIRS,
)))


def oblique_stud_pair(moving, anchor):
    """Opposed stud and socket in any direction, for turned or tilted assemblies.

    Upright and side pairs have their own rules; this covers the rest,
    including an upside-down stud.
    """
    return (STUD_MATES.get(moving.kind) == anchor.kind
            and dot(moving.axis, anchor.axis) <= -1 + 1e-6)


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


def capabilities(mechanics, part_id):
    part = mechanics.catalog_part(part_id)
    if part is None:
        return ()
    info = mechanics.info(part_id)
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
              and (c.kind == click_hinges.SINGLE or click_hinges.click_angles(mechanics.root, c.source))}
    wheels = {c.kind for c in info.connectors if c.kind in city_wheels.WHEEL_CONTACTS | minifig_body.KINDS}
    # Arm pieces have nothing but their finger hinges to be mounted by.
    hinges |= {c.kind for c in info.connectors
               if c.kind in {'hinge_arm_2', 'hinge_arm_3'} | pin_hinges.KINDS
               | flower_seats.KINDS | figure_seats.KINDS}
    return studs + tuple(sorted(shafts | hinges | wheels))


def remove_roundoff(info):
    """Undo outline roundoff, which would otherwise break exact mating.

    Grid sockets are derived from the mesh outline and mounting depth, so a
    curved bounding box can place them slightly off. A part's own top-stud
    column is the better X/Z evidence; otherwise snap only near-misses of
    the half-LDU lattice. Larger offsets are kept as genuine geometry.
    """
    columns = {(c.position[0], c.position[2]) for c in info.connectors
               if c.kind == 'stud' and c.axis[1] < -.99}

    def clean(value):
        nearest = round(value * 2) / 2
        return nearest if abs(value - nearest) <= ROUNDOFF else value

    def repair(connector):
        x, y, z = connector.position
        if connector.source == 'grid':
            near = [(a, b) for a, b in columns
                    if abs(a-x) <= COLUMN_TOLERANCE and abs(b-z) <= COLUMN_TOLERANCE]
            if len(near) == 1:
                x, z = near[0]
        return replace(connector, position=tuple(map(clean, (x, y, z))))

    return replace(info, connectors=tuple(
        repair(c) if c.kind == 'anti_stud' else c for c in info.connectors))


def augment_info(mechanics, part_id, part, info):
    """Preserve native connector poses and add only source-proven profiles."""
    info = remove_roundoff(info)
    info = flower_seats.augment(pin_hinges.augment(brick_swivel.augment(info)))
    info = figure_seats.augment(info)
    if (part is not None and info.found and part.category.casefold() in
            {'minifig', 'minifig headwear', 'minifig upper', 'minifig lower'}):
        canonical = mechanics.canonical_part_id(part_id)
        header = read_header(mechanics.root / 'parts' / f'{canonical}.dat')
        if rigid_assemblies.admitted(header, part.category.casefold()):
            # Preserve native alias/move poses, not the canonical file's pose.
            contacts = rigid_assemblies.external_contacts(mechanics, f'{part_id}.dat')
            return replace(info, connectors=contacts)
        if part.category.casefold() != 'minifig headwear':
            body = minifig_body.connectors(mechanics.root, mechanics.service, info, part.description)
            # Body leaf contacts require explicit source evidence; heads
            # retain their existing verified standard studs.
            existing = info.connectors if minifig_body.family(part.description) == 'head' else ()
            return replace(info, connectors=tuple(merge((*existing, *body))))
    if (part is not None and info.found
            and (part.category.casefold() == 'wing'
                 or (part.category.casefold() in {'car', 'bracket'}
                     and not any(underside_stud_socket(c) for c in info.connectors)))):
        source = mechanics.root / 'parts' / f'{part_id}.dat'
        primitives = ('box5.dat',)
        if part.category.casefold() == 'bracket':
            # The flange can extend below the mounting plate. Partial
            # cavity primitives still require the complete mesh checks.
            primitives = stud_cavities.BRACKET_BOXES
        sockets = stud_cavities.underside_sockets(source, mechanics.service, info, primitives=primitives)
        if sockets:
            combined = (*info.connectors, *sockets)
            if part.category.casefold() == 'wing':
                combined = tuple(merge(combined))
            info = replace(info, connectors=combined)
            if part.category.casefold() != 'bracket':
                return info
    if part is not None and info.found and part.category.casefold() == 'bracket':
        # A partial native profile can already have all lowest-plane
        # sockets but omit the underside of an adjacent raised plate.
        extra = curved_sockets.recessed_plate_sockets(mechanics.service, info)
        if extra:
            info = replace(info, connectors=tuple(merge((*info.connectors, *extra))))
    if part is not None and info.found and part.category.casefold() == 'brick':
        info = brick_sockets.augment(mechanics.service, info)
    if part is not None and info.found and part.category.casefold() == 'plate':
        # Plates with downward extensions (wheel holders, pegholes,
        # raised platforms) can have genuine seats above the lowest plane.
        # Apply the same mesh proof as brackets, independently of native sockets.
        extra = curved_sockets.plate_sockets(mechanics.service, info, planes="all")
        if extra:
            info = replace(info, connectors=tuple(merge((*info.connectors, *extra))))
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
        # Curved tiles can have valid offset tube seats but omit the
        # outer standard grid seats. Re-check missing geometry even with a
        # partial native profile; ordinary rectangular tiles keep their
        # inexpensive native path.
        curved_tile = category == 'tile' and bool(search(
            r'\b(round|rounded|curved)\b', part.description.casefold()))
        if category == 'wedge' or not underside or tube_only or recessed_only or curved_tile:
            sockets = curved_sockets.sockets(
                mechanics.service, info, category, tube_only=tube_only,
                recessed_only=recessed_only,
                deep_bottom=(category == 'slope' and
                             bool(search(r'\binverted\b', part.description.casefold()))))
            if sockets:
                info = replace(info, connectors=tuple(merge((*info.connectors, *sockets))))
    if part is not None and info.found and part.category.casefold() == 'slope':
        studs = raised_studs.connectors(mechanics.root,mechanics.service,info)
        if studs:
            info = replace(info,connectors=tuple(merge((*info.connectors,*studs))))
    if part is not None and info.found and part.category.casefold() == 'minifig headwear':
        extra = headwear.sockets(mechanics.service, info)
        # FormBlocks may settle a recessed tube down to the skirt,
        # inventing a second mounting plane. Use only source-proven
        # downward sockets in this newly enabled category.
        remaining = tuple(c for c in info.connectors if not underside_stud_socket(c))
        info = replace(info, connectors=tuple(merge((*remaining, *extra))))
    if (part is not None and info.found and part.category.casefold() == 'bar'
            and 'clip' in part.description.casefold()
            and not {'clip', 'bar'} <= {c.kind for c in info.connectors}):
        extra = claw_clips.connectors(mechanics.service, info)
        if extra:
            info = replace(info, connectors=tuple(merge((*info.connectors, *extra))))
    if part is not None and info.found and part.category.casefold() in {'bar', 'minifig accessory', 'antenna'}:
        sockets = tuple(bar_sockets.connectors(mechanics.root / 'parts' / f'{part_id}.dat', mechanics.service, info))
        if sockets:
            info = replace(info, connectors=tuple(merge((*info.connectors, *sockets))))
    if part is not None and part.category.casefold() == 'wheel' and info.found:
        source = mechanics.root / 'parts' / f'{part_id}.dat'
        bores = city_wheels.wide_bores(source)
        if bores:
            info = replace(info, connectors=(*info.connectors, *bores))
    profile = mechanics.wheel_profile(part_id)
    if profile is not None:
        kind = city_wheels.TYRE if profile.channel_radius is not None else city_wheels.RIM
        return replace(info, connectors=(*info.connectors, profile.connector(kind)))
    return info
