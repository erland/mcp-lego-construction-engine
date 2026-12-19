"""Bounded rigid submodel attachment using the ordinary part-level validator."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from uuid import uuid4

from app.connect import Pose, SpatialHash

MAX_SUBMODEL_PARTS = 32
MAX_SUBMODEL_CHECKS = 64
MAX_SUBMODEL_PROPOSALS = 4096
MAX_SUBMODEL_RESULTS = 16


@dataclass(frozen=True)
class SubmodelCandidate:
    source_id: str
    source_revision: int
    anchor_id: str
    pose: Pose
    source_anchor_id: str | None = None


def validate_source(engine, parent, source):
    if not parent.pieces:
        raise ValueError('Seed the parent model before mounting a submodel')
    if not 1 <= len(source.pieces) <= MAX_SUBMODEL_PARTS:
        raise ValueError(f'Submodel must contain 1–{MAX_SUBMODEL_PARTS} pieces')
    if source.submodels:
        raise ValueError('Nested submodels are not supported yet')
    for piece in source.pieces:
        engine._part(parent, piece.part_id, piece.color)
        if engine._geometry_id(parent, piece.part_id) != engine._geometry_id(source, piece.part_id):
            raise ValueError('Submodel and parent use different geometry for the same part ID')
    stock = engine._stock(parent)
    if stock is None:
        return []
    used = engine._usage(parent, parent.pieces)
    needed = engine._usage(parent, source.pieces)
    return [{**engine._stock_fields(key), 'required': count, 'remaining': stock.get(key, 0) - used[key]}
            for key, count in sorted(needed.items()) if count > stock.get(key, 0) - used[key]]


def evaluate(engine, parent, source, pose, anchor_id, trial, group_id, source_anchor_id=None):
    """Replay the source build order while checking all parent interference.

    The first source part need not itself touch the parent. Every later
    part must retain an internal connection; at least one piece must have
    a verified external contact on the requested anchor. No pose is snapped.
    """
    ids = {p.id: uuid4().hex for p in source.pieces}
    external = set()
    internal = set()
    pieces = []
    inserted = []
    try:
        for i, original in enumerate(source.pieces):
            position = pose.compose(original.pose)
            part_id = engine._geometry_id(parent, original.part_id)
            contacts, collision, kinds, hinges = engine.mechanics.check(part_id, position, trial)
            if collision != 'verified':
                return None, 'collision' if collision == 'rejected' else 'collision_unknown'
            if i and not internal.intersection(contacts):
                return None, 'internal_contact_missing'
            # Preserve the source's supported internal contacts, not merely
            # any contact in a different place.
            if not {ids[c] for c in original.contacts}.issubset(contacts):
                return None, 'internal_contact_missing'
            if original.id == source_anchor_id and anchor_id not in contacts:
                return None, 'no_free_source_anchor_contact'
            external.update(c for c in contacts if c not in internal)
            piece = replace(original, id=ids[original.id], pose=position, contacts=contacts,
                            connection_types=kinds, hinge_angles=hinges, submodel_id=group_id)
            placed = engine.mechanics.placed(piece.id, len(parent.pieces) + i, part_id, position)
            inserted.append(piece.id)
            trial.put(placed)
            internal.add(piece.id)
            pieces.append(piece)
        if anchor_id not in external:
            return None, 'no_free_anchor_contact'
        return (pieces, sorted(external)), None
    finally:
        for instance_id in reversed(inserted):
            trial.remove(instance_id)


def search(engine, model_id, parent, source_id, source, anchor_id, source_anchor_id, placement_filter, frame_filter, limit):
    if not 1 <= limit <= MAX_SUBMODEL_RESULTS:
        raise ValueError(f'Limit must be 1–{MAX_SUBMODEL_RESULTS}')
    if frame_filter is not None and parent.reference_frame is None:
        raise ValueError('Set the parent model reference frame before using frame filters')
    shortage = validate_source(engine, parent, source)
    anchor = parent.index.get(anchor_id)
    if anchor is None:
        raise ValueError('Unknown parent anchor instance')
    moving = [p for p in source.pieces if source_anchor_id is None or p.id == source_anchor_id]
    if not moving:
        raise ValueError('Unknown submodel anchor instance')
    parent.submodel_candidates.clear()
    base = {'revision': parent.revision, 'submodel_revision': source.revision,
            'candidates': [], 'complete': True, 'truncated_by': None,
            'rejected': {}, **engine._geometry_notice(parent)}
    if shortage:
        return {**base, 'diagnostic': 'insufficient_inventory', 'inventory_shortages': shortage}
    trial = SpatialHash()
    trial.extend(parent.index.all())
    found, seen, rejected = [], set(), Counter()
    checked = proposals = filtered = 0
    truncated = None
    for part in moving:
        for proposed in engine.mechanics.proposals(engine._geometry_id(parent, part.part_id), [anchor]):
            proposals += 1
            if proposals > MAX_SUBMODEL_PROPOSALS:
                truncated = 'proposal_budget'
                break
            pose = proposed.compose(part.pose.inverse())
            key = tuple(round(v, 7) for v in pose.as_list())
            if key in seen:
                continue
            seen.add(key)
            if placement_filter is not None and not placement_filter.matches(pose):
                filtered += 1
                continue
            if frame_filter is not None:
                semantic = parent.reference_frame.pose_data(pose)
                if not frame_filter.matches(semantic['position_frame_ldu'], semantic['quarter_turns_frame']):
                    filtered += 1
                    continue
            if checked >= MAX_SUBMODEL_CHECKS:
                truncated = 'pose_budget'
                break
            checked += 1
            evaluated, reason = evaluate(engine, parent, source, pose, anchor_id, trial, None, source_anchor_id)
            if evaluated is None:
                rejected[reason] += 1
                continue
            _, contacts = evaluated
            found.append((pose, contacts))
        if truncated:
            break
    found.sort(key=lambda result: (sum(v*v for v in result[0].translation), result[0].as_list()))
    for pose, contacts in found[:limit]:
        candidate = SubmodelCandidate(source_id, source.revision, anchor_id, pose, source_anchor_id)
        placement_id = sha256(repr((model_id, parent.revision, candidate)).encode()).hexdigest()
        parent.submodel_candidates[placement_id] = candidate
        base['candidates'].append({'placement_id': placement_id, 'position_ldu': pose.translation,
            'rotation_ldraw': pose.rotation, 'quarter_turns': engine._quarter_turns(pose),
            'anchor_id': anchor_id, 'contacts': contacts, 'piece_count': len(source.pieces),
            'checks': {'collision': 'verified', 'internal_contacts': 'verified',
                       'external_contact': 'verified', 'assembly_path': 'unknown', 'physical_build': 'not_tested'},
            **(parent.reference_frame.pose_data(pose) if parent.reference_frame else {})})
    truncated = truncated or ('result_limit' if len(found) > limit else None)
    return {**base, 'complete': truncated is None, 'truncated_by': truncated,
            'rejected': dict(rejected), 'checked': checked, 'filtered_out': filtered, 'proposals_seen': min(proposals,MAX_SUBMODEL_PROPOSALS)}


def group_contact_failure(pieces):
    """Validate grouped replay; ordinary parts keep the original invariant."""
    groups = {}
    external = set()
    for piece in pieces:
        group = piece.submodel_id
        if group is None:
            continue
        members = groups.setdefault(group, set())
        if members and not members.intersection(piece.contacts):
            return piece.id, 'submodel_internal_contact_missing'
        if any(c not in members for c in piece.contacts):
            external.add(group)
        members.add(piece.id)
    for group, members in groups.items():
        if group not in external:
            return sorted(members)[0], 'submodel_external_contact_missing'
    return None


def export_lines(engine, model):
    """One MPD FILE per mounted group, with local poses and original build order."""
    def transform(pose):
        return ' '.join(f'{v + 0.0:.9g}' for v in pose.as_list())

    def piece_lines(piece, pose):
        part = engine._catalog_part(model, piece.part_id).ldraw_id
        lines = []
        if piece.part_id in model.mold_references:
            lines.append(f'0 !LEGO_ENGINE MOLD_REFERENCE {piece.part_id} {part} APPROXIMATE')
        lines.append(f'1 {piece.color} {transform(pose)} {part}.dat')
        return lines

    root = ['0 FILE model.ldr', '0 LEGO Construction Engine model']
    files = []
    groups = {}
    for piece in model.pieces:
        if piece.submodel_id:
            groups.setdefault(piece.submodel_id, []).append(piece)
    emitted = set()
    for piece in model.pieces:
        group = piece.submodel_id
        if group in emitted:
            continue
        if len(root) > 2:
            root.append('0 STEP')
        if group is None:
            root.extend(piece_lines(piece, piece.pose))
            continue
        emitted.add(group)
        filename = f'submodel-{group}.ldr'
        origin = piece.pose
        root.append(f'1 16 {transform(origin)} {filename}')
        local = ['0 FILE ' + filename, '0 LEGO Construction Engine submodel']
        inverse = origin.inverse()
        for i, member in enumerate(groups[group]):
            if i:
                local.append('0 STEP')
            local.extend(piece_lines(member, inverse.compose(member.pose)))
        files.extend(local + ['0 NOFILE'])
    return root + ['0 NOFILE'] + files
