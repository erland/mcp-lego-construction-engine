"""Source-derived connector profiles and shared connection-family predicates."""
from dataclasses import replace
from math import dist
from re import search
from typing import NamedTuple

from app.connect.connector import merge
from app.connect.kinds import parallel
from app.connect.vec import add, dot, scale
from app.library.headers import read_header

from . import (axle_engagement, bar_holes, bar_sockets, brick_sockets, city_wheels, claw_clips, click_hinges, connector_registry, curved_sockets,
               ball_joints, headwear, minifig_body, raised_studs, rigid_assemblies, stud_cavities, tube_seats, technic_primitives)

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
    ('hinge_brick_base', 'hinge_brick_top'),
    ('hinge_plate_2', 'hinge_plate_3'), ('turntable_2_base', 'turntable_2_top'),
    ('turntable_4_base', 'turntable_4_top'), ('turntable_flat_4_base', 'turntable_flat_4_top'),
    ('ball', 'ball_socket'), ('hinge_arm_2', 'hinge_arm_3'),
    *connector_registry.PAIRS,
)))


def oblique_stud_pair(moving, anchor):
    """Opposed stud and socket in any direction, for turned or tilted assemblies.

    Upright and side pairs have their own rules; this covers the rest,
    including an upside-down stud.
    """
    return (STUD_MATES.get(moving.kind) == anchor.kind
            and dot(moving.axis, anchor.axis) <= -1 + 1e-6)


def _collar_at_mouth(pin, hole):
    """True for a pin half that reaches into a longer hole with its collar at the mouth.

    A pin's connectors run from each tip to the collar.
    """
    if pin.kind not in PIN_KINDS or hole.kind != 'pin_hole' or not parallel(pin.axis, hole.axis):
        return False
    collar = add(pin.position, scale(pin.axis, pin.length))
    mouth = add(hole.position, scale(pin.axis, hole.length / 2))
    return dist(collar, mouth) < .005


def linear_connection(moving, anchor, *, seated=True):
    """The family a shaft and what it enters make, or None.

    With seated false the two are not yet placed against each other, so only
    their kinds and lengths are judged.
    """
    shaft, bore = (moving, anchor) if moving.kind in SHAFT_KINDS else (anchor, moving)
    # A hole at an odd angle can come out a hair longer than the shaft that fits it.
    # An axle may end inside a hole; a pin, a bar and a clip span theirs, or a
    # pin goes into a longer hole up to its collar.
    long_enough = (axle_engagement.reaches(shaft, bore) if shaft.kind == 'axle'
                   else shaft.length + .01 >= bore.length > 0
                   or (shaft.kind in PIN_KINDS and (not seated or _collar_at_mouth(shaft, bore))))
    if not long_enough:
        return None
    if shaft.kind == 'axle' and bore.kind in AXLE_RECEPTACLES:
        return 'axle'
    if shaft.kind in PIN_KINDS and bore.kind == 'pin_hole':
        return 'pin'
    if shaft.kind == 'bar' and bore.kind in {'clip', bar_sockets.SOCKET}:
        return bore.kind
    if shaft.kind == 'bar' and bore.kind == 'axle_hole':
        return bar_holes.FAMILY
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
               if c.kind in {'hinge_arm_2', 'hinge_arm_3'} | connector_registry.MOUNT_KINDS}
    # A link has nothing but sockets, a castor ball nothing but itself.
    hinges |= {c.kind for c in info.connectors if c.kind in {'ball', 'ball_socket'}}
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


class Final(NamedTuple):
    """A rule's answer when no later rule may change the part."""

    info: object


def _with(info, connectors):
    return replace(info, connectors=tuple(merge((*info.connectors, *connectors)))) if connectors else info


def _source(mechanics, part_id):
    return mechanics.root / 'parts' / f'{part_id}.dat'


def _assembly_contacts(mechanics, part_id, part, info):
    canonical = mechanics.canonical_part_id(part_id)
    header = read_header(mechanics.root / 'parts' / f'{canonical}.dat')
    if not rigid_assemblies.admitted(header, part.category.casefold()):
        return info
    # Preserve native alias/move poses, not the canonical file's pose.
    return Final(replace(info, connectors=rigid_assemblies.external_contacts(mechanics, f'{part_id}.dat')))


def _figure_body(mechanics, part_id, part, info):
    body = minifig_body.connectors(mechanics.root, mechanics.service, info, part.description)
    # Body leaf contacts require explicit source evidence; heads
    # retain their existing verified standard studs.
    existing = info.connectors if minifig_body.family(part.description) == 'head' else ()
    return Final(replace(info, connectors=tuple(merge((*existing, *body)))))


def _cavity_sockets(mechanics, part_id, part, info):
    category = part.category.casefold()
    if category != 'wing' and any(underside_stud_socket(c) for c in info.connectors):
        return info
    # The flange of a bracket can extend below the mounting plate. Partial
    # cavity primitives still require the complete mesh checks.
    primitives = stud_cavities.BRACKET_BOXES if category == 'bracket' else ('box5.dat',)
    sockets = stud_cavities.underside_sockets(
        _source(mechanics, part_id), mechanics.service, info, primitives=primitives)
    if not sockets:
        return info
    combined = (*info.connectors, *sockets)
    if category == 'wing':
        combined = tuple(merge(combined))
    info = replace(info, connectors=combined)
    return info if category == 'bracket' else Final(info)


