"""Opt-in bounded explanation of search observations, not a second validator."""
from math import isclose

from app.connect.spatial import placed_box

from .connector_inspection import describe_profile, profile_identity
from .mechanics import ROTATIONS
from .placement_intent import REGION_EDGES, ALIGNMENT_TOLERANCE_LDU
from .relative_constraints import feature, frame_bounds

MAX_EXAMPLES = 6
MAX_EXTRA_COLLISION_CHECKS = 32
SAMPLE_EXTRA_COLLISION_CHECKS = 8
MAX_CONNECTOR_OBSERVATIONS = 4
OBSERVATION_MATE_BUDGET = 256
MAX_ANCHOR_PROFILES = 8


def validate_budget(value, maximum, name):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f'{name} must be an integer between 0 and {maximum}')


class RejectionSamples:
    """Keep the first actual rejected proposal per stage/reason, at bounded cost."""
    def __init__(self, limit):
        self.limit = limit
        self.groups = {'filter': {}, 'mechanical': {}}

    def observe(self, stage, reason, pose):
        group = self.groups[stage]
        if len(group) < self.limit:
            group.setdefault(reason, pose)

    def selected(self):
        # Alternate stages to avoid a popular filter hiding all mechanical evidence.
        count = 0
        rows = [iter([(stage, reason, pose) for reason, pose in group.items()])
                for stage, group in self.groups.items()]
        while rows and count < self.limit:
            for row in rows[:]:
                item = next(row, None)
                if item is None:
                    rows.remove(row)
                    continue
                yield item
                count += 1
                if count == self.limit:
                    return


def profile_summary(mechanics, info, approximate=False):
    connectors, version, status = profile_identity(mechanics, info)
    return {'status': 'approximate' if approximate else status,
            'profile_version': version, 'geometry_id': info.name,
            'connector_count': len(connectors),
            'kinds': sorted({c.kind for _, c in connectors})}


def anchor_profiles(mechanics, model, source, anchor_id, requirements):
    """Report scoped registry kind compatibility, not actual placement viability."""
    ids = {r['target_instance_id'] if isinstance(r,dict) else r.target_instance_id for r in requirements} if requirements else None
    if anchor_id is not None:
        ids = {anchor_id}
    pieces = [p for p in model.pieces if ids is None or p.id in ids]
    rows = []
    registry = mechanics.service.registry
    for p in pieces[:MAX_ANCHOR_PROFILES]:
        placed = model.index.get(p.id)
        profile = profile_summary(mechanics,placed.info,p.part_id in model.mold_references)
        compatible = sorted({(a,b) for a in source['kinds'] for b in profile['kinds'] if registry.pair(a,b)})
        rows.append({'instance_id':p.id, **profile, 'compatible_kind_pairs':compatible,
                     'kind_compatibility':('unknown' if source['status']!='identified' or profile['status']!='identified'
                         else 'compatible_kinds_present' if compatible else 'no_registered_compatible_kinds')})
    return {'profiles':rows,'truncated':len(pieces)>len(rows)}


def connector_observations(mechanics, model, result, source_info, pose, requirements, approximate_source=False):
    """Reuse versioned inspection for a small subset of blocked/requested connectors."""
    requested = [(r.target_instance_id,int(r.target_connector_id[1:])-1,'placed')
                 for r in requirements or ()]
    blocks = [(b['placement'],b['connector'],b['side']) for b in result.get('evidence',{}).get('blocked_connectors',[])]
    keys = list(dict.fromkeys(requested+blocks))
    rows = []
    for instance,index,side in keys[:MAX_CONNECTOR_OBSERVATIONS]:
        if side == 'placed':
            part = model.index.get(instance)
            if part is None:
                continue
            piece = next(p for p in model.pieces if p.id==instance)
            profile = describe_profile(mechanics,part.info,pose=part.pose,instance_id=instance,index=model.index,
                                       approximate=piece.part_id in model.mold_references,connector_indices={index},
                                       mate_budget=OBSERVATION_MATE_BUDGET)
        else:
            profile = describe_profile(mechanics,source_info,pose=pose,approximate=approximate_source,
                                       connector_indices={index},mate_budget=OBSERVATION_MATE_BUDGET)
        if profile['connectors']:
            rows.append({'side':side,'related_instance_id':instance,**profile['connectors'][0]})
    return {'observations':rows,'truncated':len(keys)>MAX_CONNECTOR_OBSERVATIONS,
            'basis':'registry_mating_not_placement_validation','mate_check_budget_per_observation':OBSERVATION_MATE_BUDGET}


def _position_details(actual, target, bounds, tolerance):
    details = {}
    if target is not None:
        errors = [None if t is None else a-t for a,t in zip(actual,target)]
        details['position'] = {'actual_ldu':actual, 'requested_ldu':target, 'deviation_ldu':errors,
                               'tolerance_ldu':tolerance,
                               'matched':all(e is None or abs(e)<=tolerance for e in errors)}
    if bounds is not None:
        errors = [a-lo if a<lo else a-hi if a>hi else 0 for a,lo,hi in zip(actual,*bounds)]
        details['bounds'] = {'actual_ldu':actual, 'requested_ldu':bounds,
                             'deviation_ldu':errors, 'matched':not any(errors)}
    return details


