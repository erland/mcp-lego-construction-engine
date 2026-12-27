"""Mirrored pairs of placements."""
from collections import Counter
from hashlib import sha256
from uuid import uuid4

from app.connect import SpatialHash

from .inventory_alternatives import substitute
from .model_state import Piece
from . import construction_space
from .symmetry import AXES, EPSILON, mesh_mirror_axes, mirror_pose
from .placement_report import checks, quarter_turns
from . import placement_search


def find_symmetric_placements(engine, model_id, expected_revision, part_id, anchor_id, *,
                              mirror_axis=None, anchor_end=None, negative_quarter_turns=None,
                              color=16, limit=8, positive_anchor_id=None, mirror_plane_frame=None, negative_constraints=None, owner=None):
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        part_id, replaced = substitute(engine, model, part_id, color, 2)
        engine._inventory_rules.part(model, part_id, color)
        if not 1 <= limit <= 64:
            raise ValueError('Limit must be between 1 and 64')
        if mirror_axis not in (None, *AXES) or anchor_end not in (None, 'min', 'max'):
            raise ValueError('Expected mirror axis x/z and optional anchor end min/max')
        if mirror_plane_frame not in (None, 'right', 'forward'):
            raise ValueError('Expected model mirror plane right/forward')
        if mirror_plane_frame is not None and mirror_axis is not None:
            raise ValueError('Choose mirror_axis or mirror_plane_frame, not both')
        if mirror_plane_frame is not None and model.reference_frame is None:
            raise ValueError('Set the model reference frame before using a model mirror plane')
        if positive_anchor_id is not None and mirror_plane_frame is None:
            raise ValueError('Separate contact anchors require mirror_plane_frame')
        if negative_constraints is not None and mirror_plane_frame is None:
            raise ValueError('Negative constraints require mirror_plane_frame')
        if negative_quarter_turns is not None and (
            not negative_quarter_turns or any(turn not in range(4) for turn in negative_quarter_turns)
        ):
            raise ValueError('Negative-side quarter turns must contain values from 0 to 3')
        anchor = model.index.get(anchor_id)
        if anchor is None:
            raise ValueError('Unknown anchor')
        positive_anchor_id = anchor_id if positive_anchor_id is None else positive_anchor_id
        if model.index.get(positive_anchor_id) is None:
            raise ValueError('Unknown positive anchor')
        if negative_constraints is not None:
            moving_bounds = engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)).shape.bounds
            references = negative_constraints.prepare(model.reference_frame, model.index, moving_bounds)
        if (shortage := engine._inventory_search_result(model, part_id, color, 2)) is not None:
            return shortage
        part_axes = mesh_mirror_axes(engine.mechanics.service, engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)).name)
        if not part_axes:
            return {'revision': model.revision, 'candidates': [], 'rejected': {},
                    'complete': False, 'truncated_by': None,
                    'diagnostic': 'no_verified_local_mirror_axis'}

        # In frame mode use the proper frame-aligned LDraw orientation;
        # forward is local -Z, so its semantic sign is reversed.
        if mirror_plane_frame is None:
            plane_pose = anchor.pose
            axis = AXES[mirror_axis or 'x']
            side_sign = along_sign = 1
        else:
            plane_pose = model.reference_frame.ldraw_pose()
            axis = 0 if mirror_plane_frame == 'right' else 2
            side_sign = 1 if axis == 0 else -1
            along_sign = -1 if axis == 0 else 1
        along = 2 - axis
        to_local = plane_pose.inverse()
        # Stage one candidate at a time in a separate index to check both
        # wheels (or other obstacles) and pair-to-pair collisions.
        trial = SpatialHash()
        trial.extend(model.index.all())
        seen = set()
        found = []
        rejected = Counter()
        checked = 0
        budget_reached = False
        for source in engine.mechanics.proposals(engine._inventory_rules.geometry_id(model, part_id), [anchor]):
            local = to_local.compose(source)
            if side_sign * local.translation[axis] >= -EPSILON:
                continue
            if negative_quarter_turns is not None and quarter_turns(local) not in negative_quarter_turns:
                continue
            constraint_result = None
            if negative_constraints is not None:
                constraint_result = negative_constraints.evaluate(model.reference_frame, source, moving_bounds, references)
                if constraint_result is None:
                    continue
            for part_axis in part_axes:
                reflected = mirror_pose(local, axis, part_axis)
                other = plane_pose.compose(reflected)
                key = (source, other)
                if key in seen:
                    continue
                seen.add(key)
                if checked == placement_search.MAX_POSES:
                    budget_reached = True
                    break
                checked += 1
                seats = verify_pair(engine, model, part_id, color, key, (anchor_id, positive_anchor_id), trial, len(model.pieces), rejected)
                if seats is not None:
                    coordinate = along_sign * local.translation[along]
                    distance = coordinate if anchor_end == 'min' else -coordinate if anchor_end == 'max' else abs(coordinate)
                    found.append((distance, key, seats, constraint_result))
            if budget_reached:
                break
        found.sort(key=lambda row: (row[0], row[1][0].as_list(), row[1][1].as_list()))
        candidates = []
        for _, poses, seats, constraint_result in found[:limit]:
            key = repr((model_id, model.revision, part_id, color, anchor_id, positive_anchor_id, mirror_plane_frame, poses)).encode()
            pair_id = sha256(key).hexdigest()
            model.pair_candidates[pair_id] = seats
            candidates.append({'pair_id': pair_id, 'placements': [
                {'position_ldu': p.pose.translation, 'rotation_ldraw': p.pose.rotation,
                 'quarter_turns': quarter_turns(p.pose),
                 **(model.reference_frame.pose_data(p.pose) if model.reference_frame else {}),
                 'anchor_id': contact_anchor, 'contacts': p.contacts,
                 'checks': checks(p.connection_types)}
                for p, contact_anchor in zip(seats, (anchor_id, positive_anchor_id))
            ]})
            if constraint_result is not None:
                candidates[-1]['negative_constraints'] = constraint_result
        return {**({'substituted_part': replaced} if replaced else {}),
                **engine._inventory_rules.geometry_notice(model), **engine._inventory_rules.reference_fields(model, part_id),
            'revision': model.revision, 'candidates': candidates, 'rejected': dict(rejected),
                'complete': not budget_reached and len(found) <= limit,
                'truncated_by': 'pair_budget' if budget_reached else 'result_limit' if len(found) > limit else None,
                'diagnostic': None, 'mirror_plane_frame': mirror_plane_frame}


