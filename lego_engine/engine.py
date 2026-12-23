"""State and construction contract shared by local MCP clients."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from heapq import nsmallest
from itertools import islice
from math import isfinite, dist
from uuid import uuid4

from app.connect import Pose, SpatialHash
from app.connect.vec import determinant, dot

from .model_inventory import ModelInventory
from .model_state import Model, ModelRegistry, Piece
from . import joint_edit, submodels, submodel_transform, build_steps, construction_options, step_search, construction_space, swing
from .mechanics import FORMBLOCKS_COMMIT, ROTATIONS, Mechanics
from .placement_intent import geometry
from .placement_ranking import EligiblePlacement, PlacementRanking
from . import connector_requirements as connector_rules, search_diagnostics
# Keep the existing public imports from engine stable.
from .placement_validation import (PlacementFilter, PositionLDU, RotationLDraw,
                                   PreparedPlacementFilters, mechanical_rejection, PositionPreference)
from .model_frame import ModelFrame
from .part_transform import MAX_CHANGES, MAX_SNAP_BRANCHES, SnapTransform
from .symmetry import AXES, EPSILON, mesh_mirror_axes, mirror_pose

MAX_POSES = 256
MAX_PREFERENCE_PROPOSALS = 16384
MAX_DIAGNOSTIC_SUGGESTIONS = 3


class Engine:
    def __init__(self, mechanics: Mechanics, storage=None):
        self.mechanics = mechanics
        self._inventory_rules = ModelInventory(mechanics)
        self._registry = ModelRegistry(mechanics, self._inventory_rules, storage)

    @property
    def models(self):
        return self._registry.models

    @property
    def storage(self):
        return self._registry.storage

    @property
    def lock(self):
        return self._registry.lock

    def create_model(self, allowed_parts=None, *, inventory=None, color_inventory=None, name=None, owner=None,
                     allow_mold_references=None, catalog_database=None):
        return self._registry.create_model(allowed_parts, inventory=inventory, color_inventory=color_inventory,
            name=name, owner=owner, allow_mold_references=allow_mold_references, catalog_database=catalog_database)

    @staticmethod
    def _snapshot(model):
        return ModelRegistry.snapshot(model)

    def _restore(self, owner, revision, snapshot):
        return self._registry.restore(owner, revision, snapshot)

    def _model(self, model_id, expected_revision=None, *, owner=None):
        return self._registry.get(model_id, expected_revision, owner=owner)

    def list_models(self, limit=32, offset=0, *, owner=None):
        return self._registry.list_models(limit, offset, owner=owner)

    def rename_model(self, model_id, expected_revision, name, *, owner=None):
        return self._registry.rename_model(model_id, expected_revision, name, owner=owner)

    def set_model_frame(self, model_id, expected_revision, frame, *, owner=None):
        return self._registry.set_model_frame(model_id, expected_revision, frame, owner=owner)

    def set_construction_space(self, model_id, expected_revision, space, *, owner=None):
        """Replace or clear model-wide geometric policy atomically."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            space = construction_space.ConstructionSpace.model_validate(space) if space is not None else None
            if space is not None and model.reference_frame is None:
                raise ValueError('Set the model reference frame before construction space')
            result = {'revision':model.revision,'valid':True,'applied':False}
            if model.construction_space == space:
                return result
            count, violations = 0, []
            if space is not None:
                for piece in model.pieces:
                    bounds = model.index.get(piece.id).shape.bounds
                    failure = construction_space.violation(space,model.reference_frame,piece.pose,bounds)
                    if failure:
                        count += 1
                        if len(violations)<16:
                            violations.append({'instance_id':piece.id,**failure})
            if count:
                return {**result,'valid':False,'violation_count':count,'violations':violations}
            model.construction_space = space
            return {**result,**self._registry.changed(model_id,model),'applied':True,
                    'construction_space':space.model_dump(mode='json') if space is not None else None}

    def duplicate_model(self, model_id, expected_revision, *, owner=None):
        return self._registry.duplicate_model(model_id, expected_revision, owner=owner)

    def copy_revision(self, model_id, source_revision, *, owner=None):
        return self._registry.copy_revision(model_id, source_revision, owner=owner)

    def restore_revision(self, model_id, expected_revision, source_revision, *, owner=None):
        return self._registry.restore_revision(model_id, expected_revision, source_revision, owner=owner)

    def delete_model(self, model_id, expected_revision, *, owner=None):
        return self._registry.delete_model(model_id, expected_revision, owner=owner)

    @staticmethod
    def _geometry_id(model, part_id):
        return ModelInventory.geometry_id(model, part_id)

    def _catalog_part(self, model, part_id):
        return self._inventory_rules.catalog_part(model, part_id)

    @staticmethod
    def _reference_fields(model, part_id):
        return ModelInventory.reference_fields(model, part_id)

    @staticmethod
    def _geometry_notice(model):
        return ModelInventory.geometry_notice(model)

    @staticmethod
    def _stock_fields(key):
        return ModelInventory.stock_fields(key)

    @staticmethod
    def _stock(model):
        return ModelInventory.stock(model)

    def _usage(self, model, pieces):
        return self._inventory_rules.usage(model, pieces)

    def list_model_revisions(self, model_id, *, owner=None, limit=21, before_revision=None):
        return self._registry.list_revisions(model_id, owner=owner, limit=limit, before_revision=before_revision)

    def list_portal_models(self, limit=32, offset=0, *, owner=None):
        return self._registry.list_portal_models(limit, offset, owner=owner)

    def mounted_submodel_view(self, model_id, group_id, *, owner=None, expected_revision=None,
                              historical_revision=None):
        """Read the actual mounted group from one authorized parent snapshot."""
        snapshot = self.inspect_model(model_id,owner=owner,expected_revision=expected_revision,
                                      historical_revision=historical_revision)
        groups = {g['submodel_id']:g for g in snapshot.get('submodels',[])}
        selected = groups.get(group_id)
        if selected is None:
            raise ValueError('Unknown mounted submodel')
        ids = set(selected['instance_ids'])
        pieces = [p for p in snapshot['pieces'] if p['instance_id'] in ids]
        descendants = submodels.subtree(groups,group_id) - {group_id}
        counts = Counter((p['part_id'],p['color']) for p in pieces)
        return {'model_id':model_id,'model_name':snapshot.get('name'),'revision':snapshot['revision'],
                'group':selected,'parent_group':groups.get(selected.get('parent_submodel_id')),
                'submodels':[g for key,g in groups.items() if key in descendants],
                'pieces':pieces,'bom':[{'part_id':part,'color':color,'quantity':count}
                                       for (part,color),count in sorted(counts.items())]}

    def model_details(self, model_id, *, owner=None, historical_revision=None):
        with self.lock:
            model = (self._registry.get(model_id, owner=owner) if historical_revision is None else
                     self._registry.get_revision(model_id, historical_revision, owner=owner))
            return {'model_id': model_id, 'name': model.name, 'revision': model.revision,
                    'piece_count': len(model.pieces), 'bom': self._inventory_rules.bom(model),
                    'inventory': self._inventory_rules.inventory(model), 'inventory_mode': self._inventory_rules.inventory_mode(model),
                    **({'mold_references': model.mold_references} if model.mold_references else {}),
                    **({'draft_origin':model.draft_origin} if model.draft_origin is not None else {}),
                    **({'submodels': self._submodel_rows(model)} if model.submodels else {}),
                    **({'construction_space':model.construction_space.model_dump(mode='json')} if model.construction_space is not None else {}),
                    'allowed_parts': None if model.allowed is None else sorted(model.allowed)}

    def _part(self, model, part_id, color):
        return self._inventory_rules.part(model, part_id, color)

    def _validate_color(self, color, *, physical=False):
        return self._inventory_rules.validate_color(color, physical=physical)

    def _inventory_search_result(self, model, part_id, color, required):
        shortage = self._inventory_rules.inventory_shortage(model, part_id, color, required)
        if shortage is None:
            return None
        return {**self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id), 'revision': model.revision, 'candidates': [], 'rejected': {}, 'filtered_out': 0,
                'complete': True, 'truncated_by': None,
                'diagnostic': 'insufficient_inventory', 'inventory': shortage}

    def list_parts(self, model_id, query='', category=None, limit=32, offset=0, *,
                   required_connections=None, min_size_ldu=None, max_size_ldu=None,
                   allow_horizontal_rotation=True, minimum_quantity=None, color=None, owner=None):
        with self.lock:
            model = self._model(model_id, owner=owner)
            return self._inventory_rules.list_parts(model, query, category, limit, offset,
                required_connections=required_connections, min_size_ldu=min_size_ldu,
                max_size_ldu=max_size_ldu, allow_horizontal_rotation=allow_horizontal_rotation,
                minimum_quantity=minimum_quantity, color=color)

    def _append(self, model_id, model, part_id, color, pose, contacts=(), connection_types=(), hinge_angles=(), *, include_change_summary=False):
        if failure := construction_space.check(self,model,part_id,pose):
            raise ValueError(f'Construction space: {failure}')
        piece = Piece(uuid4().hex, part_id, color, pose, contacts, connection_types, hinge_angles)
        placed = self.mechanics.placed(piece.id, len(model.pieces), self._inventory_rules.geometry_id(model, part_id), pose)
        model.index.put(placed)
        model.pieces.append(piece)
        return {'instance_id': piece.id, **self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id), **self._registry.changed(model_id, model),
                **({'change_summary':self._addition_summary([piece])} if include_change_summary else {})}

    @staticmethod
    def _addition_summary(pieces):
        return {'added':[{'instance_id':p.id,'part_id':p.part_id,'color':p.color,
                         'position_ldu':p.pose.translation,'rotation_ldraw':p.pose.rotation,
                         'contacts':p.contacts} for p in pieces]}

    @staticmethod
    def _submodel_rows(model):
        members = submodels.group_memberships(model.submodels, model.pieces)
        # Build order, not JSON object order (PostgreSQL JSONB can reorder keys).
        return [{'submodel_id': group, **model.submodels[group], 'piece_count': len(pieces),
                 'instance_ids': [p.id for p in pieces]}
                for group, pieces in members.items()]

    def create_submodel(self, model_id, expected_revision, name=None, *, owner=None):
        return self._registry.create_submodel(model_id, expected_revision, name, owner=owner)

    def find_submodel_placements(self, model_id, expected_revision, submodel_id, submodel_revision,
                                 anchor_id, *, source_anchor_id=None, placement_filter=None, frame_filter=None, limit=8, owner=None):
        with self.lock:
            if model_id == submodel_id:
                raise ValueError('Cannot mount a model on itself')
            parent = self._registry.get(model_id, expected_revision, owner=owner)
            source = self._registry.get(submodel_id, submodel_revision, owner=owner)
            return submodels.search(self, model_id, parent, submodel_id, source, anchor_id,
                                    source_anchor_id, placement_filter, frame_filter, limit)

    def add_submodel(self, model_id, expected_revision, placement_id, *, owner=None):
        """Atomically mount a revision-bound, independently validated copy."""
        with self.lock:
            parent = self._registry.get(model_id, expected_revision, owner=owner)
            candidate = parent.submodel_candidates.get(placement_id)
            if candidate is None:
                raise ValueError('Unknown submodel placement at this revision; search again')
            source = self._registry.get(candidate.source_id, candidate.source_revision, owner=owner)
            if submodels.validate_source(self, parent, source):
                raise ValueError('Insufficient parent inventory for submodel')
            if parent.index.get(candidate.anchor_id) is None:
                raise ValueError('Unknown parent anchor instance')
            group_id = uuid4().hex
            trial = SpatialHash()
            trial.extend(parent.index.all())
            evaluated, reason = submodels.evaluate(self, parent, source, candidate.pose,
                                                candidate.anchor_id, trial, group_id, candidate.source_anchor_id)
            if evaluated is None:
                raise ValueError(f'Submodel placement no longer passes validation: {reason}')
            pieces, contacts = evaluated
            groups = {key: uuid4().hex for key in source.submodels}
            steps = {step: uuid4().hex for step in dict.fromkeys(
                p.build_step_id for p in source.pieces if p.build_step_id)}
            pieces = [replace(piece, submodel_id=groups.get(original.submodel_id, group_id),
                              build_step_id=steps.get(original.build_step_id))
                      for original, piece in zip(source.pieces, pieces)]
            for i, piece in enumerate(pieces):
                trial.put(self.mechanics.placed(piece.id, len(parent.pieces)+i,
                          self._inventory_rules.geometry_id(parent, piece.part_id), piece.pose))
            parent.pieces.extend(pieces)
            parent.index = trial
            parent.submodels[group_id] = {'name': source.name or 'Delmodell',
                                           'source_model_id': candidate.source_id,
                                           'source_revision': candidate.source_revision}
            parent.submodels.update(submodels.remap_groups(source.submodels, groups, group_id))
            return {'submodel_id': group_id, 'instance_ids': [p.id for p in pieces],
                    'contacts': contacts, 'piece_count': len(pieces),
                    **self._inventory_rules.geometry_notice(parent), **self._registry.changed(model_id, parent)}

    def build_step(self, model_id, expected_revision, parts, *, dry_run=True, owner=None):
        """Apply an ordered validated step as one revision, or leave the model untouched."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            result, pieces, trial = build_steps.evaluate(self, model, parts)
            if not result['valid'] or dry_run:
                return result
            model.pieces.extend(pieces)
            model.index = trial
            for row, piece in zip(result['parts'], pieces):
                row['instance_id'] = piece.id
            return {**result, 'applied': True, 'build_step_id': pieces[0].build_step_id,
                    **self._registry.changed(model_id, model)}

    def seed_part(self, model_id, expected_revision, part_id, color=16, *, owner=None, include_change_summary=False):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            self._inventory_rules.part(model, part_id, color)
            if model.pieces:
                raise ValueError('Model already has a seed')
            self._inventory_rules.require_inventory(model, part_id, color, 1)
            return self._append(model_id, model, part_id, color, Pose(), include_change_summary=include_change_summary)

    def find_placements(self, model_id, expected_revision, part_id, color=16, anchor_id=None, limit=20, *,
                        side_studs_only=False, placement_filter=None, anchor_intent=None, frame_filter=None, constraints=None, preferences=None, owner=None,
                        diagnostic_target=None, diagnostic_radius=40, construction_region=None, _pose_budget=None,
                        position_preference=None, suggestion_radius_ldu=24,
                        _proposal_budget=None, _candidate_sink=None, connector_requirements=None, diagnostic_limit=0):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if not isfinite(suggestion_radius_ldu) or not 0 <= suggestion_radius_ldu <= 80:
                raise ValueError('Suggestion radius must be between 0 and 80 LDU')
            search_diagnostics.validate_budget(diagnostic_limit, search_diagnostics.MAX_EXAMPLES, 'diagnostic_limit')
            samples = search_diagnostics.RejectionSamples(diagnostic_limit) if diagnostic_limit else None
            options = dict(side_studs_only=side_studs_only, placement_filter=placement_filter,
                frame_filter=frame_filter, anchor_intent=anchor_intent, constraints=constraints,
                preferences=preferences, position_preference=position_preference,
                construction_region=construction_region, connector_requirements=connector_requirements)
            result = self._find_placements(model_id, model, part_id, color, anchor_id, limit,
                **options, diagnostic_target=diagnostic_target, diagnostic_radius=diagnostic_radius,
                _pose_budget=_pose_budget, _proposal_budget=_proposal_budget, _candidate_sink=_candidate_sink,
                _rejection_samples=samples)
            # Only a completed failed exact-origin search gets a separate, bounded
            # advisory retry. Never relax other hard requirements or cache these poses.
            if (suggestion_radius_ldu and diagnostic_target is None and _pose_budget is None
                    and _proposal_budget is None and _candidate_sink is None and result.get('complete')
                    and not result['candidates'] and 'search' in result):
                self._suggest_nearby_origin(model_id, model, part_id, color, anchor_id,
                                            options, suggestion_radius_ldu, result)
            if samples is not None:
                def diagnose(pose):
                    return self.diagnose_placement(model_id, expected_revision, part_id, color,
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
                info = self.mechanics.info(self._geometry_id(model,part_id))
                profile = search_diagnostics.profile_summary(self.mechanics, info, part_id in model.mold_references)
                result['explanation'] = search_diagnostics.explain_search(
                    result, samples, diagnose, profile, model.reference_frame, origin)
                result['explanation']['anchor_profiles'] = search_diagnostics.anchor_profiles(
                    self.mechanics, model, profile, anchor_id, connector_requirements)
            return result

    def _suggest_nearby_origin(self, model_id, model, part_id, color, anchor_id, options, radius, result):
        raw, frame = options['placement_filter'], options['frame_filter']
        raw_position = raw.position_ldu if raw else None
        frame_position = frame.position if frame else None
        # If both coordinate constraints are present do not guess which to relax.
        if (raw_position is None) == (frame_position is None):
            return
        position = raw_position if raw_position is not None else frame_position
        if any(v is None for v in position):
            return
        if raw_position is not None:
            options = {**options, 'placement_filter':replace(raw, position_ldu=None)}
        else:
            reference = model.reference_frame
            position = tuple(reference.origin_ldu[i] + sum(v*axis[i] for v,axis in
                zip(position, reference.vectors)) for i in range(3))
            options = {**options, 'frame_filter':replace(frame, position=None)}
        nearby = self._find_placements(model_id, model, part_id, color, anchor_id,
            MAX_DIAGNOSTIC_SUGGESTIONS, **options, diagnostic_target=Pose.from_ldraw(position, ROTATIONS[0]),
            diagnostic_radius=radius)
        result['suggestions'] = nearby.pop('candidates')
        result['suggestion_search'] = nearby
        result['relaxed_filter'] = 'position_ldu' if raw_position is not None else 'position_frame_ldu'

    def _find_placements(self, model_id, model, part_id, color=16, anchor_id=None, limit=20, *,
                         side_studs_only=False, placement_filter=None, anchor_intent=None, frame_filter=None,
                         constraints=None, preferences=None, diagnostic_target=None, diagnostic_radius=40, construction_region=None,
                         position_preference=None, _pose_budget=None, _proposal_budget=None, _candidate_sink=None, connector_requirements=None, _rejection_samples=None,
                         _anchors=None, _max_results=64):
        """Search an authorized current or isolated trial model; caller holds lock."""
        self._inventory_rules.part(model, part_id, color)
        if frame_filter is not None and model.reference_frame is None:
            raise ValueError('Set the model reference frame before using frame filters')
        if not model.pieces:
            raise ValueError('Seed the model before searching')
        if not 1 <= limit <= _max_results:
            raise ValueError(f'Limit must be between 1 and {_max_results}')
        if anchor_id is None:
            anchors = model.index.all() if _anchors is None else _anchors
        else:
            anchor = model.index.get(anchor_id)
            if anchor is None:
                raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
            anchors = [anchor]
        filters = PreparedPlacementFilters.prepare(
            model.reference_frame, model.index,
            lambda: self.mechanics.info(self._inventory_rules.geometry_id(model, part_id)), anchor_id,
            side_studs_only=side_studs_only, placement_filter=placement_filter,
            frame_filter=frame_filter, anchor_intent=anchor_intent, constraints=constraints)
        required = connector_rules.prepare(self.mechanics, model, self._inventory_rules, part_id,
                    connector_requirements, anchor_id=anchor_id, side_studs_only=side_studs_only,
                    top_anchor=filters.top_anchor)
        if required is not None and anchor_id is None:
            target_ids = {row.target_instance_id for row in required.guard.requirements}
            anchors = [a for a in anchors if a.key in target_ids]
        region = construction_space.prepare(model,construction_region)
        space = model.construction_space
        space_active = space is not None and (space.envelope is not None or space.reserved or region is not None)
        space_bounds = self.mechanics.info(self._geometry_id(model,part_id)).shape.bounds if space_active else None
        if preferences is not None:
            moving_bounds = self.mechanics.info(self._inventory_rules.geometry_id(model, part_id)).shape.bounds
            preferences.prepare(model.reference_frame, moving_bounds)
        if (shortage := self._inventory_search_result(model, part_id, color, 1)) is not None:
            return shortage
        if position_preference is not None:
            position_preference.validate_frame(model.reference_frame)
        ranked_search = preferences is not None or diagnostic_target is not None or position_preference is not None
        pose_budget = MAX_POSES if _pose_budget is None else _pose_budget
        proposal_budget = MAX_PREFERENCE_PROPOSALS if ranked_search or space_active or required is not None else None
        if _proposal_budget is not None:
            proposal_budget = _proposal_budget
        ranking = PlacementRanking(model.reference_frame, position_preference, diagnostic_target)

        found = []
        rejected = Counter()
        filtered_by = Counter()
        budget_reached = proposal_budget_reached = False
        proposals_seen = checked = 0

        def eligible():
            nonlocal proposals_seen, proposal_budget_reached
            proposals = self.mechanics.typed_proposals(
                self._inventory_rules.geometry_id(model, part_id), anchors,
                side_studs_only=side_studs_only, include_reverse=filters.top_anchor is None)
            if _proposal_budget is not None:
                # No uncounted look-ahead in a shared multi-part budget.
                proposals = islice(proposals, proposal_budget)
            for proposal in proposals:
                pose = proposal.pose
                # Preserve the existing single-part ranked look-ahead.
                if _proposal_budget is None and proposal_budget is not None and proposals_seen == proposal_budget:
                    proposal_budget_reached = True
                    break
                proposals_seen += 1
                if _proposal_budget is not None and proposals_seen == proposal_budget:
                    # Conservative at the exact cap: exhaustion is not known.
                    proposal_budget_reached = True
                if diagnostic_target is not None and dist(pose.translation, diagnostic_target.translation) > diagnostic_radius:
                    filtered_by['diagnostic_radius'] += 1
                    if _rejection_samples is not None:
                        _rejection_samples.observe('filter','diagnostic_radius',pose)
                    continue
                matched = filters.evaluate(pose)
                if matched.failed:
                    filtered_by[matched.failed[0]] += 1
                    if _rejection_samples is not None:
                        _rejection_samples.observe('filter',matched.failed[0],pose)
                    continue
                if space_active and (failure := construction_space.violation(space,model.reference_frame,pose,space_bounds,region)):
                    filtered_by[failure['reason']] += 1
                    if _rejection_samples is not None:
                        _rejection_samples.observe('filter',failure['reason'],pose)
                    continue
                if required is not None and not required.may_match(pose):
                    filtered_by['required_connectors'] += 1
                    if _rejection_samples is not None:
                        _rejection_samples.observe('filter','required_connectors',pose)
                    continue
                preference_rank = () if preferences is None else preferences.rank(
                    model.reference_frame, pose, moving_bounds)
                yield EligiblePlacement(proposal, matched.anchor_alignment, matched.constraints, preference_rank)

        # Consider the most promising eligible poses before spending the
        # expensive mechanical-check budget; bounded heap, stable ties.
        options = eligible()
        if ranked_search:
            options = nsmallest(pose_budget + 1, options, key=ranking.precheck_key)
        for option in options:
            pose = option.proposal.pose
            if checked == pose_budget:
                budget_reached = True
                break
            checked += 1
            trace = {} if diagnostic_target is not None else None
            (contacts, collision, connection_types, hinge_angles), connector_report = connector_rules.verify(
                self.mechanics, self._inventory_rules.geometry_id(model, part_id), pose, model.index, required,
                side_anchor=anchor_id if side_studs_only else None, top_anchor=filters.top_anchor, evidence=trace)
            reason = mechanical_rejection(contacts, collision, connection_types, anchor_id,
                                          side_studs_only, evidence=trace)
            if reason:
                rejected[reason] += 1
                if _rejection_samples is not None:
                    _rejection_samples.observe('mechanical',reason,pose)
            elif connector_report is not None and not connector_report['satisfied']:
                rejected['required_connector_missing'] += 1
                if _rejection_samples is not None:
                    _rejection_samples.observe('mechanical','required_connector_missing',pose)
            else:
                found.append((option, contacts, connection_types, hinge_angles, connector_report))

        found.sort(key=lambda result: ranking.verified_key(result[0], len(result[1])))
        candidates = []
        for option, contacts, connection_types, hinge_angles, connector_report in found[:limit]:
            pose = option.proposal.pose
            guard = required.guard if required is not None else None
            identity = (model_id, model.revision, part_id, color, pose)
            key = repr(identity if guard is None else (*identity, guard)).encode()
            candidate_id = sha256(key).hexdigest()
            if diagnostic_target is None:
                sink = model.candidates if _candidate_sink is None else _candidate_sink
                sink[candidate_id] = Piece(candidate_id, part_id, color, pose, contacts, connection_types, hinge_angles,
                                           connector_guard=guard)
            candidates.append({
                **({'placement_id': candidate_id} if diagnostic_target is None else
                   {'distance_ldu': ranking.target_key(pose)[0]}), 'position_ldu': pose.translation,
                'quarter_turns': self._quarter_turns(pose), 'rotation_ldraw': pose.rotation,
                'contacts': contacts, 'checks': self._checks(connection_types),
                'hinge_angles_deg': hinge_angles,
            })
            if connector_report is not None:
                candidates[-1]['connector_requirements'] = connector_report
            if option.anchor_alignment is not None:
                candidates[-1]['anchor_alignment'] = option.anchor_alignment
            if option.constraints is not None:
                candidates[-1]['constraints'] = option.constraints
            if position_preference is not None:
                candidates[-1]['position_distance_ldu'] = position_preference.distance(model.reference_frame, pose)
            if preferences is not None:
                candidates[-1]['preference_rank'] = option.preference_rank
            if model.reference_frame is not None:
                candidates[-1].update(model.reference_frame.pose_data(pose))
        return {
            **self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id),
            'revision': model.revision, 'candidates': candidates, 'rejected': dict(rejected),
            'filtered_out': sum(filtered_by.values()),
            'complete': not budget_reached and not proposal_budget_reached and len(found) <= limit,
            'truncated_by': ('pose_budget' if budget_reached else 'proposal_budget' if proposal_budget_reached
                             else 'result_limit' if len(found) > limit else None),
            'search': {
                'proposals_seen': proposals_seen, 'filtered_by': dict(filtered_by),
                'checked': checked, 'verified': len(found),
                'pose_budget': pose_budget,
                'proposal_budget': proposal_budget,
                'truncation_reasons': [reason for reason, active in (
                    ('pose_budget', budget_reached), ('proposal_budget', proposal_budget_reached),
                    ('result_limit', len(found) > limit)) if active],
            },
            **({'diagnostic': ('search_incomplete' if budget_reached or proposal_budget_reached
                               else 'all_proposals_filtered' if proposals_seen and not checked
                               else 'no_verified_placement')} if not candidates else {}),
        }

    def find_construction_options(self, model_id, expected_revision, part, placement=None,
                                  *, limit=8, budget=None, owner=None):
        """Search available part/color rows and verified poses without mounting."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            return construction_options.search(self, model_id, model, part, placement, limit, budget, owner)

    def find_build_steps(self, model_id, expected_revision, parts, *, limit=2, budget=None, owner=None):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            return step_search.search(self, model_id, model, parts, limit, budget)

    def build_step_preview_snapshot(self, model_id, expected_revision, alternatives, *, owner=None):
        """Revalidate exact steps against the current revision for a detached preview."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if not 1 <= len(alternatives) <= 4:
                raise ValueError('Provide one to four build step alternatives')
            base = self.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
            results = []
            for parts in alternatives:
                result, pieces, _ = build_steps.evaluate(self, model, parts)
                if not result['valid']:
                    raise ValueError(f"Invalid build step: {result['diagnostic']}")
                results.append({'kind':'build_step', 'parts':result['parts'], 'pieces':[
                    {**r, 'ldraw_id':self._inventory_rules.catalog_part(model, p.part_id).ldraw_id}
                    for r,p in zip(result['parts'],pieces)]})
            return base, results

    def diagnose_placement(self, model_id, expected_revision, part_id, color=16, *,
                           position_ldu=None, position_frame_ldu=None, rotation_ldraw=ROTATIONS[0],
                           anchor_id=None, side_studs_only=False, placement_filter=None,
                           frame_filter=None, constraints=None, anchor_intent=None, suggestion_radius_ldu=0, construction_region=None, owner=None,
                           connector_requirements=None, diagnostic_blocker_budget=0):
        """Read-only exact pose check, optionally followed by bounded nearby search."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            search_diagnostics.validate_budget(diagnostic_blocker_budget, search_diagnostics.MAX_EXTRA_COLLISION_CHECKS,
                                               'diagnostic_blocker_budget')
            if not model.pieces:
                raise ValueError('Seed the model before diagnosing a placement')
            if (position_ldu is None) == (position_frame_ldu is None):
                raise ValueError('Provide exactly one of position_ldu or position_frame_ldu')
            if position_frame_ldu is not None:
                if model.reference_frame is None:
                    raise ValueError('Set the model reference frame before using frame position')
                if len(position_frame_ldu) != 3 or not all(map(isfinite,position_frame_ldu)):
                    raise ValueError('Position must contain three finite LDU coordinates')
                r,u,f = model.reference_frame.vectors
                position_ldu = tuple(model.reference_frame.origin_ldu[i] + sum(
                    v * axis[i] for v,axis in zip(position_frame_ldu,(r,u,f))) for i in range(3))
            if len(position_ldu) != 3 or not all(map(isfinite,position_ldu)):
                raise ValueError('Position must contain three finite LDU coordinates')
            if len(rotation_ldraw) != 9 or not all(map(isfinite,rotation_ldraw)):
                raise ValueError('Rotation must contain nine finite values')
            axes = [rotation_ldraw[i:i+3] for i in range(0,9,3)]
            if (any(abs(dot(a,b)-(i==j)) > 1e-6 for i,a in enumerate(axes) for j,b in enumerate(axes))
                    or abs(determinant(rotation_ldraw)-1) > 1e-6):
                raise ValueError('Rotation must be a proper orthonormal matrix')
            if not isfinite(suggestion_radius_ldu) or not 0 <= suggestion_radius_ldu <= 80:
                raise ValueError('Suggestion radius must be between 0 and 80 LDU')
            if anchor_id is not None and model.index.get(anchor_id) is None:
                raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
            if frame_filter is not None and model.reference_frame is None:
                raise ValueError('Set the model reference frame before using frame filters')
            pose = Pose.from_ldraw(position_ldu,rotation_ldraw)
            result = {**self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id), 'revision':model.revision, 'part_id':part_id, 'color':color,
                      'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
                      **(model.reference_frame.pose_data(pose) if model.reference_frame else {}),
                      'valid':False, 'reasons':[], 'suggestions':[]}
            if model.allowed is not None and part_id not in model.allowed:
                return {**result, 'reasons':['part_not_allowed'], 'mechanical_status':'not_checked'}
            self._inventory_rules.validate_color(color)
            if not self.mechanics.capabilities(self._inventory_rules.geometry_id(model, part_id)):
                info = self._inventory_rules.catalog_part(model, part_id)
                return {**result, 'reasons':['unsupported_part' if info is not None else 'unknown_or_unsupported_part'],
                        'mechanical_status':'unknown', 'catalog_metadata_available':info is not None}
            shortage = self._inventory_rules.inventory_shortage(model,part_id,color,1)
            if shortage is not None:
                result['inventory'] = shortage
                result['reasons'].append('insufficient_inventory')
            filters = PreparedPlacementFilters.prepare(
                model.reference_frame, model.index,
                lambda: self.mechanics.info(self._inventory_rules.geometry_id(model, part_id)), anchor_id,
                side_studs_only=side_studs_only, placement_filter=placement_filter,
                frame_filter=frame_filter, anchor_intent=anchor_intent, constraints=constraints)
            required = connector_rules.prepare(self.mechanics, model, self._inventory_rules, part_id,
                        connector_requirements, anchor_id=anchor_id, side_studs_only=side_studs_only,
                        top_anchor=filters.top_anchor)
            matched = filters.evaluate(pose, collect_all=True)
            if matched.anchor_alignment is not None:
                result['anchor_alignment'] = matched.anchor_alignment
            if matched.constraints is not None:
                result['constraints'] = matched.constraints
            result['filtered_by'] = matched.failed
            if matched.failed:
                result['reasons'].append('hard_filter')
            region = construction_space.prepare(model,construction_region)
            if failure := construction_space.check(self,model,part_id,pose,region):
                result['reasons'].append(failure['reason'])
                result['construction_space_violation'] = failure
            evidence = {}
            (contacts, collision, kinds, hinges), connector_report = connector_rules.verify(
                self.mechanics, self._inventory_rules.geometry_id(model, part_id), pose, model.index, required,
                side_anchor=anchor_id if side_studs_only else None, top_anchor=filters.top_anchor, evidence=evidence,
                **({'extra_collision_checks':diagnostic_blocker_budget} if diagnostic_blocker_budget else {}))
            reason = mechanical_rejection(contacts, collision, kinds, anchor_id, side_studs_only,
                                          evidence=evidence, detailed=True)
            if reason:
                result['reasons'].append(reason)
            if connector_report is not None:
                result['connector_requirements'] = connector_report
                if reason is None and not connector_report['satisfied']:
                    result['reasons'].append('required_connector_missing')
            result.update({'valid':not result['reasons'], 'mechanical_status':reason or 'verified',
                           'collision_check':collision, 'contacts':contacts,
                           'checks':{**self._checks(kinds), 'formblocks_overlap':collision},
                           'hinge_angles_deg':hinges, 'evidence':evidence})
            if suggestion_radius_ldu and not result['valid'] and shortage is None:
                search = self.find_placements(model_id,expected_revision,part_id,color,anchor_id,
                             MAX_DIAGNOSTIC_SUGGESTIONS,side_studs_only=side_studs_only,
                             placement_filter=placement_filter,frame_filter=frame_filter,constraints=constraints,
                             anchor_intent=anchor_intent,owner=owner,diagnostic_target=pose,diagnostic_radius=suggestion_radius_ldu,construction_region=construction_region,
                             connector_requirements=connector_requirements)
                result['suggestions'] = search.pop('candidates')
                result['suggestion_search'] = search
            if diagnostic_blocker_budget:
                info = self.mechanics.info(self._geometry_id(model,part_id))
                result['explanation'] = {
                    'source_profile':search_diagnostics.profile_summary(self.mechanics, info, part_id in model.mold_references),
                    'filter_details':search_diagnostics.filter_details(filters,pose),
                    'connector_observations':search_diagnostics.connector_observations(
                        self.mechanics,model,result,info,pose,required.guard.requirements if required else None,
                        part_id in model.mold_references),
                    'corrections':[search_diagnostics.correction(s,pose.translation,model.reference_frame)
                                   for s in result['suggestions']],
                }
            return result

    def placement_diagnosis_snapshot(self, model_id, expected_revision, part_id, color=16, *,
                                     owner=None, **options):
        """Keep diagnosis, part identity and detached base on one authorized revision."""
        with self.lock:
            diagnosis = self.diagnose_placement(model_id, expected_revision, part_id, color,
                                                owner=owner, **options)
            model = self._registry.get(model_id, expected_revision, owner=owner)
            part = self._inventory_rules.catalog_part(model, part_id)
            base = self.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
            return diagnosis, base, part.ldraw_id if part is not None else None

    def find_symmetric_placements(self, model_id, expected_revision, part_id, anchor_id, *,
                                  mirror_axis=None, anchor_end=None, negative_quarter_turns=None,
                                  color=16, limit=8, positive_anchor_id=None, mirror_plane_frame=None, negative_constraints=None, owner=None):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            self._inventory_rules.part(model, part_id, color)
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
                moving_bounds = self.mechanics.info(self._inventory_rules.geometry_id(model, part_id)).shape.bounds
                references = negative_constraints.prepare(model.reference_frame, model.index, moving_bounds)
            if (shortage := self._inventory_search_result(model, part_id, color, 2)) is not None:
                return shortage
            part_axes = mesh_mirror_axes(self.mechanics.service, self.mechanics.info(self._inventory_rules.geometry_id(model, part_id)).name)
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
            for source in self.mechanics.proposals(self._inventory_rules.geometry_id(model, part_id), [anchor]):
                local = to_local.compose(source)
                if side_sign * local.translation[axis] >= -EPSILON:
                    continue
                if negative_quarter_turns is not None and self._quarter_turns(local) not in negative_quarter_turns:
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
                    if checked == MAX_POSES:
                        budget_reached = True
                        break
                    checked += 1
                    seats = self._verify_pair(model, part_id, color, key, (anchor_id, positive_anchor_id), trial, len(model.pieces), rejected)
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
                     'quarter_turns': self._quarter_turns(p.pose),
                     **(model.reference_frame.pose_data(p.pose) if model.reference_frame else {}),
                     'anchor_id': contact_anchor, 'contacts': p.contacts,
                     'checks': self._checks(p.connection_types)}
                    for p, contact_anchor in zip(seats, (anchor_id, positive_anchor_id))
                ]})
                if constraint_result is not None:
                    candidates[-1]['negative_constraints'] = constraint_result
            return {**self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id),
                'revision': model.revision, 'candidates': candidates, 'rejected': dict(rejected),
                    'complete': not budget_reached and len(found) <= limit,
                    'truncated_by': 'pair_budget' if budget_reached else 'result_limit' if len(found) > limit else None,
                    'diagnostic': None, 'mirror_plane_frame': mirror_plane_frame}

    def _verify_pair(self, model, part_id, color, poses, anchor_ids, trial, order, rejected):
        seats = []
        try:
            for pose, anchor_id in zip(poses, anchor_ids):
                if failure := construction_space.check(self,model,part_id,pose):
                    rejected[failure['reason']] += 1
                    return None
                contacts, collision, kinds, hinge_angles = self.mechanics.check(self._inventory_rules.geometry_id(model, part_id), pose, trial)
                if collision != 'verified':
                    rejected['collision' if collision == 'rejected' else 'collision_unknown'] += 1
                    return None
                if anchor_id not in contacts:
                    rejected['no_free_anchor_contact'] += 1
                    return None
                piece = Piece(uuid4().hex, part_id, color, pose, contacts, kinds, hinge_angles)
                trial.put(self.mechanics.placed(piece.id, order + len(seats), self._inventory_rules.geometry_id(model, part_id), pose))
                seats.append(piece)
            return tuple(seats)
        finally:
            for piece in seats:
                trial.remove(piece.id)

    def add_placement_pair(self, model_id, expected_revision, pair_id, *, owner=None, include_change_summary=False):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            seats = model.pair_candidates.get(pair_id)
            if seats is None:
                raise ValueError('Unknown placement pair at this revision')
            self._inventory_rules.require_inventory(model, seats[0].part_id, seats[0].color, len(seats))
            for p in seats:
                if failure := construction_space.check(self,model,p.part_id,p.pose):
                    raise ValueError(f'Construction space: {failure}')
            placed = [self.mechanics.placed(p.id, len(model.pieces) + i, self._inventory_rules.piece_geometry(model, p), p.pose)
                      for i, p in enumerate(seats)]
            try:
                model.index.extend(placed)
            except Exception:
                for piece in placed:
                    model.index.remove(piece.key)
                raise
            model.pieces.extend(seats)
            return {'instance_ids': [p.id for p in seats], **self._inventory_rules.geometry_notice(model), **self._registry.changed(model_id, model),
                    **({'change_summary':self._addition_summary(seats)} if include_change_summary else {})}

    @staticmethod
    def _quarter_turns(pose):
        return ROTATIONS.index(pose.rotation) if pose.rotation in ROTATIONS else None

    @staticmethod
    def _checks(connection_types):
        return {'stud_contact': 'verified' if 'stud' in connection_types else 'not_applicable',
                'side_stud_contact': 'verified' if 'side_stud' in connection_types else 'not_applicable',
                'axle_contact': 'verified' if 'axle' in connection_types else 'not_applicable',
                'pin_contact': 'verified' if 'pin' in connection_types else 'not_applicable',
                'wheel_pin_contact': 'verified' if 'wheel_pin' in connection_types else 'not_applicable',
                'tyre_seat_contact': 'verified' if 'tyre_seat' in connection_types else 'not_applicable',
                'bar_socket_contact': 'verified' if 'bar_socket' in connection_types else 'not_applicable',
                'clip_contact': 'verified' if 'clip' in connection_types else 'not_applicable',
                'minifig_neck_contact': 'verified' if 'minifig_neck' in connection_types else 'not_applicable',
                'minifig_hip_contact': 'verified' if 'minifig_hip' in connection_types else 'not_applicable',
                'hinge_click_contact': 'verified' if 'hinge' in connection_types else 'not_applicable',
                'formblocks_overlap': 'verified' if connection_types else 'not_applicable',
                'assembly_path': 'unknown', 'physical_build': 'not_tested'}

    def add_part(self, model_id, expected_revision, placement_id, *, owner=None, include_change_summary=False):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            candidate = model.candidates.get(placement_id)
            if candidate is None:
                raise ValueError('Unknown placement at this revision')
            self._inventory_rules.part(model, candidate.part_id, candidate.color)
            self._inventory_rules.require_inventory(model, candidate.part_id, candidate.color, 1)
            guard = candidate.connector_guard
            if guard is None:
                contacts, collision, connection_types, hinge_angles = self.mechanics.check(
                    self._inventory_rules.geometry_id(model, candidate.part_id), candidate.pose, model.index)
                if not contacts or collision != 'verified':
                    raise ValueError('Placement no longer passes the supported checks')
                report = None
            else:
                required = connector_rules.prepare(self.mechanics, model, self._inventory_rules, candidate.part_id,
                    guard.requirements, anchor_id=guard.anchor_id, side_studs_only=guard.side_studs_only,
                    top_anchor=guard.top_anchor, expected_source_version=guard.source_profile_version)
                (contacts, collision, connection_types, hinge_angles), report = connector_rules.verify(
                    self.mechanics, self._inventory_rules.geometry_id(model, candidate.part_id), candidate.pose,
                    model.index, required, side_anchor=guard.anchor_id if guard.side_studs_only else None,
                    top_anchor=guard.top_anchor)
                if mechanical_rejection(contacts, collision, connection_types, guard.anchor_id, guard.side_studs_only):
                    raise ValueError('Placement no longer passes the supported checks')
                if not report['satisfied']:
                    raise ValueError('Placement no longer satisfies required connectors')
            result = self._append(model_id, model, candidate.part_id, candidate.color, candidate.pose, contacts,
                                  connection_types, hinge_angles, include_change_summary=include_change_summary)
            if report is not None:
                result['connector_requirements'] = report
            return result

    def transform_parts(self, model_id, expected_revision, changes, *, dry_run=False, owner=None):
        """Validate requested final poses in a private index before a single revision commit."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if model.reference_frame is None:
                raise ValueError('Set the model reference frame before transforming parts')
            ids = [change.instance_id for change in changes]
            if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
                raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
            by_id = {p.id:p for p in model.pieces}
            if any(instance not in by_id for instance in ids):
                raise ValueError('Unknown transform instance')
            changes = [c.with_geometry_center(model.index.get(c.instance_id).shape.bounds)
                       if any(c.angles) and c.pivot_local_ldu is None else c for c in changes]
            poses = {c.instance_id:c.pose(model.reference_frame, by_id[c.instance_id].pose) for c in changes}
            result, rebuilt, trial = self._evaluate_transform(model, poses)
            snaps = {c.instance_id:c.snap for c in changes if c.snap is not None}
            def resolved(rows):
                by_instance = {row['instance_id']:row for row in rows}
                return [c.resolved(model.reference_frame, by_id[c.instance_id].pose,
                                   by_instance[c.instance_id]['position_ldu'])
                        for c in changes if c.instance_id in by_instance]
            if not result['valid']:
                if snaps:
                    result, rebuilt, trial = self._snap_transform(model, poses, snaps, result)
                else:
                    # An exact rotation never silently snaps. Offer a fully
                    # validated nearby correction on any frame axis.
                    suggestions = {c.instance_id:SnapTransform(axes=['right','up','forward']) for c in changes
                                   if any(c.angles) and c.translate_frame_ldu is None
                                   and c.translate_studs is None}
                    if suggestions:
                        suggestion, _, _ = self._snap_transform(model, poses, suggestions, result)
                        result['suggestion_search'] = {
                            'axes':['right','up','forward'], 'max_distance_ldu':20,
                            **suggestion['snap']}
                        if suggestion['valid']:
                            result['suggested_transform'] = resolved(suggestion['changes'])
                        elif suggestion['diagnostic']['reason'] == 'ambiguous_snap':
                            result['suggested_alternatives'] = [resolved(a['changes']) for a in suggestion['alternatives']]
            elif snaps:
                result['snap'] = {'complete':True, 'adjustments':[]}
            if snaps and result['valid']:
                result['resolved_changes'] = resolved(result['changes'])
            elif snaps and 'alternatives' in result:
                for alternative in result['alternatives']:
                    alternative['resolved_changes'] = resolved(alternative['changes'])
            if result['valid']:
                pivots = {c.instance_id:c.pivot_local_ldu for c in changes if any(c.angles)}
                for row in result['changes']:
                    instance = row['instance_id']
                    if instance in pivots:
                        pivot = pivots[instance]
                        final_pose = Pose.from_ldraw(row['position_ldu'], row['rotation_ldraw'])
                        row.update(pivot_local_ldu=pivot,
                                   previous_pivot_position_ldu=by_id[instance].pose.point(pivot),
                                   pivot_position_ldu=final_pose.point(pivot))
            if not result['valid'] or dry_run or not result['changes']:
                return result
            model.transform_undo = self._registry.piece_rows(model.pieces)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}

    def replace_parts(self, model_id, expected_revision, changes, *, dry_run=False, owner=None):
        """Atomically replace part IDs/colors, preserving instance IDs and poses."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            ids = [change.instance_id for change in changes]
            if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
                raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
            by_id = {p.id:p for p in model.pieces}
            if any(instance not in by_id for instance in ids):
                raise ValueError('Unknown replacement instance')
            edits = {}
            for change in changes:
                old = by_id[change.instance_id]
                part_id = old.part_id if change.part_id is None else change.part_id
                color = old.color if change.color is None else change.color
                self._inventory_rules.part(model, part_id, color)
                if (part_id, color) != (old.part_id, old.color):
                    edits[old.id] = replace(old, part_id=part_id, color=color)
            # Check net stock of the entire final assembly, not intermediate edits.
            stock = self._inventory_rules.stock(model)
            if stock is not None:
                used = self._inventory_rules.usage(model, (edits.get(p.id, p) for p in model.pieces))
                for key, count in sorted(used.items()):
                    available = stock.get(key, 0)
                    if count > available:
                        return {'revision':model.revision, 'valid':False, 'applied':False,
                                'changes':[], 'diagnostic':{'reason':'insufficient_inventory',
                                **self._inventory_rules.stock_fields(key), 'required_total':count, 'available_total':available}}
            result, rebuilt, trial = self._evaluate_edits(model, edits, replacement=True)
            if not result['valid'] or dry_run or not result['changes']:
                return result
            model.transform_undo = self._registry.piece_rows(model.pieces)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}

    @staticmethod
    def _group_members(model, group_id):
        if group_id not in model.submodels:
            raise ValueError('Unknown mounted submodel')
        members = submodels.group_memberships(model.submodels, model.pieces).get(group_id, [])
        if not members:
            raise ValueError('Mounted submodel has no pieces')
        return members

    def _group_undo_state(self, model, group_id, kind, members):
        return {'kind': kind, 'submodel_id': group_id, 'instance_ids': [p.id for p in members],
                'pieces': self._registry.piece_rows(model.pieces),
                'submodels': {key: dict(value) for key,value in model.submodels.items()}}

    def transform_submodel(self, model_id, expected_revision, submodel_id, transform, *, dry_run=False, owner=None):
        """Apply one rigid delta to the mounted group, replaying all affected pieces."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            members = self._group_members(model, submodel_id)
            if model.reference_frame is None:
                raise ValueError('Set the model reference frame before transforming submodels')
            result, rebuilt, trial = submodel_transform.correct(self,model,members,transform)
            result.update(submodel_id=submodel_id, instance_ids=[p.id for p in members])
            if not result['valid'] or not result['changes']:
                return result
            if dry_run:
                return result
            model.transform_undo = self._group_undo_state(model, submodel_id, 'submodel_transform', members)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}

    def detach_submodel(self, model_id, expected_revision, submodel_id, *, dry_run=False, owner=None):
        """Remove the entire group only when the remaining assembly still validates."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            members = self._group_members(model, submodel_id)
            removed = frozenset(p.id for p in members)
            result, rebuilt, trial = self._evaluate_edits(model, {}, removed=removed)
            result.update(submodel_id=submodel_id, instance_ids=[p.id for p in members],
                          piece_count=len(members))
            if not result['valid']:
                return result
            # Finite stock is derived from mounted pieces. No stock quantity
            # is changed directly; deleting a group releases precisely its usage.
            if self._inventory_rules.stock(model) is not None:
                result['released_inventory'] = [{**self._inventory_rules.stock_fields(key), 'quantity': count}
                    for key,count in sorted(self._inventory_rules.usage(model, members).items())]
            if dry_run:
                return result
            model.transform_undo = self._group_undo_state(model, submodel_id, 'submodel_detach', members)
            model.pieces, model.index = rebuilt, trial
            for group in submodels.subtree(model.submodels, submodel_id):
                del model.submodels[group]
            return {**result, **self._registry.changed(model_id, model, keep_transform_undo=True), 'applied':True}

    def submodel_transform_preview_snapshot(self, model_id, expected_revision, submodel_id, transform, *, owner=None):
        with self.lock:
            result = self.transform_submodel(model_id, expected_revision, submodel_id, transform,
                                             dry_run=True, owner=owner)
            if not result['valid']:
                return result, None
            base = self.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
            rows = {r['instance_id']:r for r in result['changes']}
            base['pieces'] = [{**p, **{k:r[k] for k in ('position_ldu','rotation_ldraw')}}
                              if (r:=rows.get(p['instance_id'])) else p for p in base['pieces']]
            return result, base

    def _evaluate_transform(self, model, poses):
        """One shared validator for exact and snapped final poses."""
        by_id = {p.id:p for p in model.pieces}
        edits = {instance:replace(by_id[instance], pose=pose) for instance,pose in poses.items()
                 if pose != by_id[instance].pose}
        return self._evaluate_edits(model, edits)

    def _evaluate_edits(self, model, edits, *, replacement=False, removed=frozenset()):
        result = {**self._inventory_rules.geometry_notice(model), 'revision':model.revision, 'valid':True, 'applied':False,
                  'changes':[], 'diagnostic':None}
        if not edits and not removed:
            return result, None, None

        # Reuse the unchanged prefix and replay final placements in MPD order.
        # Color changes do not change geometry. Every later piece must remain
        # attached and collision-free after any geometric edit.
        trial = SpatialHash()
        rebuilt = []
        recheck = False
        for piece in model.pieces:
            if piece.id in removed:
                recheck = True
                continue
            order = len(rebuilt)
            updated = edits.get(piece.id, piece)
            pose = updated.pose
            if piece.id in edits and (failure := construction_space.check(self,model,updated.part_id,pose)):
                return {**result,'valid':False,'diagnostic':{'instance_id':piece.id,'selected':True,**failure}},None,None
            if updated.part_id != piece.part_id:
                updated = replace(updated, joint_angle=None)
            recheck |= ((updated.part_id, pose, updated.joint_angle)
                        != (piece.part_id, piece.pose, piece.joint_angle))
            if recheck and order != 0:
                contacts, collision, kinds, hinges = self.mechanics.check(self._inventory_rules.piece_geometry(model, updated), pose, trial)
                if collision != 'verified' or (not contacts and updated.submodel_id is None):
                    reason = ('collision' if collision == 'rejected' else 'collision_unknown'
                              if collision != 'verified' else 'no_free_contact')
                    return {**result, 'valid':False, 'diagnostic':{
                        'instance_id':piece.id, 'reason':reason, 'selected':piece.id in edits}}, None, None
                updated = replace(updated, contacts=contacts, connection_types=kinds, hinge_angles=hinges)
            trial.put(self.mechanics.placed(updated.id, order, self._inventory_rules.piece_geometry(model, updated), pose))
            rebuilt.append(updated)
            if piece.id in edits:
                row = {'instance_id':piece.id,
                    'previous_position_ldu':piece.pose.translation, 'previous_rotation_ldraw':piece.pose.rotation,
                    'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
                    **({'joint_angle_deg':updated.joint_angle} if updated.joint_angle else {}),
                    **(model.reference_frame.pose_data(pose) if model.reference_frame else {}),
                    'contacts':updated.contacts, 'checks':self._checks(updated.connection_types)}
                if replacement:
                    row.update(previous_part_id=piece.part_id, part_id=updated.part_id,
                               previous_color=piece.color, color=updated.color)
                result['changes'].append(row)
        if model.submodels and (failure := submodels.group_contact_failure(rebuilt, model.submodels)):
            instance, reason = failure
            return {**result, 'valid':False, 'diagnostic':{'instance_id':instance, 'reason':reason,
                    'selected':instance in edits}}, None, None
        return result, rebuilt, trial

    def _snap_transform(self, model, targets, snaps, exact_failure):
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
                result, rebuilt, trial = self._evaluate_transform(model, poses)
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
            prefix = [self.mechanics.placed(p.id, i, self._inventory_rules.piece_geometry(model, p), poses.get(p.id,p.pose))
                      for i,p in enumerate(pieces[:order])]
            candidates = {target:0.0}
            if prefix:
                for pose in self.mechanics.proposals(self._inventory_rules.piece_geometry(model, piece), prefix):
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
                    contacts, collision, _, _ = self.mechanics.check(self._inventory_rules.piece_geometry(model, piece), pose, index)
                    if not contacts or collision != 'verified':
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

    def set_joint_angle(self, model_id, expected_revision, instance_id, angle_deg,
                        *, fixed_side='auto', dry_run=False, owner=None):
        """Pose a jointed piece and carry everything mounted on its moving half."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            plan = joint_edit.plan(self, model, instance_id, angle_deg, fixed_side)
            if 'reason' in plan:
                return {'revision': model.revision, 'valid': False, 'applied': False,
                        'diagnostic': {'instance_id': instance_id, **plan}}
            return self._apply_plan(model_id, model, plan, dry_run, instance_id=instance_id,
                                    joint_angle_deg=plan['angle'], fixed_side=plan['fixed_side'])

    def swing_parts(self, model_id, expected_revision, instance_id, on_instance_id, rotate_deg,
                    *, axis_ldraw=None, dry_run=False, owner=None):
        """Turn a group of parts about the joint it shares with another part."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            plan = swing.plan(self, model, instance_id, on_instance_id, rotate_deg, axis_ldraw)
            if 'reason' in plan:
                return {'revision': model.revision, 'valid': False, 'applied': False,
                        'diagnostic': {'instance_id': instance_id, **plan}}
            return self._apply_plan(model_id, model, plan, dry_run, instance_id=instance_id,
                                    axis_ldraw=plan['axis'], pivot_ldu=plan['pivot'])

    def _apply_plan(self, model_id, model, plan, dry_run, **details):
        result, rebuilt, trial = self._evaluate_edits(model, plan['edits'])
        result.update(details, carried_instance_ids=plan['carried'])
        if not result['valid'] or dry_run or not result['changes']:
            return result
        model.transform_undo = self._registry.piece_rows(model.pieces)
        model.pieces, model.index = rebuilt, trial
        return {**result, **self._registry.changed(model_id, model, keep_transform_undo=True), 'applied': True}

    def undo(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if isinstance(model.transform_undo, dict):
                record = model.transform_undo
                snapshot = {**self._registry.snapshot(model), 'pieces':record['pieces'],
                            'submodels':record['submodels'], 'transform_undo':None}
                restored = self._registry.restore(model.owner, model.revision, snapshot)
                model.pieces, model.index, model.submodels = restored.pieces, restored.index, restored.submodels
                return {'undone':record['kind'], 'submodel_id':record['submodel_id'],
                        'instance_ids':record['instance_ids'], **self._registry.changed(model_id, model)}
            if model.transform_undo is not None:
                snapshot = {**self._registry.snapshot(model), 'pieces':model.transform_undo, 'transform_undo':None}
                restored = self._registry.restore(model.owner, model.revision, snapshot)
                pairs = list(zip(restored.pieces, model.pieces))
                replacement = any((old.part_id, old.color) != (current.part_id, current.color)
                                  for old, current in pairs)
                ids = [old.id for old, current in pairs
                       if ((old.part_id, old.color, old.pose, old.joint_angle)
                           != (current.part_id, current.color, current.pose, current.joint_angle))]
                model.pieces, model.index = restored.pieces, restored.index
                return {'undone':'replacement' if replacement else 'transform', 'instance_ids':ids, **self._registry.changed(model_id, model)}
            if not model.pieces:
                raise ValueError('Model is empty')
            last = model.pieces[-1]
            if last.submodel_id:
                group = list(submodels.lineage(model.submodels, last.submodel_id))[-1]
                groups = submodels.subtree(model.submodels, group)
                removed = []
                while model.pieces and model.pieces[-1].submodel_id in groups:
                    piece = model.pieces.pop()
                    model.index.remove(piece.id)
                    removed.append(piece.id)
                for child in groups:
                    del model.submodels[child]
                return {'undone':'submodel', 'submodel_id':group, 'instance_ids':list(reversed(removed)),
                        **self._registry.changed(model_id, model)}
            if last.build_step_id:
                removed = []
                while model.pieces and model.pieces[-1].build_step_id == last.build_step_id:
                    piece = model.pieces.pop()
                    model.index.remove(piece.id)
                    removed.append(piece.id)
                return {'undone': 'build_step', 'build_step_id': last.build_step_id,
                        'instance_ids': list(reversed(removed)), **self._registry.changed(model_id, model)}
            piece = model.pieces.pop()
            model.index.remove(piece.id)
            return {'instance_id': piece.id, **self._registry.changed(model_id, model)}

    def placement_preview_snapshot(self, model_id, expected_revision, placement_ids, *, owner=None):
        """Read a consistent base and alternative candidate snapshots; never mount them."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if not 1 <= len(placement_ids) <= 4 or len(set(placement_ids)) != len(placement_ids):
                raise ValueError('Provide one to four distinct placement IDs')
            def row(piece):
                return {**self._inventory_rules.reference_fields(model, piece.part_id), 'instance_id':piece.id, 'part_id': piece.part_id, 'ldraw_id': self._inventory_rules.catalog_part(model, piece.part_id).ldraw_id,
                        'color': piece.color, 'position_ldu': piece.pose.translation,
                        **({'joint_angle_deg': piece.joint_angle} if piece.joint_angle else {}),
                        'rotation_ldraw': piece.pose.rotation, 'quarter_turns': self._quarter_turns(piece.pose),
                        **(model.reference_frame.pose_data(piece.pose) if model.reference_frame else {})}
            alternatives = []
            for placement_id in placement_ids:
                if placement_id in model.candidates:
                    kind, pieces = 'single', (model.candidates[placement_id],)
                elif placement_id in model.pair_candidates:
                    kind, pieces = 'pair', model.pair_candidates[placement_id]
                elif placement_id in model.submodel_candidates:
                    candidate = model.submodel_candidates[placement_id]
                    source = self._registry.get(candidate.source_id, candidate.source_revision, owner=owner)
                    if submodels.validate_source(self, model, source):
                        raise ValueError('Insufficient parent inventory for submodel')
                    trial = SpatialHash()
                    trial.extend(model.index.all())
                    evaluated, reason = submodels.evaluate(self, model, source, candidate.pose,
                        candidate.anchor_id, trial, None, candidate.source_anchor_id)
                    if evaluated is None:
                        raise ValueError(f'Submodel placement no longer passes validation: {reason}')
                    kind, pieces = 'submodel', evaluated[0]
                else:
                    raise ValueError('Unknown placement at this revision; search again')
                alternatives.append({'placement_id': placement_id, 'kind': kind,
                                     'pieces': [{k:v for k,v in row(piece).items() if k != 'instance_id'} for piece in pieces]})
            return {'revision': model.revision, 'pieces': [row(piece) for piece in model.pieces],
                    'reference_frame': model.reference_frame.data() if model.reference_frame else None}, alternatives

    def transform_preview_snapshot(self, model_id, expected_revision, alternatives, *, owner=None):
        """Use actual dry-run rows to produce detached validated snapshots."""
        with self.lock:
            self._registry.get(model_id, expected_revision, owner=owner)
            if not 1 <= len(alternatives) <= 4:
                raise ValueError('Provide one to four transform alternatives')
            base = self.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
            results = []
            for changes in alternatives:
                result = self.transform_parts(model_id,expected_revision,changes,dry_run=True,owner=owner)
                updated = None
                if result['valid']:
                    rows = {r['instance_id']:r for r in result['changes']}
                    updated = {**base, 'pieces':[{**p, **{k:r[k] for k in ('position_ldu','rotation_ldraw')}
                        } if (r:=rows.get(p['instance_id'])) else p for p in base['pieces']]}
                results.append((result,updated))
            return base, results

    def inspect_model(self, model_id, *, include_geometry=False, owner=None, expected_revision=None,
                      instance_ids=None, bounds_ldu=None, limit=None, offset=0, include_connectors=False,
                      historical_revision=None):
        with self.lock:
            if historical_revision is not None and expected_revision is not None:
                raise ValueError('Specify either expected or historical revision')
            model = (self._registry.get(model_id, expected_revision, owner=owner) if historical_revision is None else
                     self._registry.get_revision(model_id, historical_revision, owner=owner))
            filtered = include_connectors or instance_ids is not None or bounds_ldu is not None or limit is not None or offset != 0
            pieces = model.pieces
            unknown_bounds = 0
            if include_connectors:
                from .connector_inspection import MAX_INSPECT_INSTANCES
                if limit is None:
                    limit = MAX_INSPECT_INSTANCES
                if limit > MAX_INSPECT_INSTANCES:
                    raise ValueError(f'Connector inspection limit must be at most {MAX_INSPECT_INSTANCES}')
            if filtered:
                if limit is None:
                    limit = 64
                if not 1 <= limit <= 128 or offset < 0:
                    raise ValueError('Inspection limit must be 1–128 and offset non-negative')
                if instance_ids is not None:
                    if not 1 <= len(instance_ids) <= 64 or len(set(instance_ids)) != len(instance_ids):
                        raise ValueError('Provide one to 64 distinct instance IDs')
                    if not set(instance_ids) <= {p.id for p in pieces}:
                        raise ValueError('Unknown inspection instance')
                    pieces = [p for p in pieces if p.id in instance_ids]
                if bounds_ldu is not None:
                    from .visual_feedback import intersects, validate_bounds
                    validate_bounds(bounds_ldu)
                    matched = []
                    for p in pieces:
                        bounds = geometry(model.index.get(p.id))['bounds_model_ldu']
                        if bounds is None:
                            unknown_bounds += 1
                        elif intersects(bounds,bounds_ldu):
                            matched.append(p)
                    pieces = matched
                total = len(pieces)
                pieces = pieces[offset:offset+limit]
            result = {**self._inventory_rules.geometry_notice(model), 'revision': model.revision, 'pieces': [
                {**self._inventory_rules.reference_fields(model, p.part_id), 'instance_id': p.id, 'part_id': p.part_id,
                 'ldraw_id': self._inventory_rules.catalog_part(model, p.part_id).ldraw_id, 'color': p.color, 'position_ldu': p.pose.translation,
                 **({'submodel_id': p.submodel_id} if p.submodel_id else {}),
                 **({'build_step_id': p.build_step_id} if p.build_step_id else {}),
                 'quarter_turns': self._quarter_turns(p.pose), 'rotation_ldraw': p.pose.rotation,
                 **({'joint_angle_deg': p.joint_angle} if p.joint_angle else {}),
                 'contacts': p.contacts, 'checks': self._checks(p.connection_types), 'hinge_angles_deg': p.hinge_angles,
                 **({'geometry': geometry(model.index.get(p.id))} if include_geometry else {}),
                 **(model.reference_frame.pose_data(p.pose) if model.reference_frame else {})}
                for p in pieces
            ]}
            if include_connectors:
                from .connector_inspection import describe_profile
                approximate = any(p.part_id in model.mold_references for p in model.pieces)
                for piece, row in zip(pieces, result['pieces']):
                    placed = model.index.get(piece.id)
                    row.update(describe_profile(self.mechanics, placed.info, pose=piece.pose,
                               instance_id=piece.id, index=model.index,
                               approximate=approximate))
            if filtered:
                result['selection'] = {'total_matches':total,'offset':offset,'returned':len(pieces),
                                       'has_more':offset+len(pieces)<total,'unknown_bounds':unknown_bounds}
            result['reference_frame'] = model.reference_frame.data() if model.reference_frame else None
            if model.construction_space is not None:
                result['construction_space'] = model.construction_space.model_dump(mode='json')
            if model.submodels:
                result['submodels'] = self._submodel_rows(model)
            if self._inventory_rules.stock(model) is not None:
                result['inventory'] = self._inventory_rules.inventory(model)
                if model.color_inventory is not None:
                    result['inventory_mode'] = 'color'
            if model.name is not None:
                result['name'] = model.name
            return result

    def export_model(self, model_id, expected_revision, *, owner=None, historical=False):
        with self.lock:
            model = (self._registry.get_revision(model_id, expected_revision, owner=owner) if historical else
                     self._registry.get(model_id, expected_revision, owner=owner))
            if not model.pieces:
                raise ValueError('Model is empty')
            lines = submodels.export_lines(self, model)
            mpd = '\n'.join(lines) + '\n'
            return {
                'filename': 'model.mpd', 'model_id': model_id, 'revision': model.revision,
                'mpd': mpd, 'sha256': sha256(mpd.encode()).hexdigest(),
                'bom': self._inventory_rules.bom(model),
                **({'submodels': self._submodel_rows(model)} if model.submodels else {}),
                **({'inventory': self._inventory_rules.inventory(model), 'inventory_mode': 'color'}
                   if model.color_inventory is not None else {}),
                'formblocks_commit': FORMBLOCKS_COMMIT, 'physical_build': 'not_tested',
                **({'mold_references': model.mold_references, 'geometry_approximate': any(p.part_id in model.mold_references for p in model.pieces)} if model.mold_references else {}),
            }
