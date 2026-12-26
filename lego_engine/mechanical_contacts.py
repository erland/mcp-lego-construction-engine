"""Exact-pose seating, connector occupancy and supported contact verification."""
from collections import OrderedDict
from dataclasses import dataclass, replace
from math import ceil

import numpy as np

from app.connect import SnapSettings, ground
from app.connect.kinds.ball import SOCKET as BALL_SOCKET, lean
from app.connect.snap import candidates, choose
from app.connect.spatial import placed_box
from app.connect.vec import dot

from . import axle_engagement, bar_sockets, brick_sockets, city_wheels, click_hinges, connector_registry, curved_sockets, minifig_body, stud_clearance
from .connector_profiles import top_stud, underside_stud_socket, side_axis, side_stud_pair, oblique_stud_pair, linear_connection, PIVOT_PAIRS

SNAP = SnapSettings(reach=0.1, ground=False)
# Connector positions are rounded to .001 LDU, so two exactly seated parts
# can differ by this much when they sit at an odd angle.
OBLIQUE_POSITION_EPSILON = .002


SHIFTED_PIECES = 256
# Parts with fewer connectors than this are not worth narrowing down.
MANY_CONNECTORS = 64
NEARBY_MARGIN = 24
_extents = OrderedDict()


def _boxes(connectors):
    """Lower and upper corners of each connector's segment."""
    start = np.array([c.position for c in connectors], dtype=float).reshape(-1, 3)
    end = start + np.array([[a * c.length for a in c.axis] for c in connectors], dtype=float).reshape(-1, 3)
    return np.minimum(start, end), np.maximum(start, end)


def _extent(piece):
    key = id(piece.model_connectors)
    if key not in _extents:
        lower, upper = _boxes(piece.model_connectors)
        long = np.array([c.length > 0 for c in piece.model_connectors])
        # Holding the tuple keeps its id.
        _extents[key] = piece.model_connectors, lower, upper, long if long.any() else None
        if len(_extents) > SHIFTED_PIECES:
            _extents.popitem(last=False)
    else:
        _extents.move_to_end(key)
    return _extents[key][1:]


def _within(lower, upper, boxes):
    found = np.zeros(len(lower), dtype=bool)
    for low, high in boxes:
        found |= np.all((lower <= high) & (upper >= low), axis=1)
    return found


def _narrowed(info, pose, near):
    """Keep only neighbor connectors that the part could touch or that decide whether one is taken.

    A baseplate has thousands of connectors and they were all indexed for every
    pose. Returns the pieces and, per narrowed piece, the original indices.
    """
    if info.shape.bounds is None or all(len(p.model_connectors) <= MANY_CONNECTORS for p in near):
        return near, {}
    box = np.array(placed_box(pose, info.shape.bounds), dtype=float)
    low, high = box[0], box[1]
    if info.connectors:
        lower, upper = _boxes([c.placed(pose) for c in info.connectors])
        low, high = np.minimum(low, lower.min(axis=0)), np.maximum(high, upper.max(axis=0))
    zone = [(low - NEARBY_MARGIN, high + NEARBY_MARGIN)]
    extents = [_extent(p) if p.model_connectors else None for p in near]
    # A bar or hole that reaches into the zone is occupied by what sits
    # anywhere along it, so that neighbourhood counts too.
    for extent in extents:
        if extent is None:
            continue
        lower, upper, long = extent
        if long is None:
            continue
        for i in np.flatnonzero(long & _within(lower, upper, zone[:1])):
            zone.append((lower[i] - 1, upper[i] + 1))
    narrowed, indices = [], {}
    for piece, extent in zip(near, extents):
        if extent is None or len(piece.model_connectors) <= MANY_CONNECTORS:
            narrowed.append(piece)
            continue
        kept = np.flatnonzero(_within(extent[0], extent[1], zone)).tolist()
        indices[piece.key] = kept
        narrowed.append(replace(piece, model_connectors=tuple(piece.model_connectors[i] for i in kept)))
    return narrowed, indices


def _original(option, held, split, indices):
    """Report a candidate with the parts' own connector indices."""
    def neighbour(key, index):
        index = split.get(key, {}).get(index, index)
        return indices[key][index] if key in indices else index

    def restore(pair):
        if pair.key is None:
            return replace(pair, held=held.get(pair.held, pair.held))
        return replace(pair, held=held.get(pair.held, pair.held), index=neighbour(pair.key, pair.index))

    def restore_block(block):
        if block.side == 'placed':
            return replace(block, index=neighbour(block.key, block.index))
        return replace(block, index=held.get(block.index, block.index))

    return replace(option, pairs=type(option.pairs)(map(restore, option.pairs)),
                   blocked=type(option.blocked)(map(restore_block, option.blocked)))
