"""Replay changed or removed pieces and report whether the result holds; mutates nothing."""
from dataclasses import replace

from app.connect import SpatialHash

from . import submodels, construction_space
from .part_transform import MAX_SNAP_BRANCHES
from .placement_report import checks


def evaluate_transform(engine, model, poses):
    """One shared validator for exact and snapped final poses."""
    by_id = {p.id:p for p in model.pieces}
    edits = {instance:replace(by_id[instance], pose=pose) for instance,pose in poses.items()
             if pose != by_id[instance].pose}
    return evaluate_edits(engine, model, edits)


def evaluate_edits(engine, model, edits, *, replacement=False, removed=frozenset()):
    result = {**engine._inventory_rules.geometry_notice(model), 'revision':model.revision, 'valid':True, 'applied':False,
              'changes':[], 'diagnostic':None}
    if not edits and not removed:
        return result, None, None

    # Reuse the unchanged prefix and replay final placements in MPD order.
    # Color changes do not change geometry. Every later piece must remain
    # attached and collision-free after any geometric edit.
    trial = SpatialHash()
    rebuilt = []
    recheck = False
    # A pure removal changes no poses, so a part that loses its support may
    # still hang on one that comes later: try it again after the others.
    queue = list(model.pieces)
    while queue:
        waiting = []
        for piece in queue:
            if piece.id in removed:
                recheck = True
                continue
            order = len(rebuilt)
            updated = edits.get(piece.id, piece)
            pose = updated.pose
            if piece.id in edits and (failure := construction_space.check(engine,model,updated.part_id,pose)):
                return {**result,'valid':False,'diagnostic':{'instance_id':piece.id,'selected':True,**failure}},None,None
            if updated.part_id != piece.part_id:
                updated = replace(updated, joint_angle=None, compression=None, bend=None)
            recheck |= ((updated.part_id, pose, updated.joint_angle, updated.compression, updated.bend)
                        != (piece.part_id, piece.pose, piece.joint_angle, piece.compression, piece.bend))
            if recheck and order != 0:
                contacts, collision, kinds, hinges = engine.mechanics.check(engine._inventory_rules.piece_geometry(model, updated), pose, trial)
                if collision != 'verified' or (not contacts and updated.submodel_id is None and not updated.loose):
                    reason = ('collision' if collision == 'rejected' else 'collision_unknown'
                              if collision != 'verified' else 'no_free_contact')
                    if reason == 'no_free_contact' and removed and not edits:
                        waiting.append(piece)
                        continue
                    return {**result, 'valid':False, 'diagnostic':{
                        'instance_id':piece.id, 'reason':reason, 'selected':piece.id in edits}}, None, None
                updated = replace(updated, contacts=contacts, connection_types=kinds, hinge_angles=hinges)
            trial.put(engine.mechanics.placed(updated.id, order, engine._inventory_rules.piece_geometry(model, updated), pose))
            rebuilt.append(updated)
            if piece.id in edits:
                row = {'instance_id':piece.id,
                    'previous_position_ldu':piece.pose.translation, 'previous_rotation_ldraw':piece.pose.rotation,
                    'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
                    **({'joint_angle_deg':updated.joint_angle} if updated.joint_angle else {}),
                    **({'compression_ldu':updated.compression} if updated.compression else {}),
                    **({'bend_deg':list(updated.bend)} if updated.bend else {}),
                    **(model.reference_frame.pose_data(pose) if model.reference_frame else {}),
                    'contacts':updated.contacts, 'checks':checks(updated.connection_types)}
                if replacement:
                    row.update(previous_part_id=piece.part_id, part_id=updated.part_id,
                               previous_color=piece.color, color=updated.color)
                result['changes'].append(row)
        if waiting and len(waiting) == len([p for p in queue if p.id not in removed]):
            return {**result, 'valid':False, 'diagnostic':{'instance_id':waiting[0].id,
                    'reason':'no_free_contact', 'selected':False}}, None, None
        queue = waiting
    if model.submodels and (failure := submodels.group_contact_failure(rebuilt, model.submodels)):
        instance, reason = failure
        return {**result, 'valid':False, 'diagnostic':{'instance_id':instance, 'reason':reason,
                'selected':instance in edits}}, None, None
    return result, rebuilt, trial


