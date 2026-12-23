"""Centred rigid group transforms and bounded connector-derived translations."""
from math import isfinite

from app.connect.spatial import placed_box

from .edit_validation import evaluate_transform
from .part_transform import SnapTransform
from .submodels import MAX_SUBMODEL_CHECKS, MAX_SUBMODEL_PROPOSALS


def resolve_pivot(model, members, transform):
    pivot = next((p for p in members if p.id == transform.pivot_instance_id), None)
    if transform.pivot_instance_id is not None and pivot is None:
        raise ValueError('Pivot instance must belong to the mounted submodel')
    pivot = pivot or members[0]
    # Explicit reference member without a local point preserves its origin.
    if any(transform.angles) and transform.pivot_instance_id is None and transform.pivot_local_ldu is None:
        inverse = pivot.pose.inverse()
        boxes = [placed_box(inverse.compose(p.pose), model.index.get(p.id).shape.bounds)
                 for p in members]
        if any(box is None or any(not isfinite(v) for side in box for v in side) for box in boxes):
            raise ValueError('Group geometry has no finite bounds; provide pivot_local_ldu explicitly')
        bounds = (tuple(min(box[0][i] for box in boxes) for i in range(3)),
                  tuple(max(box[1][i] for box in boxes) for i in range(3)))
        transform = transform.with_geometry_center(bounds)
    return pivot, transform


def evaluate(engine, model, members, pivot, target):
    """Apply one rigid delta; replay using the shared exact validator."""
    delta = target.compose(pivot.pose.inverse())
    poses = {} if target == pivot.pose else {p.id: delta.compose(p.pose) for p in members}
    result, rebuilt, trial = evaluate_transform(engine, model, poses)
    if result['valid'] and result['changes']:
        member_ids = {p.id for p in members}
        replayed = {p.id:p for p in rebuilt if p.id in member_ids}
        for p in members:
            if not (set(p.contacts) & member_ids).issubset(replayed[p.id].contacts):
                return {**result, 'valid':False, 'changes':[],
                        'diagnostic':{'reason':'submodel_internal_contact_changed','instance_id':p.id}}, None, None
    return result, rebuilt, trial


def search(engine, model, members, pivot, target, snap):
    """Generate one translation per external connector fit, not per member.

    The target orientation is never altered. Only earlier nonmembers may
    supply the group's required external contact. Every candidate replays
    the complete assembly, including nested groups and later dependents.
    """
    frame = model.reference_frame
    member_ids = {p.id for p in members}
    delta = target.compose(pivot.pose.inverse())
    anchors, candidates = [], {}
    proposals = checked = 0

    def metadata(complete, **extra):
        return {'complete':complete, 'axes':snap.axes, 'max_distance_ldu':snap.max_distance_ldu,
                'proposals_seen':proposals, 'checked':checked, **extra}

    for p in model.pieces:
        if p.id not in member_ids:
            anchors.append(model.index.get(p.id))
            continue
        requested = delta.compose(p.pose)
        for proposed in engine.mechanics.proposals(engine._geometry_id(model,p.part_id), anchors):
            if proposals >= MAX_SUBMODEL_PROPOSALS:
                return [], metadata(False, truncated_by='proposal_budget')
            proposals += 1
            distance = snap.distance_squared(frame, requested, proposed)
            if distance is None or distance <= 1e-12:
                continue
            shift = tuple(a-b for a,b in zip(proposed.translation,requested.translation))
            key = tuple(round(v,7) for v in shift)
            candidates.setdefault(key,(distance,target.moved(shift)))

    best, best_rank, ties = [], None, 0
    for distance,candidate in sorted(candidates.values(),key=lambda entry:(round(entry[0],6),entry[1].translation)):
        if best_rank is not None and round(distance,6) > best_rank[0]:
            break
        if checked >= MAX_SUBMODEL_CHECKS:
            return [], metadata(False, truncated_by='pose_budget')
        checked += 1
        result, rebuilt, trial = evaluate(engine,model,members,pivot,candidate)
        if not result['valid']:
            continue
        before = {p.id:p for p in members}
        after = [p for p in (rebuilt if rebuilt is not None else model.pieces) if p.id in member_ids]
        retained = sum(len((set(before[p.id].contacts) & set(p.contacts))-member_ids) for p in after)
        contacts = sum(len(set(p.contacts)-member_ids) for p in after)
        rank = (round(distance,6),-retained,-contacts)
        if best_rank is None or rank < best_rank:
            best, best_rank, ties = [], rank, 0
        if rank == best_rank:
            ties += 1
            if len(best) < 4:
                best.append((candidate,result,rebuilt,trial))
    return best, metadata(True, alternative_count=ties)


def correct(engine, model, members, transform):
    """Resolve the requested correction, optionally suggest or snap as a unit."""
    frame = model.reference_frame
    pivot, transform = resolve_pivot(model,members,transform)
    target = transform.pose(frame,pivot.pose)
    result, rebuilt, trial = evaluate(engine,model,members,pivot,target)
    final = target

    def exact(candidate):
        return {'pivot_instance_id':pivot.id, **transform.exact_fields(frame,pivot.pose,candidate.translation)}

    def adjustment(candidate):
        return tuple(a-b for a,b in zip(frame.coordinates(candidate.translation),frame.coordinates(target.translation)))

    snap = transform.snap
    if not result['valid'] and (snap is not None or (
            any(transform.angles) and transform.translate_frame_ldu is None and transform.translate_studs is None)):
        best, info = search(engine,model,members,pivot,target,
                            snap or SnapTransform(axes=['right','up','forward']))
        if snap is None:
            result['suggestion_search'] = info
            if len(best) == 1:
                result['suggested_transform'] = exact(best[0][0])
            elif best:
                result['suggested_alternatives'] = [exact(item[0]) for item in best]
        elif len(best) == 1:
            final,result,rebuilt,trial = best[0]
            result['snap'] = {**info,'delta_frame_ldu':adjustment(final)}
        else:
            result['snap'] = info
            if not info['complete']:
                result['diagnostic'] = {'reason':'snap_search_limit'}
            elif best:
                result['diagnostic'] = {'reason':'ambiguous_snap'}
                result['alternatives'] = [{'resolved_transform':exact(item[0]),'delta_frame_ldu':adjustment(item[0])}
                                          for item in best]
    elif result['valid'] and snap is not None:
        result['snap'] = {'complete':True,'delta_frame_ldu':(0,0,0)}
    if result['valid'] and snap is not None:
        result['resolved_transform'] = exact(final)
    result['pivot_instance_id'] = pivot.id
    if any(transform.angles):
        point = transform.pivot_local_ldu or (0,0,0)
        result.update(pivot_local_ldu=point, previous_pivot_position_ldu=pivot.pose.point(point))
        if result['valid']:
            result['pivot_position_ldu'] = final.point(point)
    return result,rebuilt,trial