_shifted = OrderedDict()


def _moved(piece, shift):
    """The piece moved as a whole; a search asks for the same neighbours for every pose."""
    key = (id(piece), shift)
    try:
        _shifted.move_to_end(key)
    except KeyError:
        moved = replace(piece, pose=piece.pose.moved(shift),
                        model_connectors=tuple(c.moved(shift) for c in piece.model_connectors))
        _shifted[key] = piece, moved  # Holding the piece keeps its id from being reused.
        if len(_shifted) > SHIFTED_PIECES:
            _shifted.popitem(last=False)
        return moved
    return _shifted[key][1]


def _groundless_candidates(info, pose, near, registry):
    """Keep the editor's virtual ground out of physical connector occupancy."""
    # FormBlocks _Index.occupy reserves sockets on virtual ground even
    # with SnapSettings.ground=False. Shift the entire local scene away
    # from that plane, preserving all relative poses and connector indices.
    ys = [c.position[1] for piece in near for c in piece.model_connectors]
    if any(abs(y - ground.HEIGHT) <= SNAP.mate_distance for y in ys):
        shift = (0, -20 * (1 + ceil((max(ys) - ground.HEIGHT) / 20)), 0)
        pose = pose.moved(shift)
        near = [_moved(piece, shift) for piece in near]
    near, indices = _narrowed(info, pose, near)
    info, near, held, split = axle_engagement.fitted(info, pose, near)
    options = candidates(info, pose, near, registry=registry, settings=SNAP)
    if not (held or split or indices):
        return options
    return [_original(option, held, split, indices) for option in options]


def off_grid(connector):
    """True unless the connector points along a world axis in the upright or side sense."""
    return not (top_stud(connector) or underside_stud_socket(connector) or side_axis(connector.axis))


def _cleared(mechanics, info, pose, nearby, options):
    """Lift stud footprint blocks that the exact geometry shows to be free."""
    def clears(block):
        piece = nearby[block.key]
        if block.side == 'placed':
            stud = piece.model_connectors[block.index]
            other, other_pose = info, pose
            owner, owner_pose = piece.info, piece.pose
        else:
            stud = info.connectors[block.index].placed(pose)
            other, other_pose = piece.info, piece.pose
            owner, owner_pose = info, pose
        return (curved_sockets.clears_lower_stud(other, other_pose, stud)
            or stud_clearance.clears_footprint(
            stud, other, other_pose, mechanics.solids.get(other.name),
            mechanics.service.registry, SNAP.mate_distance,
            service=mechanics.service, stud_owner=owner, stud_owner_pose=owner_pose)
            or brick_sockets.clears_passive(mechanics, other, other_pose, stud, SNAP.mate_distance))

    return [replace(option, rejected=False, blocked=())
            if option.rejected and option.blocked
            and all(abs(v) <= 1e-6 for v in option.correction)
            and all(clears(block) for block in option.blocked)
            else option for option in options]


def _exact(seat, info, pose, nearby):
    """Whether the seat holds the part where it is, within the rounding its connectors allow."""
    # FormBlocks rounds transformed connector positions to 0.001 LDU.
    # Angled minifig grips use that numeric resolution, only for a
    # grip/bar-only seat. Other contacts retain the original exact gate.
    paired = bool(seat.pairs) and all(pair.key is not None for pair in seat.pairs)
    if paired and all(minifig_body.grip_pair(info.connectors[pair.held],
                                             nearby[pair.key].model_connectors[pair.index])
                      for pair in seat.pairs):
        limit = minifig_body.GRIP_POSITION_EPSILON
    elif paired and all(off_grid(info.connectors[pair.held].placed(pose))
                        or info.connectors[pair.held].kind in {'ball', BALL_SOCKET}
                        for pair in seat.pairs):
        limit = OBLIQUE_POSITION_EPSILON
    else:
        return all(abs(value) <= 1e-6 for value in seat.correction)
    return sum(value**2 for value in seat.correction) <= limit**2


@dataclass(frozen=True)
class _Contact:
    """What one paired connector of the part and its neighbour amounts to."""

    kind: str                  # how evidence names the pair
    families: tuple[str, ...]  # the connection types the placement reports
    on_top: bool = False       # the part's underside sits on the neighbour's stud
    on_side: bool = False
    hinge_angle: float | None = None


