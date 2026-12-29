"""Bounded rigid submodel attachment using the ordinary part-level validator."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from uuid import uuid4

from app.connect import Pose, SpatialHash

from .placement_report import quarter_turns
from . import joints, posed

from . import construction_space

MAX_SUBMODEL_PARTS = 32
# LEGO Renderer accepts at most 32 FILE levels, including the main model.
MAX_SUBMODEL_DEPTH = 31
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
    requirements: object = None


def validate_source(engine, parent, source):
    if not parent.pieces:
        raise ValueError('Seed the parent model before mounting a submodel')
    if not 1 <= len(source.pieces) <= MAX_SUBMODEL_PARTS:
        raise ValueError(f'Submodel must contain 1–{MAX_SUBMODEL_PARTS} pieces')
    if any(len(tuple(lineage(source.submodels, group))) >= MAX_SUBMODEL_DEPTH
           for group in source.submodels):
        raise ValueError(f'Submodel hierarchy may contain at most {MAX_SUBMODEL_DEPTH} mounted levels')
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


def evaluate(engine, parent, source, pose, anchor_id, trial, group_id, source_anchor_id=None, required=None):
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
    missing = set(range(len(required.rows))) if required is not None else set()
    try:
        for i, original in enumerate(source.pieces):
            position = pose.compose(original.pose)
            if failure := construction_space.check(engine,parent,original.part_id,position):
                return None,failure['reason']
            part_id = engine._inventory_rules.piece_geometry(parent, original)
            pairs = set()
            contacts, collision, kinds, hinges = engine.mechanics.check(
                part_id, position, trial, **({'matched_pairs': pairs} if original.id in
                                             (required.moving() if required else ()) else {}))
            if pairs:
                missing -= required.matched(original.id, pairs)
            if collision != 'verified':
                return None, 'collision' if collision == 'rejected' else 'collision_unknown'
            # A nested group's first piece may attach through a later member.
            if i and original.submodel_id is None and not internal.intersection(contacts):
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
        if missing:
            return None, 'required_connector_missing'
        return (pieces, sorted(external)), None
    finally:
        for instance_id in reversed(inserted):
            trial.remove(instance_id)


def proposed_poses(engine, parent, part, anchor, required):
    """Poses that bring one draft part to the parent.

    With requirements, only towards the connectors they name, so the check
    budget is not spent elsewhere on the parent.
    """
    geometry = engine._geometry_id(parent, part.part_id)
    if required is None:
        yield from engine.mechanics.proposals(geometry, [anchor])
        return
    for source, target, index, _ in required.addresses:
        if source != part.id:
            continue
        placed = parent.index.get(target)
        only = replace(placed, model_connectors=(placed.model_connectors[index],))
        yield from engine.mechanics.proposals(geometry, [only], include_reverse=True)


def search(engine, model_id, parent, source_id, source, anchor_id, source_anchor_id, placement_filter, frame_filter, limit,
           required=None):
    if not 1 <= limit <= MAX_SUBMODEL_RESULTS:
        raise ValueError(f'Limit must be 1–{MAX_SUBMODEL_RESULTS}')
    if frame_filter is not None and parent.reference_frame is None:
        raise ValueError('Set the parent model reference frame before using frame filters')
    shortage = validate_source(engine, parent, source)
    anchor = parent.index.get(anchor_id)
    if anchor is None:
        raise ValueError('Unknown parent anchor instance')
    moving = [p for p in source.pieces if source_anchor_id is None or p.id == source_anchor_id]
    if required is not None:
        moving = [p for p in source.pieces if p.id in required.moving()]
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
        for proposed in proposed_poses(engine, parent, part, anchor, required):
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
            evaluated, reason = evaluate(engine, parent, source, pose, anchor_id, trial, None, source_anchor_id,
                                         required)
            if evaluated is None:
                rejected[reason] += 1
                continue
            _, contacts = evaluated
            found.append((pose, contacts))
        if truncated:
            break
    found.sort(key=lambda result: (sum(v*v for v in result[0].translation), result[0].as_list()))
    for pose, contacts in found[:limit]:
        candidate = SubmodelCandidate(source_id, source.revision, anchor_id, pose, source_anchor_id, required)
        placement_id = sha256(repr((model_id, parent.revision, candidate)).encode()).hexdigest()
        parent.submodel_candidates[placement_id] = candidate
        base['candidates'].append({'placement_id': placement_id, 'position_ldu': pose.translation,
            'rotation_ldraw': pose.rotation, 'quarter_turns': quarter_turns(pose),
            'anchor_id': anchor_id, 'contacts': contacts, 'piece_count': len(source.pieces),
            **({'connector_requirements': required.report()} if required else {}),
            'checks': {'collision': 'verified', 'internal_contacts': 'verified',
                       'external_contact': 'verified', 'assembly_path': 'unknown', 'physical_build': 'not_tested'},
            **(parent.reference_frame.pose_data(pose) if parent.reference_frame else {})})
    truncated = truncated or ('result_limit' if len(found) > limit else None)
    return {**base, 'complete': truncated is None, 'truncated_by': truncated,
            'rejected': dict(rejected), 'checked': checked, 'filtered_out': filtered, 'proposals_seen': min(proposals,MAX_SUBMODEL_PROPOSALS)}


def lineage(groups, group):
    """IDs from the immediate group up to its enclosing mounted root."""
    while group is not None:
        yield group
        group = groups[group].get('parent_submodel_id')


def remap_groups(groups, ids, parent=None):
    """Copy group metadata and remap all internal hierarchy references."""
    result = {}
    for group, details in groups.items():
        new = dict(details)
        old_parent = details.get('parent_submodel_id')
        new_parent = ids[old_parent] if old_parent is not None else parent
        if new_parent is not None:
            new['parent_submodel_id'] = new_parent
        else:
            new.pop('parent_submodel_id', None)
        result[ids[group]] = new
    return result


def group_memberships(groups, pieces):
    members = {}
    for piece in pieces:
        for group in lineage(groups, piece.submodel_id):
            members.setdefault(group, []).append(piece)
    return members


def subtree(groups, group):
    return {key for key in groups if group in lineage(groups, key)}


def group_contact_failure(pieces, groups):
    """Check each assembly in its own build context, not only the outer root.

    A group's direct parts must attach in order and each nested group must
    attach to earlier parts of its immediate enclosing assembly. A contact
    to the world outside an enclosing group cannot substitute for that.
    """
    memberships = group_memberships(groups, pieces)
    member_ids = {group: {p.id for p in members} for group, members in memberships.items()}
    for group, members in memberships.items():
        parent = groups[group].get('parent_submodel_id')
        context = member_ids[parent] if parent is not None else None
        seen = set()
        external = False
        for piece in members:
            contacts = set(piece.contacts)
            if piece.submodel_id == group and seen and not seen.intersection(contacts):
                return piece.id, 'submodel_internal_contact_missing'
            outside = contacts - member_ids[group]
            if outside and (context is None or outside.intersection(context)):
                external = True
            seen.add(piece.id)
        if not external:
            return members[0].id, 'submodel_external_contact_missing'
    return None


def export_lines(engine, model):
    """Emit one MPD FILE per group, preserving interleaved local build order."""
    def transform(pose):
        return ' '.join(f'{v + 0.0:.9g}' for v in pose.as_list())

    def piece_lines(piece, pose):
        part = engine._catalog_part(model, piece.part_id).ldraw_id
        lines = []
        if piece.part_id in model.mold_references:
            reference = model.mold_references[piece.part_id]
            if reference.get('rendered_decoration') == 'omitted':
                lines.append(f'0 !LEGO_ENGINE PRINT_REFERENCE {piece.part_id} {part} APPROXIMATE DECORATION_OMITTED')
            else:
                lines.append(f'0 !LEGO_ENGINE MOLD_REFERENCE {piece.part_id} {part} APPROXIMATE')
        if piece.compression or piece.bend:
            info = engine.mechanics.info(posed.geometry_id(part, None, piece.compression, piece.bend))
            lines.append(f'0 !LEGO_ENGINE COMPRESSED {part} {piece.compression:g}' if piece.compression
                         else f'0 !LEGO_ENGINE BENT {part} {piece.bend[0]:g} {piece.bend[1]:g}')
            lines.extend(f'1 {piece.color} {transform(world)} {child.name}'
                         for child, world in joints.drawn(info, pose))
        elif piece.joint_angle:
            info = engine.mechanics.info(joints.geometry_id(part, piece.joint_angle))
            lines.append(f'0 !LEGO_ENGINE JOINT {part} {piece.joint_angle:g}')
            lines.extend(f'1 {piece.color} {transform(world)} {child.name}'
                         for child, world in joints.bodies(info, pose))
        else:
            lines.append(f'1 {piece.color} {transform(pose)} {part}.dat')
        return lines

    memberships = group_memberships(model.submodels, model.pieces)
    files = []

    def emit(group, pieces, origin=None):
        filename = 'model.ldr' if group is None else f'submodel-{group}.ldr'
        lines = ['0 FILE ' + filename, '0 LEGO Construction Engine ' + ('model' if group is None else 'submodel')]
        files.append(lines)
        emitted = set()
        inverse = origin.inverse() if origin else None
        previous_step = None
        for piece in pieces:
            # Find the direct child of this context, even for deep leaves.
            path = list(lineage(model.submodels, piece.submodel_id))
            child = None
            if piece.submodel_id != group:
                child = path[-1] if group is None else path[path.index(group)-1]
            if child in emitted:
                continue
            current_step = piece.build_step_id if child is None else None
            if len(lines) > 2 and (current_step is None or current_step != previous_step):
                lines.append('0 STEP')
            previous_step = current_step
            local = inverse.compose(piece.pose) if inverse else piece.pose
            if child is None:
                lines.extend(piece_lines(piece, local))
            else:
                emitted.add(child)
                lines.append(f'1 16 {transform(local)} submodel-{child}.ldr')
                emit(child, memberships[child], piece.pose)
        lines.append('0 NOFILE')

    emit(None, model.pieces)
    return [line for section in files for line in section]
