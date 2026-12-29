"""Verified placements for one part: filtering, ranking and search budgets."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from heapq import nsmallest
from itertools import islice, zip_longest
from math import isfinite, dist

from app.connect import Pose

from .inventory_alternatives import substitute
from .model_state import Piece
from . import construction_space, connector_requirements as connector_rules, gear_mesh, search_diagnostics
from .mechanics import ROTATIONS, ProposalKind
from .placement_ranking import EligiblePlacement, PlacementRanking
from .model_frame import FrameFilter
from .placement_intent import AnchorIntent
from .connector_requirements import ConnectorRequirements
from .relative_constraints import PlacementPreferences, RelativeConstraints
from .placement_validation import (PlacementFilter, PositionPreference, PreparedPlacementFilters, mechanical_rejection)
from .placement_report import checks, quarter_turns

MAX_POSES = 256
MAX_PREFERENCE_PROPOSALS = 16384
MAX_DIAGNOSTIC_SUGGESTIONS = 3


@dataclass(frozen=True)
class SearchOptions:
    """What a placement must satisfy, and how verified placements are ranked."""

    side_studs_only: bool = False
    placement_filter: PlacementFilter | None = None
    anchor_intent: AnchorIntent | None = None
    frame_filter: FrameFilter | None = None
    constraints: RelativeConstraints | None = None
    preferences: PlacementPreferences | None = None
    position_preference: PositionPreference | None = None
    construction_region: str | None = None
    connector_requirements: ConnectorRequirements | None = None


def _unconnectable(engine, model, part_id, anchors):
    """Say so when no connector of the part fits one on the parts it may build on."""
    geometry = engine._inventory_rules.geometry_id(model, part_id)
    if next(engine.mechanics.proposals(geometry, anchors), None) is not None:
        return {}
    return {'diagnostic': 'no_compatible_connectors',
            'connector_kinds': {
                'part': sorted({c.kind for c in engine.mechanics.info(geometry).connectors}),
                'anchors': sorted({c.kind for a in anchors for c in a.info.connectors})}}


def find_placements(engine, model_id, expected_revision, part_id, color=16, anchor_id=None, limit=20, *,
                    side_studs_only=False, placement_filter=None, anchor_intent=None, frame_filter=None, constraints=None, preferences=None, owner=None,
                    diagnostic_target=None, diagnostic_radius=40, construction_region=None, _pose_budget=None,
                    position_preference=None, suggestion_radius_ldu=24,
                    _proposal_budget=None, _candidate_sink=None, connector_requirements=None, diagnostic_limit=0):
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        if not isfinite(suggestion_radius_ldu) or not 0 <= suggestion_radius_ldu <= 80:
            raise ValueError('Suggestion radius must be between 0 and 80 LDU')
        search_diagnostics.validate_budget(diagnostic_limit, search_diagnostics.MAX_EXAMPLES, 'diagnostic_limit')
        samples = search_diagnostics.RejectionSamples(diagnostic_limit) if diagnostic_limit else None
        part_id, replaced = substitute(engine, model, part_id, color)
        options = SearchOptions(
            side_studs_only=side_studs_only, placement_filter=placement_filter, anchor_intent=anchor_intent,
            frame_filter=frame_filter, constraints=constraints, preferences=preferences,
            position_preference=position_preference, construction_region=construction_region,
            connector_requirements=connector_requirements)
        result = search(engine, model_id, model, part_id, color, anchor_id, limit, options,
                        diagnostic_target=diagnostic_target, diagnostic_radius=diagnostic_radius,
                        pose_budget=_pose_budget, proposal_budget=_proposal_budget,
                        candidate_sink=_candidate_sink, rejection_samples=samples)
        # Only a completed failed exact-origin search gets a separate, bounded
        # advisory retry. Never relax other hard requirements or cache these poses.
        if (suggestion_radius_ldu and diagnostic_target is None and _pose_budget is None
                and _proposal_budget is None and _candidate_sink is None and result.get('complete')
                and not result['candidates'] and 'search' in result):
            suggest_nearby_origin(engine, model_id, model, part_id, color, anchor_id,
                                  options, suggestion_radius_ldu, result)
        if samples is not None:
            def diagnose(pose):
                return engine.diagnose_placement(model_id, expected_revision, part_id, color,
                    position_ldu=pose.translation, rotation_ldraw=pose.rotation, anchor_id=anchor_id,
                    side_studs_only=side_studs_only, placement_filter=placement_filter, frame_filter=frame_filter,
                    constraints=constraints, anchor_intent=anchor_intent, construction_region=construction_region,
                    connector_requirements=connector_requirements, owner=owner,
                    diagnostic_blocker_budget=search_diagnostics.SAMPLE_EXTRA_COLLISION_CHECKS)
            origin = None
            if result.get('relaxed_filter') == 'position_ldu':
                origin = placement_filter.position_ldu
            elif result.get('relaxed_filter') == 'position_frame_ldu':
                origin = tuple(model.reference_frame.origin_ldu[i] + sum(v*axis[i] for v,axis in
                    zip(frame_filter.position, model.reference_frame.vectors)) for i in range(3))
            info = engine.mechanics.info(engine._geometry_id(model,part_id))
            profile = search_diagnostics.profile_summary(engine.mechanics, info, part_id in model.mold_references)
            result['explanation'] = search_diagnostics.explain_search(
                result, samples, diagnose, profile, model.reference_frame, origin)
            result['explanation']['anchor_profiles'] = search_diagnostics.anchor_profiles(
                engine.mechanics, model, profile, anchor_id, connector_requirements)
        if replaced:
            result['substituted_part'] = replaced
        return result


def suggest_nearby_origin(engine, model_id, model, part_id, color, anchor_id, options, radius, result):
    raw, frame = options.placement_filter, options.frame_filter
    raw_position = raw.position_ldu if raw else None
    frame_position = frame.position if frame else None
    # If both coordinate constraints are present do not guess which to relax.
    if (raw_position is None) == (frame_position is None):
        return
    position = raw_position if raw_position is not None else frame_position
    if any(v is None for v in position):
        return
    if raw_position is not None:
        options = replace(options, placement_filter=replace(raw, position_ldu=None))
    else:
        reference = model.reference_frame
        position = tuple(reference.origin_ldu[i] + sum(v*axis[i] for v,axis in
            zip(position, reference.vectors)) for i in range(3))
        options = replace(options, frame_filter=replace(frame, position=None))
    nearby = search(engine, model_id, model, part_id, color, anchor_id, MAX_DIAGNOSTIC_SUGGESTIONS, options,
                    diagnostic_target=Pose.from_ldraw(position, ROTATIONS[0]), diagnostic_radius=radius)
    result['suggestions'] = nearby.pop('candidates')
    result['suggestion_search'] = nearby
    result['relaxed_filter'] = 'position_ldu' if raw_position is not None else 'position_frame_ldu'


def _spread_shaft_directions(found):
    """Take shaft placements in turn from each place and direction, so a cut keeps them all.

    Otherwise the quarter turns of one place fill the limit, and the rest of a
    long axle or a hole at another angle, as on 32015, is never offered. Ranking
    holds within each place, and stud placements keep their places.
    """
    queues = {}
    for result in found:
        proposal = result[0].proposal
        if proposal.kind is ProposalKind.LINEAR:
            turned = tuple(round(abs(value), 2) for value in proposal.pose.rotation)
            place = tuple(round(value, 1) for value in proposal.pose.translation)
            queues.setdefault((place, turned), []).append(result)
    turns = iter([result for row in zip_longest(*queues.values()) for result in row if result is not None])
    return [next(turns) if result[0].proposal.kind is ProposalKind.LINEAR else result for result in found]


def _candidate_row(model, options, identified, option, contacts, connection_types, hinge_angles, connector_report):
    pose = option.proposal.pose
    row = {**identified, 'position_ldu': pose.translation,
           'quarter_turns': quarter_turns(pose), 'rotation_ldraw': pose.rotation,
           'contacts': contacts, 'checks': checks(connection_types), 'hinge_angles_deg': hinge_angles}
    if connector_report is not None:
        row['connector_requirements'] = connector_report
    if option.anchor_alignment is not None:
        row['anchor_alignment'] = option.anchor_alignment
    if option.constraints is not None:
        row['constraints'] = option.constraints
    if options.position_preference is not None:
        row['position_distance_ldu'] = options.position_preference.distance(model.reference_frame, pose)
    if options.preferences is not None:
        row['preference_rank'] = option.preference_rank
    if model.reference_frame is not None:
        row.update(model.reference_frame.pose_data(pose))
    return row


def requested_positions(frame, options, diagnostic_target):
    """LDraw positions the caller named, so that a long shaft also offers them."""
    def from_frame(position):
        if frame is None or position is None:
            return None
        found = list(frame.origin_ldu)
        known = [False] * 3
        for value, axis in zip(position, frame.vectors):
            i = max(range(3), key=lambda i: abs(axis[i]))
            if value is not None:
                found[i] += value * axis[i]
                known[i] = True
        return tuple(v if k else None for v, k in zip(found, known))

    raw, semantic, preference = options.placement_filter, options.frame_filter, options.position_preference
    wanted = [raw.position_ldu if raw else None,
              from_frame(semantic.position) if semantic else None,
              preference.raw if preference else None,
              from_frame(preference.semantic) if preference else None,
              diagnostic_target.translation if diagnostic_target is not None else None]
    return tuple(tuple(position) for position in wanted if position is not None)


@dataclass(frozen=True)
class _Restrictions:
    """The anchors to build from and what a proposed pose must pass before mechanics."""

    anchors: object
    filters: PreparedPlacementFilters
    required: object
    space: object
    region: object
    space_active: bool  # Whether the model's construction space restricts this search.
    space_bounds: object
    moving_bounds: object

    def rejection(self, frame, pose):
        """The first filter the pose fails, with the alignment and constraints it has if it passes."""
        matched = self.filters.evaluate(pose)
        if matched.failed:
            return matched.failed[0], matched
        if self.space_active and (failure := construction_space.violation(
                self.space, frame, pose, self.space_bounds, self.region)):
            return failure['reason'], matched
        if self.required is not None and not self.required.may_match(pose):
            return 'required_connectors', matched
        return None, matched


@dataclass
class _Tally:
    """What a search looked at and turned down."""

    rejected: Counter
    filtered_by: Counter
    samples: object
    proposals_seen: int = 0
    checked: int = 0
    budget_reached: bool = False
    proposal_budget_reached: bool = False

    def filtered(self, reason, pose):
        self.filtered_by[reason] += 1
        if self.samples is not None:
            self.samples.observe('filter', reason, pose)

    def refused(self, reason, pose):
        self.rejected[reason] += 1
        if self.samples is not None:
            self.samples.observe('mechanical', reason, pose)


def _restrictions(engine, model, part_id, anchor_id, anchors, options):
    filters = PreparedPlacementFilters.prepare(
        model.reference_frame, model.index,
        lambda: engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)), anchor_id,
        side_studs_only=options.side_studs_only, placement_filter=options.placement_filter,
        frame_filter=options.frame_filter, anchor_intent=options.anchor_intent, constraints=options.constraints)
    required = connector_rules.prepare(engine.mechanics, model, engine._inventory_rules, part_id,
                options.connector_requirements, anchor_id=anchor_id, side_studs_only=options.side_studs_only,
                top_anchor=filters.top_anchor)
    if required is not None and anchor_id is None:
        target_ids = {row.target_instance_id for row in required.guard.requirements}
        anchors = [a for a in anchors if a.key in target_ids]
    region = construction_space.prepare(model,options.construction_region)
    space = model.construction_space
    space_active = space is not None and (space.envelope is not None or space.reserved or region is not None)
    space_bounds = engine.mechanics.info(engine._geometry_id(model,part_id)).shape.bounds if space_active else None
    moving_bounds = None
    if options.preferences is not None:
        moving_bounds = engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)).shape.bounds
        options.preferences.prepare(model.reference_frame, moving_bounds)
    return _Restrictions(anchors, filters, required, space, region, space_active, space_bounds, moving_bounds)


def _eligible(engine, model, part_id, options, restrictions, tally, *, budget, shared_budget,
              diagnostic_target, diagnostic_radius, prune):
    """The proposed poses that pass every filter, counted as they are drawn."""
    proposals = engine.mechanics.typed_proposals(
        engine._inventory_rules.geometry_id(model, part_id), restrictions.anchors,
        side_studs_only=options.side_studs_only, include_reverse=restrictions.filters.top_anchor is None,
        wanted=requested_positions(model.reference_frame, options, diagnostic_target),
        # The bounds filter below still decides; this only skips what it would refuse.
        **({'box': options.placement_filter.bounds_ldu} if prune else {}))
    if shared_budget:
        # No uncounted look-ahead in a shared multi-part budget.
        proposals = islice(proposals, budget)
    for proposal in proposals:
        pose = proposal.pose
        # Preserve the existing single-part ranked look-ahead.
        if not shared_budget and budget is not None and tally.proposals_seen == budget:
            tally.proposal_budget_reached = True
            break
        tally.proposals_seen += 1
        if shared_budget and tally.proposals_seen == budget:
            # Conservative at the exact cap: exhaustion is not known.
            tally.proposal_budget_reached = True
        if diagnostic_target is not None and dist(pose.translation, diagnostic_target.translation) > diagnostic_radius:
            tally.filtered('diagnostic_radius', pose)
            continue
        reason, matched = restrictions.rejection(model.reference_frame, pose)
        if reason:
            tally.filtered(reason, pose)
            continue
        preference_rank = () if options.preferences is None else options.preferences.rank(
            model.reference_frame, pose, restrictions.moving_bounds)
        yield EligiblePlacement(proposal, matched.anchor_alignment, matched.constraints, preference_rank)


def _verified(engine, model, part_id, ranked, anchor_id, options, restrictions, tally, pose_budget, with_evidence,
              checks=None, ranking=None, enough=None):
    """The placements that are mechanically valid, within the budget of checks."""
    required, found = restrictions.required, []
    last = None  # The distance at which the caller had enough.
    for option in ranked:
        pose = option.proposal.pose
        # Equally distant places are all tried, so the choice among them stands.
        if last is not None and ranking.target_key(pose) != last:
            break
        if tally.checked == pose_budget:
            tally.budget_reached = True
            break
        tally.checked += 1
        trace = {} if with_evidence else None
        side_anchor = anchor_id if options.side_studs_only else None
        top_anchor = restrictions.filters.top_anchor
        # Only a plain check depends on nothing but the pose, so only that is reused.
        plain = checks is not None and required is None and trace is None and side_anchor is top_anchor is None
        result = checks.get(pose) if plain else None
        if result is None:
            result = connector_rules.verify(
                engine.mechanics, engine._inventory_rules.geometry_id(model, part_id), pose, model.index, required,
                side_anchor=side_anchor, top_anchor=top_anchor, evidence=trace)
            if plain:
                checks[pose] = result
        (contacts, collision, connection_types, hinge_angles), connector_report = result
        reason = mechanical_rejection(contacts, collision, connection_types, anchor_id,
                                      options.side_studs_only, evidence=trace)
        if reason:
            tally.refused(reason, pose)
        elif connector_report is not None and not connector_report['satisfied']:
            tally.refused('required_connector_missing', pose)
        else:
            found.append((option, contacts, connection_types, hinge_angles, connector_report))
            if enough is not None and last is None and enough(pose):
                last = ranking.target_key(pose)
    return found


def _candidates(model_id, model, part_id, color, options, restrictions, ranking, found, *, diagnostic_target, sink):
    """Rows for the answer. A search that is not a diagnosis also keeps each pose so it can be mounted."""
    guard = restrictions.required.guard if restrictions.required is not None else None
    candidates = []
    for option, contacts, connection_types, hinge_angles, connector_report in found:
        pose = option.proposal.pose
        identity = (model_id, model.revision, part_id, color, pose)
        key = repr(identity if guard is None else (*identity, guard)).encode()
        candidate_id = sha256(key).hexdigest()
        if diagnostic_target is None:
            (model.candidates if sink is None else sink)[candidate_id] = Piece(
                candidate_id, part_id, color, pose, contacts, connection_types, hinge_angles, connector_guard=guard)
        identified = ({'placement_id': candidate_id} if diagnostic_target is None
                      else {'distance_ldu': ranking.target_key(pose)[0]})
        candidates.append(_candidate_row(model, options, identified, option, contacts, connection_types,
                                         hinge_angles, connector_report))
    return candidates


def _add_meshes(engine, model, part_id, candidates):
    """Say which mounted gears each proposed place of a toothed part engages."""
    info = engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id))
    placed = [model.index.get(p.id) for p in model.pieces]
    for row in candidates:
        pose = Pose(tuple(row['rotation_ldraw']), tuple(row['position_ldu']))
        meshes = gear_mesh.partners(engine.mechanics, info, pose, placed)
        if meshes is None:
            return
        row['meshes_with'] = meshes


def _outcome(candidates, tally, verified, limit, pose_budget, proposal_budget):
    """Why the answer may be incomplete, and what the search looked at."""
    cut = verified > limit
    reasons = [reason for reason, active in (
        ('pose_budget', tally.budget_reached), ('proposal_budget', tally.proposal_budget_reached),
        ('result_limit', cut)) if active]
    exhausted = not tally.budget_reached and not tally.proposal_budget_reached
    return {
        'candidates': candidates, 'rejected': dict(tally.rejected),
        'filtered_out': sum(tally.filtered_by.values()),
        'complete': exhausted and not cut,
        'truncated_by': reasons[0] if reasons else None,
        'search': {
            'proposals_seen': tally.proposals_seen, 'filtered_by': dict(tally.filtered_by),
            'checked': tally.checked, 'verified': verified,
            'pose_budget': pose_budget,
            'proposal_budget': proposal_budget,
            'truncation_reasons': reasons,
        },
        **({'diagnostic': ('search_incomplete' if not exhausted
                           else 'all_proposals_filtered' if tally.proposals_seen and not tally.checked
                           else 'no_verified_placement')} if not candidates else {}),
    }


def search(engine, model_id, model, part_id, color=16, anchor_id=None, limit=20, options=SearchOptions(), *,
           diagnostic_target=None, diagnostic_radius=40, pose_budget=None, proposal_budget=None,
           candidate_sink=None, rejection_samples=None, anchors_override=None, max_results=64, checks=None,
           prune=False, enough=None):
    """Search an authorized current or isolated trial model; caller holds lock.

    checks holds results by pose from earlier searches for this part against the
    same mounted pieces; the caller keeps it apart for anything else.
    prune generates only stud seats inside the filter's bounds, which leaves the
    result as it is but counts fewer filtered proposals. enough(pose) is asked
    about each verified pose, nearest first; once true, the search ends after
    the poses as near as that one.
    """
    engine._inventory_rules.part(model, part_id, color)
    if options.frame_filter is not None and model.reference_frame is None:
        raise ValueError('Set the model reference frame before using frame filters')
    if not model.pieces:
        raise ValueError('Seed the model before searching')
    if not 1 <= limit <= max_results:
        raise ValueError(f'Limit must be between 1 and {max_results}')
    if anchor_id is None:
        anchors = model.index.all() if anchors_override is None else anchors_override
    else:
        anchor = model.index.get(anchor_id)
        if anchor is None:
            raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
        anchors = [anchor]
    restrictions = _restrictions(engine, model, part_id, anchor_id, anchors, options)
    if (shortage := engine._inventory_search_result(model, part_id, color, 1)) is not None:
        return shortage
    if options.position_preference is not None:
        options.position_preference.validate_frame(model.reference_frame)
    ranked_search = options.preferences is not None or diagnostic_target is not None or options.position_preference is not None
    shared_budget = proposal_budget is not None
    if not shared_budget and (ranked_search or restrictions.space_active or restrictions.required is not None):
        proposal_budget = MAX_PREFERENCE_PROPOSALS
    pose_budget = MAX_POSES if pose_budget is None else pose_budget
    ranking = PlacementRanking(model.reference_frame, options.position_preference, diagnostic_target)
    tally = _Tally(Counter(), Counter(), rejection_samples)

    ranked = _eligible(engine, model, part_id, options, restrictions, tally, budget=proposal_budget,
                       shared_budget=shared_budget, diagnostic_target=diagnostic_target,
                       diagnostic_radius=diagnostic_radius, prune=prune)
    # Consider the most promising eligible poses before spending the
    # expensive mechanical-check budget; bounded heap, stable ties.
    if ranked_search:
        ranked = nsmallest(pose_budget + 1, ranked, key=ranking.precheck_key)
    found = _verified(engine, model, part_id, ranked, anchor_id, options, restrictions, tally, pose_budget,
                      with_evidence=diagnostic_target is not None, checks=checks,
                      ranking=ranking, enough=enough)
    found.sort(key=lambda result: ranking.verified_key(result[0], len(result[1])))
    if len(found) > limit:
        found = _spread_shaft_directions(found)
    candidates = _candidates(model_id, model, part_id, color, options, restrictions, ranking, found[:limit],
                             diagnostic_target=diagnostic_target, sink=candidate_sink)
    _add_meshes(engine, model, part_id, candidates)
    outcome = _outcome(candidates, tally, len(found), limit, pose_budget, proposal_budget)
    if outcome.get('diagnostic') == 'no_verified_placement' and not tally.proposals_seen:
        outcome.update(_unconnectable(engine, model, part_id, restrictions.anchors))
    return {
        **engine._inventory_rules.geometry_notice(model), **engine._inventory_rules.reference_fields(model, part_id),
        'revision': model.revision,
        **outcome,
    }
