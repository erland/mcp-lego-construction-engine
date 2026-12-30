"""State and construction contract shared by local MCP clients."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from uuid import uuid4

from app.connect import Pose, SpatialHash

from .model_inventory import ModelInventory
from .model_state import Model, ModelRegistry, Piece
from . import (submodels, submodel_mount, build_steps, construction_options,
    construction_space, inventory_alternatives, connector_requirements as connector_rules)
from .mechanics import FORMBLOCKS_COMMIT, ROTATIONS, Mechanics
from .placement_intent import geometry
# Keep the existing public imports from engine stable.
from .placement_validation import (PlacementFilter, PositionLDU, RotationLDraw, PreparedPlacementFilters,
    mechanical_rejection, PositionPreference)
from .placement_report import checks, quarter_turns
from . import gear_mesh, mechanism, model_edits, placement_diagnosis, placement_search, revision_diff, symmetric_placement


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

    @property
    def storage(self):
        """The database models are kept in, or None when they live in memory."""
        return self._registry.storage

    def list_models(self, limit=32, offset=0, *, owner=None):
        return self._registry.list_models(limit, offset, owner=owner)

    def rename_model(self, model_id, expected_revision, name, *, owner=None):
        return self._registry.rename_model(model_id, expected_revision, name, owner=owner)

    def set_model_frame(self, model_id, expected_revision, frame, *, owner=None):
        return self._registry.set_model_frame(model_id, expected_revision, frame, owner=owner)

    def set_mechanism(self, model_id, expected_revision, fixed=(), sliders=(), *, owner=None):
        return self._registry.set_mechanism(model_id, expected_revision, fixed, sliders, owner=owner)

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

    def copy_revision(self, model_id, source_revision, *, owner=None, add_inventory=None,
                      allow_mold_references=False, catalog_database=None):
        return self._registry.copy_revision(model_id, source_revision, owner=owner, add_inventory=add_inventory,
            allow_mold_references=allow_mold_references, catalog_database=catalog_database)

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

    def compare_model_revisions(self, model_id, from_revision, to_revision, *, owner=None):
        with self.lock:
            before, after = (self._registry.get_revision(model_id, revision, owner=owner)
                             for revision in (from_revision, to_revision))
            return {'model_id': model_id, 'from_revision': from_revision, 'to_revision': to_revision,
                    **revision_diff.compare(before, after)}

    def list_portal_models(self, limit=32, offset=0, *, owner=None, query=None):
        return self._registry.list_portal_models(limit, offset, owner=owner, query=query)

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
        instead = inventory_alternatives.alternatives(self, model, part_id, color)
        return {**self._inventory_rules.geometry_notice(model), **self._inventory_rules.reference_fields(model, part_id), 'revision': model.revision, 'candidates': [], 'rejected': {}, 'filtered_out': 0,
                **({'in_stock_instead': instead} if instead else {}),
                'complete': True, 'truncated_by': None,
                'diagnostic': 'insufficient_inventory', 'inventory': shortage}

    def list_parts(self, model_id, query='', category=None, limit=32, offset=0, *,
                   required_connections=None, min_size_ldu=None, max_size_ldu=None,
                   allow_horizontal_rotation=True, minimum_quantity=None, color=None, simple_first=False,
                   owner=None):
        with self.lock:
            model = self._model(model_id, owner=owner)
            return self._inventory_rules.list_parts(model, query, category, limit, offset,
                required_connections=required_connections, min_size_ldu=min_size_ldu,
                max_size_ldu=max_size_ldu, allow_horizontal_rotation=allow_horizontal_rotation,
                minimum_quantity=minimum_quantity, color=color, simple_first=simple_first)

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
                                 anchor_id, *, source_anchor_id=None, placement_filter=None, frame_filter=None, limit=8, owner=None,
                                 connector_requirements=None):
        with self.lock:
            if model_id == submodel_id:
                raise ValueError('Cannot mount a model on itself')
            parent = self._registry.get(model_id, expected_revision, owner=owner)
            source = self._registry.get(submodel_id, submodel_revision, owner=owner)
            required = connector_rules.prepare_submodel(self.mechanics, parent, source, self._inventory_rules,
                                                        connector_requirements)
            return submodels.search(self, model_id, parent, submodel_id, source, anchor_id,
                                    source_anchor_id, placement_filter, frame_filter, limit, required)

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
                                                candidate.anchor_id, trial, group_id, candidate.source_anchor_id,
                                                candidate.requirements)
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

    def build_step(self, model_id, expected_revision, parts=None, *, dry_run=True, owner=None, repeat=None,
                   steps=None, submodel=None):
        """Apply one ordered step, or several, each as its own revision, or mount a draft."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if sum(value is not None for value in (parts, steps, submodel)) != 1:
                raise ValueError('Provide exactly one of parts, steps or submodel')
            if submodel is not None:
                if repeat is not None:
                    raise ValueError('repeat does not apply to a submodel')
                result = submodel_mount.mount(self, model_id, expected_revision, submodel,
                                              dry_run=dry_run, owner=owner)
            elif steps is not None:
                result = build_steps.run(self, model_id, model, steps, dry_run=dry_run, repeat=repeat)
            else:
                result, pieces, trial = build_steps.evaluate(self, model, parts, repeat=repeat, model_id=model_id)
                if result['valid'] and not dry_run:
                    model.pieces.extend(pieces)
                    model.index = trial
                    for row, piece in zip(result['parts'], pieces):
                        row['instance_id'] = piece.id
                    build_steps.declare_slides(model, parts, result['parts'], pieces)
                    result = {**result, 'applied': True, 'build_step_id': pieces[0].build_step_id,
                              **self._registry.changed(model_id, model)}
            if (left := build_steps.remaining_parts(self, model)) is not None:
                result['remaining_parts'] = left
            return result

    def seed_part(self, model_id, expected_revision, part_id, color=16, *, owner=None, include_change_summary=False,
                  pose=None):
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            self._inventory_rules.part(model, part_id, color)
            if model.pieces:
                raise ValueError('Model already has a seed')
            self._inventory_rules.require_inventory(model, part_id, color, 1)
            return self._append(model_id, model, part_id, color, pose or Pose(), include_change_summary=include_change_summary)

    def find_construction_options(self, model_id, expected_revision, part, placement=None,
                                  *, limit=8, budget=None, owner=None):
        """Search available part/color rows and verified poses without mounting."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            return construction_options.search(self, model_id, model, part, placement, limit, budget, owner)

    def mount(self, model_id, expected_revision, placement_id, *, owner=None, include_change_summary=False):
        """Mount whatever a search returned under this ID: a part, a pair or a draft."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if placement_id in model.submodel_candidates:
                return self.add_submodel(model_id, expected_revision, placement_id, owner=owner)
            add = self.add_placement_pair if placement_id in model.pair_candidates else self.add_part
            return add(model_id, expected_revision, placement_id, owner=owner,
                       include_change_summary=include_change_summary)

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

    def _preview_row(self, model, piece):
        return {**self._inventory_rules.reference_fields(model, piece.part_id), 'instance_id':piece.id,
                'part_id': piece.part_id, 'ldraw_id': self._inventory_rules.catalog_part(model, piece.part_id).ldraw_id,
                'color': piece.color, 'position_ldu': piece.pose.translation,
                **({'joint_angle_deg': piece.joint_angle} if piece.joint_angle else {}),
                **({'compression_ldu': piece.compression} if piece.compression else {}),
                **({'bend_deg': list(piece.bend)} if piece.bend else {}),
                'rotation_ldraw': piece.pose.rotation, 'quarter_turns': quarter_turns(piece.pose),
                **(model.reference_frame.pose_data(piece.pose) if model.reference_frame else {})}

    def step_preview_snapshot(self, model_id, expected_revision, parts, *, repeat=None, owner=None):
        """The model and the parts of a build step where they would go, accepted or not."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            drawn = []
            result, _, _ = build_steps.evaluate(self, model, parts, repeat=repeat, drawn=drawn)
            base = {'revision': model.revision, 'pieces': [self._preview_row(model, p) for p in model.pieces],
                    'reference_frame': model.reference_frame.data() if model.reference_frame else None}
            rows = [{**self._preview_row(model, piece), 'instance_id': f'new-{i+1}', 'ref': ref,
                     **({'refused': reason} if reason else {})}
                    for i, (ref, piece, reason) in enumerate(drawn)]
            return base, rows, result

    def placement_preview_snapshot(self, model_id, expected_revision, placement_ids, *, owner=None):
        """Read a consistent base and alternative candidate snapshots; never mount them."""
        with self.lock:
            model = self._registry.get(model_id, expected_revision, owner=owner)
            if not 1 <= len(placement_ids) <= 4 or len(set(placement_ids)) != len(placement_ids):
                raise ValueError('Provide one to four distinct placement IDs')
            row = lambda piece: self._preview_row(model, piece)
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
                        candidate.anchor_id, trial, None, candidate.source_anchor_id, candidate.requirements)
                    if evaluated is None:
                        raise ValueError(f'Submodel placement no longer passes validation: {reason}')
                    kind, pieces = 'submodel', evaluated[0]
                else:
                    raise ValueError('Unknown placement at this revision; search again')
                alternatives.append({'placement_id': placement_id, 'kind': kind,
                                     'pieces': [{k:v for k,v in row(piece).items() if k != 'instance_id'} for piece in pieces]})
            return {'revision': model.revision, 'pieces': [row(piece) for piece in model.pieces],
                    'reference_frame': model.reference_frame.data() if model.reference_frame else None}, alternatives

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
            meshes = gear_mesh.meshing(self.mechanics, [model.index.get(p.id) for p in model.pieces])
            declared = mechanism.describe(model)
            result = {**self._inventory_rules.geometry_notice(model), 'revision': model.revision,
                      **({'mechanism': declared} if declared else {}), 'pieces': [
                {**self._inventory_rules.reference_fields(model, p.part_id), 'instance_id': p.id, 'part_id': p.part_id,
                 'ldraw_id': self._inventory_rules.catalog_part(model, p.part_id).ldraw_id, 'color': p.color, 'position_ldu': p.pose.translation,
                 **({'submodel_id': p.submodel_id} if p.submodel_id else {}),
                 **({'build_step_id': p.build_step_id} if p.build_step_id else {}),
                 'quarter_turns': quarter_turns(p.pose), 'rotation_ldraw': p.pose.rotation,
                 **({'joint_angle_deg': p.joint_angle} if p.joint_angle else {}),
                 **({'compression_ldu': p.compression} if p.compression else {}),
                 **({'bend_deg': list(p.bend)} if p.bend else {}),
                 'contacts': p.contacts, 'checks': checks(p.connection_types), 'hinge_angles_deg': p.hinge_angles,
                 **({'meshes_with': meshes[p.id]} if p.id in meshes else {}),
                 **({'loose': True} if p.loose else {}),
                 **({'geometry': geometry(model.index.get(p.id))} if include_geometry else {}),
                 **(model.reference_frame.pose_data(p.pose) if model.reference_frame else {})}
                for p in pieces
            ]}
            if include_connectors:
                from .connector_inspection import describe_profile
                for piece, row in zip(pieces, result['pieces']):
                    placed = model.index.get(piece.id)
                    row.update(describe_profile(self.mechanics, placed.info, pose=piece.pose,
                               instance_id=piece.id, index=model.index,
                               approximate=piece.part_id in model.mold_references))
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

    # Public operations implemented in focused modules; each takes the engine first.
    # Verified placements for one part: filtering, ranking and search budgets.
    find_placements = placement_search.find_placements
    # Why an exact pose is or is not valid.
    diagnose_placement = placement_diagnosis.diagnose_placement
    placement_diagnosis_snapshot = placement_diagnosis.placement_diagnosis_snapshot
    # Mirrored pairs of placements.
    find_symmetric_placements = symmetric_placement.find_symmetric_placements
    add_placement_pair = symmetric_placement.add_placement_pair
    # Atomic changes to mounted pieces and submodels, and undoing them.
    transform_parts = model_edits.transform_parts
    replace_parts = model_edits.replace_parts
    remove_parts = model_edits.remove_parts
    move_part = model_edits.move_part
    transform_submodel = model_edits.transform_submodel
    detach_submodel = model_edits.detach_submodel
    submodel_transform_preview_snapshot = model_edits.submodel_transform_preview_snapshot
    set_joint_angle = model_edits.set_joint_angle
    swing_parts = model_edits.swing_parts
    undo = model_edits.undo
    transform_preview_snapshot = model_edits.transform_preview_snapshot