def verify_pair(engine, model, part_id, color, poses, anchor_ids, trial, order, rejected):
    seats = []
    try:
        for pose, anchor_id in zip(poses, anchor_ids):
            if failure := construction_space.check(engine,model,part_id,pose):
                rejected[failure['reason']] += 1
                return None
            contacts, collision, kinds, hinge_angles = engine.mechanics.check(engine._inventory_rules.geometry_id(model, part_id), pose, trial)
            if collision != 'verified':
                rejected['collision' if collision == 'rejected' else 'collision_unknown'] += 1
                return None
            if anchor_id not in contacts:
                rejected['no_free_anchor_contact'] += 1
                return None
            piece = Piece(uuid4().hex, part_id, color, pose, contacts, kinds, hinge_angles)
            trial.put(engine.mechanics.placed(piece.id, order + len(seats), engine._inventory_rules.geometry_id(model, part_id), pose))
            seats.append(piece)
        return tuple(seats)
    finally:
        for piece in seats:
            trial.remove(piece.id)


def add_placement_pair(engine, model_id, expected_revision, pair_id, *, owner=None, include_change_summary=False):
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        seats = model.pair_candidates.get(pair_id)
        if seats is None:
            raise ValueError('Unknown placement pair at this revision')
        engine._inventory_rules.require_inventory(model, seats[0].part_id, seats[0].color, len(seats))
        for p in seats:
            if failure := construction_space.check(engine,model,p.part_id,p.pose):
                raise ValueError(f'Construction space: {failure}')
        placed = [engine.mechanics.placed(p.id, len(model.pieces) + i, engine._inventory_rules.piece_geometry(model, p), p.pose)
                  for i, p in enumerate(seats)]
        try:
            model.index.extend(placed)
        except Exception:
            for piece in placed:
                model.index.remove(piece.key)
            raise
        model.pieces.extend(seats)
        return {'instance_ids': [p.id for p in seats], **engine._inventory_rules.geometry_notice(model), **engine._registry.changed(model_id, model),
                **({'change_summary':engine._addition_summary(seats)} if include_change_summary else {})}