def _recessed_bracket_sockets(mechanics, part_id, part, info):
    # A partial native profile can already have all lowest-plane
    # sockets but omit the underside of an adjacent raised plate.
    return _with(info, curved_sockets.recessed_plate_sockets(mechanics.service, info))


def _brick_sockets(mechanics, part_id, part, info):
    return brick_sockets.augment(mechanics.service, info)


def _plate_sockets(mechanics, part_id, part, info):
    # Plates with downward extensions (wheel holders, pegholes,
    # raised platforms) can have genuine seats above the lowest plane.
    # Apply the same mesh proof as brackets, independently of native sockets.
    return _with(info, curved_sockets.plate_sockets(mechanics.service, info, planes="all"))


def _curved_sockets(mechanics, part_id, part, info):
    category = part.category.casefold()
    description = part.description.casefold()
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
    curved_tile = category == 'tile' and bool(search(r'\b(round|rounded|curved)\b', description))
    if not (category == 'wedge' or not underside or tube_only or recessed_only or curved_tile):
        return info
    return _with(info, curved_sockets.sockets(
        mechanics.service, info, category, tube_only=tube_only, recessed_only=recessed_only,
        deep_bottom=category == 'slope' and bool(search(r'\binverted\b', description))))


def _raised_studs(mechanics, part_id, part, info):
    return _with(info, raised_studs.connectors(mechanics.root, mechanics.service, info))


def _headwear_sockets(mechanics, part_id, part, info):
    extra = headwear.sockets(mechanics.service, info)
    # FormBlocks may settle a recessed tube down to the skirt,
    # inventing a second mounting plane. Use only source-proven
    # downward sockets in this newly enabled category.
    remaining = tuple(c for c in info.connectors if not underside_stud_socket(c))
    return replace(info, connectors=tuple(merge((*remaining, *extra))))


def _claw_clips(mechanics, part_id, part, info):
    if ('clip' not in part.description.casefold()
            or {'clip', 'bar'} <= {c.kind for c in info.connectors}):
        return info
    return _with(info, claw_clips.connectors(mechanics.service, info))


def _bar_sockets(mechanics, part_id, part, info):
    return _with(info, tuple(bar_sockets.connectors(_source(mechanics, part_id), mechanics.service, info)))


def _wide_bores(mechanics, part_id, part, info):
    bores = city_wheels.wide_bores(_source(mechanics, part_id))
    return replace(info, connectors=(*info.connectors, *bores)) if bores else info


# The rules that add source-proven connectors to each catalog category, in order.
CATEGORY_RULES = {
    'antenna': (_bar_sockets,),
    'bar': (_claw_clips, _bar_sockets),
    'bracket': (_cavity_sockets, _recessed_bracket_sockets),
    'brick': (_brick_sockets,),
    'car': (_cavity_sockets,),
    'minifig': (_assembly_contacts, _figure_body),
    'minifig accessory': (_bar_sockets,),
    'minifig headwear': (_assembly_contacts, _headwear_sockets),
    'minifig lower': (_assembly_contacts, _figure_body),
    'minifig upper': (_assembly_contacts, _figure_body),
    'plate': (_plate_sockets,),
    'slope': (_curved_sockets, _raised_studs),
    'tile': (_curved_sockets,),
    'wedge': (_curved_sockets,),
    'wheel': (_wide_bores,),
    'wing': (_cavity_sockets,),
}


def _ball_joints(mechanics, part_id, info):
    path = _source(mechanics, part_id)
    sockets = ball_joints.sockets(path)
    if sockets and ball_joints.is_link(path):
        # A link is two eyes and a thin shaft. The grid sockets read along it, and
        # the axle read from the shaft's cross section, hold nothing.
        return replace(info, connectors=sockets)
    seen = {tuple(round(v) for v in c.position) for c in info.connectors if c.kind == 'ball'}
    added = tuple(c for c in ball_joints.balls(path)
                  if tuple(round(v) for v in c.position) not in seen) + sockets
    return replace(info, connectors=(*info.connectors, *added)) if added else info


def augment_info(mechanics, part_id, part, info):
    """Preserve native connector poses and add only source-proven profiles."""
    info = connector_registry.augment(remove_roundoff(info))
    if part is not None and info.found:
        category = part.category.casefold()
        final = False
        for rule in CATEGORY_RULES.get(category, ()):
            info = rule(mechanics, part_id, part, info)
            if isinstance(info, Final):
                info, final = info.info, True
                break
        # Figure and rigid-assembly profiles replace a part's contacts on purpose.
        if not category.startswith('minifig'):
            info = tube_seats.augment(mechanics.root, mechanics.service, info)
            info = technic_primitives.augment(mechanics.root, info)
            info = bar_sockets.through_studs(mechanics.service, info)
            info = _ball_joints(mechanics, part_id, info)
        if final:
            return info
    # Wheel profiles are identified by the part itself, not by its category.
    profile = mechanics.wheel_profile(part_id)
    if profile is not None:
        kind = city_wheels.TYRE if profile.channel_radius is not None else city_wheels.RIM
        info = replace(info, connectors=(*info.connectors, profile.connector(kind)))
    pairs = mechanics.wheel_pair_connectors(part_id)
    return replace(info, connectors=(*info.connectors, *pairs)) if pairs else info