def snap_transform(engine, model, targets, snaps, exact_failure):
    """Generate connector-derived alternatives in original build order.

    Branch only over explicitly snapped instances. Earlier selected parts
    are represented at their candidate poses, never their old positions.
    Every complete alternative goes through the exact final-state validator.
    """
    pieces = model.pieces
    frame = model.reference_frame
    selected = [(i,p) for i,p in enumerate(pieces) if p.id in snaps]
    poses = dict(targets)
    best_rank = None
    best = []
    ties = 0
    branches = 0
    truncated = False

    def visit(depth, distance):
        nonlocal best_rank, best, ties, branches, truncated
        if truncated or (best_rank is not None and round(distance,6) > best_rank[0]):
            return
        if depth == len(selected):
            result, rebuilt, trial = evaluate_transform(engine, model, poses)
            if not result['valid']:
                return
            before = {p.id:p for p in pieces}
            after = rebuilt if rebuilt is not None else pieces
            retained = sum(len(set(before[p.id].contacts) & set(p.contacts))
                           for p in after if p.id in targets)
            contacts = sum(len(p.contacts) for p in after if p.id in targets)
            rank = (round(distance,6), -retained, -contacts)
            adjustments = []
            for instance in snaps:
                delta = tuple(a-b for a,b in zip(frame.coordinates(poses[instance].translation),
                                                frame.coordinates(targets[instance].translation)))
                if any(abs(v) > 1e-6 for v in delta):
                    adjustments.append({'instance_id':instance, 'delta_frame_ldu':delta})
            result['snap'] = {'complete':True, 'adjustments':adjustments}
            if best_rank is None or rank < best_rank:
                best_rank, best, ties = rank, [], 0
            if rank == best_rank:
                ties += 1
                if len(best) < 4:
                    best.append((result, rebuilt, trial))
            return

        order, piece = selected[depth]
        target, snap = targets[piece.id], snaps[piece.id]
        # The seed has no mounting contact and cannot be snapped.
        prefix = [engine.mechanics.placed(p.id, i, engine._inventory_rules.piece_geometry(model, p), poses.get(p.id,p.pose))
                  for i,p in enumerate(pieces[:order])]
        candidates = {target:0.0}
        if prefix:
            for pose in engine.mechanics.proposals(engine._inventory_rules.piece_geometry(model, piece), prefix):
                d = snap.distance_squared(frame, target, pose)
                if d is not None:
                    candidates[pose] = d
                    if len(candidates) > MAX_SNAP_BRANCHES:
                        truncated = True
                        return
        index = SpatialHash()
        index.extend(prefix)
        for pose,d in sorted(candidates.items(), key=lambda item:(item[1],item[0].translation,item[0].rotation)):
            if best_rank is not None and round(distance+d,6) > best_rank[0]:
                break
            if branches >= MAX_SNAP_BRANCHES:
                truncated = True
                break
            branches += 1
            if prefix:
                contacts, collision, _, _ = engine.mechanics.check(engine._inventory_rules.piece_geometry(model, piece), pose, index)
                if (not contacts and not piece.loose) or collision != 'verified':
                    continue
            poses[piece.id] = pose
            visit(depth+1, distance+d)
        poses[piece.id] = target

    visit(0,0.0)
    if truncated:
        return {**exact_failure, 'diagnostic':{'reason':'snap_search_limit'},
                'snap':{'complete':False}}, None, None
    if not best:
        return {**exact_failure, 'snap':{'complete':True, 'adjustments':[]}}, None, None
    if ties > 1:
        return {**exact_failure, 'diagnostic':{'reason':'ambiguous_snap'},
                'snap':{'complete':True, 'alternative_count':ties},
                'alternatives':[{'changes':r['changes'], 'snap':r['snap']} for r,_,_ in best]}, None, None
    return best[0]
