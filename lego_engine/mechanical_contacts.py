"""Exact-pose seating, connector occupancy and supported contact verification."""
from dataclasses import replace

from app.connect import SnapSettings
from app.connect.snap import candidates, choose
from app.connect.vec import dot

from . import bar_sockets, brick_sockets, city_wheels, click_hinges, curved_sockets, minifig_body, stud_clearance
from .connector_profiles import top_stud, underside_stud_socket, side_stud_pair, linear_connection

SNAP = SnapSettings(reach=0.1, ground=False)


def verify_contacts(mechanics, info, pose, near, collision, side_anchor, top_anchor, evidence, record, matched_pairs=None):
    """Verify occupancy and supported contacts at the actual pose, not a snap suggestion."""
    # Test the actual pose, before the editor snap rounds translations for display.
    options = candidates(info, pose, near, registry=mechanics.service.registry, settings=SNAP)
    # Refine only exact-pose stud footprint blockers after verified solid
    # collision checks. Preserve all other connector/occupancy checks.
    nearby = {piece.key: piece for piece in near}
    if collision == 'verified':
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
        elif top_stud(moving) and underside_stud_socket(anchor):
            kinds.add('stud')
            pair_kind = 'stud'
        elif side_stud_pair(moving, anchor):
            mate = mechanics.service.registry.mate(moving, anchor)
            if mate is None or mate.residual >= 1e-6:
                continue
            kinds.update(('stud', 'side_stud'))
            pair_kind = 'side_stud'
            side_contacts.add(pair.key)
        elif seated_family := (city_wheels.WHEEL_PAIRS | minifig_body.PAIRS).get(frozenset({moving.kind, anchor.kind})):
            mate = mechanics.service.registry.mate(moving, anchor)
            if mate is None or mate.residual >= 1e-6:
                continue
            kinds.add(seated_family)
            pair_kind = seated_family
        elif kind := linear_connection(moving, anchor):
            if kind == bar_sockets.SOCKET:
                mate = mechanics.service.registry.mate(moving, anchor)
                if mate is None or mate.residual >= 1e-6:
                    continue
            if minifig_body.grip_pair(moving,anchor):
                mate = mechanics.service.registry.mate(moving,anchor)
                if (mate is None or mate.residual > minifig_body.GRIP_POSITION_EPSILON
                        or abs(dot(moving.axis,anchor.axis)) < 1-1e-8):
                    continue
            kinds.add(kind)
            pair_kind = kind
        elif (angle := click_hinges.seated_angle(mechanics.root, moving, anchor)) is not None:
            kinds.add('hinge')
            pair_kind = 'hinge'
            hinge_angles.add(angle)
        else:
            continue
        contacts.add(pair.key)
        if matched_pairs is not None:
            matched_pairs.add((pair.key, pair.index, pair.held))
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