def filter_details(filters, pose):
    """Report actual numeric values; decisions remain with PreparedPlacementFilters."""
    result = {}
    raw = filters.placement_filter
    if raw is not None:
        details = _position_details(pose.translation,raw.position_ldu,raw.bounds_ldu,raw.position_tolerance_ldu)
        if raw.quarter_turns is not None:
            turn = ROTATIONS.index(pose.rotation) if pose.rotation in ROTATIONS else None
            details['quarter_turns'] = {'actual':turn,'requested':raw.quarter_turns,'matched':turn in raw.quarter_turns}
        if raw.rotation_ldraw is not None:
            details['rotation_ldraw'] = {'actual':pose.rotation,'requested':raw.rotation_ldraw,
                'max_element_deviation':max(abs(a-b) for a,b in zip(pose.rotation,raw.rotation_ldraw)),
                'matched':all(isclose(a,b,rel_tol=0,abs_tol=1e-6) for a,b in zip(pose.rotation,raw.rotation_ldraw))}
        result['ldraw'] = details
    if filters.frame_filter is not None:
        f = filters.frame_filter
        data = filters.frame.pose_data(pose)
        details = _position_details(data['position_frame_ldu'],f.position,f.bounds,f.tolerance)
        if f.turns is not None:
            turn = data['quarter_turns_frame']
            details['quarter_turns'] = {'actual':turn,'requested':f.turns,'matched':turn in f.turns}
        result['frame'] = details
    if filters.anchor_intent is not None:
        intent = filters.anchor_intent
        local = filters.anchor_inverse.compose(pose)
        turn = ROTATIONS.index(local.rotation) if local.rotation in ROTATIONS else None
        details = {'position_anchor_ldu':local.translation,'quarter_turns_anchor':turn,
                   'requested_quarter_turns':intent.quarter_turns,'requested_top_region':intent.top_region}
        if intent.top_region is not None:
            bounds = placed_box(local,filters.moving_bounds)
            lo,hi = filters.anchor_bounds
            moving_lo,moving_hi = bounds
            details['center_offset_xz_ldu'] = [(moving_lo[i]+moving_hi[i]-lo[i]-hi[i])/2 for i in (0,2)]
            details['edge_deviations_ldu'] = [
                {'axis':axis,'end':end,'deviation_ldu':bounds[end][axis]-filters.anchor_bounds[end][axis]}
                for end,axis in REGION_EDGES[intent.top_region]]
            details['outside_anchor_xz_ldu'] = [max(lo[i]-moving_lo[i],moving_hi[i]-hi[i],0) for i in (0,2)]
            details['tolerance_ldu'] = ALIGNMENT_TOLERANCE_LDU
        details['matched'] = intent.evaluate(pose,filters.anchor_inverse,filters.anchor_bounds,filters.moving_bounds) is not None
        result['anchor'] = details
    if filters.constraints is not None:
        c = filters.constraints
        relations = []
        for r, reference in zip(c.relations,filters.references):
            actual = feature(filters.frame,pose,filters.moving_bounds,r.axis,r.moving_feature)-reference
            error = actual-r.offset_ldu
            relations.append({**r.model_dump(),'actual_offset_ldu':actual,'deviation_ldu':error,
                              'matched':abs(error)<=r.tolerance_ldu})
        details = {'relations':relations}
        if c.orientation:
            lo,hi = frame_bounds(filters.frame,pose,filters.moving_bounds)
            right,forward = hi[0]-lo[0],hi[2]-lo[2]
            actual = None if abs(right-forward)<=.01 else 'longitudinal' if forward>right else 'transverse'
            details['orientation'] = {'actual':actual,'requested':c.orientation,'matched':actual==c.orientation}
        result['constraints'] = details
    return result


def correction(suggestion, origin, frame):
    value = {'position_ldu':suggestion['position_ldu'], 'rotation_ldraw':suggestion['rotation_ldraw'],
             'delta_ldu':[a-b if b is not None else None for a,b in zip(suggestion['position_ldu'],origin)]}
    if frame is not None and all(x is not None for x in origin):
        current = frame.coordinates(origin)
        value['delta_frame_ldu'] = [a-b for a,b in zip(suggestion['position_frame_ldu'],current)]
    return value


def explain_search(result, samples, diagnose, profile, frame, origin):
    search = result.get('search', {})
    reasons = search.get('truncation_reasons', [])
    # Result limit means additional successful results, not an exhausted work budget.
    budget_exhausted = any(x in reasons for x in ('pose_budget','proposal_budget'))
    if result.get('diagnostic') == 'insufficient_inventory':
        outcome = 'insufficient_inventory'
    elif result['candidates']:
        outcome = 'verified_placements'
    elif budget_exhausted:
        outcome = 'search_incomplete'
    elif not search.get('proposals_seen'):
        outcome = 'no_proposals'
    else:
        outcome = result.get('diagnostic','no_verified_placement')
    examples = [{'stage':stage,'search_reason':reason,'diagnosis':diagnose(pose)}
                for stage,reason,pose in samples.selected()]
    actions = []
    if budget_exhausted:
        actions.append('narrow_anchor_or_search_region')
    if search.get('filtered_by'):
        actions.append('review_hard_requirements')
    if result.get('rejected'):
        actions.append('inspect_rejected_pose_evidence')
    if outcome == 'no_proposals' or profile['status'] != 'identified':
        actions.append('inspect_connector_profiles_and_anchor')
    if outcome == 'insufficient_inventory':
        actions.append('review_available_inventory')
    if not result['candidates'] and result.get('suggestions'):
        actions.append('review_origin_change_before_resubmitting')
    advisory = []
    if origin is not None:
        for suggestion in result.get('suggestions', []):
            advisory.append({**correction(suggestion,origin,frame),
                             'requires_explicit_filter_change':result.get('relaxed_filter')})
    return {'outcome':outcome,'work_budget_exhausted':budget_exhausted,
            'source_profile':profile,'example_limit':samples.limit,'examples':examples,
            'examples_are_representative_not_exhaustive':True,
            'extra_collision_checks_per_example':SAMPLE_EXTRA_COLLISION_CHECKS,
            'next_actions':actions,'advisory_corrections':advisory}