def _mated(mechanics, moving, anchor, tolerance=1e-6):
    mate = mechanics.service.registry.mate(moving, anchor)
    return mate if mate is not None and mate.residual < tolerance else None


def _contact(mechanics, moving, anchor):
    """The supported connection between two connectors, or None. The order of the families matters."""
    if underside_stud_socket(moving) and top_stud(anchor):
        return _Contact('stud', ('stud',), on_top=True)
    if top_stud(moving) and underside_stud_socket(anchor):
        return _Contact('stud', ('stud',))
    if side_stud_pair(moving, anchor):
        if _mated(mechanics, moving, anchor):
            return _Contact('side_stud', ('stud', 'side_stud'), on_side=True)
        return None
    if off_grid(anchor) and oblique_stud_pair(moving, anchor):
        if _mated(mechanics, moving, anchor, OBLIQUE_POSITION_EPSILON):
            return _Contact('stud', ('stud',), on_top=moving.kind == 'anti_stud')
        return None
    kinds = frozenset({moving.kind, anchor.kind})
    if seated := (city_wheels.WHEEL_PAIRS | minifig_body.PAIRS).get(kinds):
        return _Contact(seated, (seated,)) if _mated(mechanics, moving, anchor) else None
    if kinds in PIVOT_PAIRS:
        if not _mated(mechanics, moving, anchor, OBLIQUE_POSITION_EPSILON) or connector_registry.vetoes(moving, anchor):
            return None
        if BALL_SOCKET not in kinds:
            return _Contact('hinge', ('hinge',))
        # A slotted friction socket only lets the stem lean so far.
        socket, ball = (moving, anchor) if moving.kind == BALL_SOCKET else (anchor, moving)
        leaning = lean(socket, ball)
        return None if leaning is not None and not leaning.within else _Contact('ball', ('hinge',))
    if kind := linear_connection(moving, anchor):
        if kind == bar_sockets.SOCKET and not _mated(mechanics, moving, anchor):
            return None
        if minifig_body.grip_pair(moving, anchor):
            mate = mechanics.service.registry.mate(moving, anchor)
            if (mate is None or mate.residual > minifig_body.GRIP_POSITION_EPSILON
                    or abs(dot(moving.axis, anchor.axis)) < 1-1e-8):
                return None
        return _Contact(kind, (kind,))
    angle = click_hinges.seated_angle(mechanics.root, moving, anchor)
    return None if angle is None else _Contact('hinge', ('hinge',), hinge_angle=angle)


def verify_contacts(mechanics, info, pose, near, collision, side_anchor, top_anchor, evidence, record, matched_pairs=None):
    """Verify occupancy and supported contacts at the actual pose, not a snap suggestion."""
    # Test the actual pose, before the editor snap rounds translations for display.
    options = _groundless_candidates(info, pose, near, mechanics.service.registry)
    # Refine only exact-pose stud footprint blockers after verified solid
    # collision checks. Preserve all other connector/occupancy checks.
    nearby = {piece.key: piece for piece in near}
    if collision == 'verified':
        options = _cleared(mechanics, info, pose, nearby, options)
    seat = choose(options, settings=SNAP)
    if evidence is not None:
        evidence['connector_options'] = len(options)
        for option in options:
            if option.rejected:
                for block in option.blocked:
                    record('blocked_connectors', block.as_dict())
        evidence['seat_correction_ldu'] = None if seat is None else seat.correction
    if seat is None or not _exact(seat, info, pose, nearby):
        if evidence is not None:
            evidence['contact_check'] = 'no_seat' if seat is None else 'nonzero_correction'
        return (), collision, (), ()
    contacts, families, hinge_angles, side_contacts = set(), set(), set(), set()
    touches_top_anchor = False
    for pair in seat.pairs:
        if pair.key is None:
            continue
        moving = info.connectors[pair.held].placed(pose)
        anchor = nearby[pair.key].model_connectors[pair.index]
        contact = _contact(mechanics, moving, anchor)
        if contact is None:
            continue
        families.update(contact.families)
        touches_top_anchor |= contact.on_top and pair.key == top_anchor
        if contact.on_side:
            side_contacts.add(pair.key)
        if contact.hinge_angle is not None:
            hinge_angles.add(contact.hinge_angle)
        contacts.add(pair.key)
        if matched_pairs is not None:
            matched_pairs.add((pair.key, pair.index, pair.held))
        if evidence is not None:
            record('matched_connections', {'instance_id':pair.key, 'kind':contact.kind,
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
    return tuple(sorted(contacts)), collision, tuple(sorted(families)), tuple(sorted(hinge_angles))
