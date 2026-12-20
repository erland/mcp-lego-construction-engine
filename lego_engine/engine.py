"""State and construction contract shared by local MCP clients."""
from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256
from heapq import nsmallest
from itertools import islice
from math import isclose, isfinite, dist
from threading import RLock
from uuid import uuid4

from app.connect import Pose, SpatialHash
from app.connect.vec import determinant, dot

from .inventory import ColorInventoryEntry
from . import submodels
from .mechanics import FORMBLOCKS_COMMIT, ROTATIONS, Mechanics
from .placement_intent import geometry
from .model_frame import ModelFrame
from .part_transform import MAX_CHANGES, MAX_SNAP_BRANCHES, SnapTransform
from .symmetry import AXES, EPSILON, mesh_mirror_axes, mirror_pose

MAX_POSES = 256
MAX_PREFERENCE_PROPOSALS = 16384
MAX_DIAGNOSTIC_SUGGESTIONS = 3
PositionLDU = tuple[float, float, float]
RotationLDraw = tuple[float, float, float, float, float, float, float, float, float]


@dataclass(frozen=True)
class PlacementFilter:
    position_ldu: PositionLDU | None = None
    position_tolerance_ldu: float = 0.001
    bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None
    quarter_turns: list[int] | None = None
    rotation_ldraw: RotationLDraw | None = None

    def __post_init__(self):
        if not isfinite(self.position_tolerance_ldu) or self.position_tolerance_ldu < 0:
            raise ValueError('Position tolerance must be finite and non-negative')
        if self.position_ldu is not None and not all(map(isfinite, self.position_ldu)):
            raise ValueError('Position must be finite')
        if self.bounds_ldu is not None:
            lower, upper = self.bounds_ldu
            if any(not isfinite(lo) or not isfinite(hi) or hi < lo for lo, hi in zip(lower, upper)):
                raise ValueError('Bounds must be finite and ordered as [min_xyz, max_xyz]')
        if self.quarter_turns is not None and (
            not self.quarter_turns or any(turn not in range(4) for turn in self.quarter_turns)
        ):
            raise ValueError('Quarter turns must contain values from 0 to 3')
        if self.rotation_ldraw is not None and not all(map(isfinite, self.rotation_ldraw)):
            raise ValueError('Rotation must be finite')

    def matches(self, pose):
        xyz = pose.translation
        if self.position_ldu is not None and any(
            abs(value - target) > self.position_tolerance_ldu for value, target in zip(xyz, self.position_ldu)
        ):
            return False
        if self.bounds_ldu is not None:
            lower, upper = self.bounds_ldu
            if any(not lo <= value <= hi for value, lo, hi in zip(xyz, lower, upper)):
                return False
        if self.quarter_turns is not None and pose.rotation not in (
            ROTATIONS[turn] for turn in self.quarter_turns
        ):
            return False
        return self.rotation_ldraw is None or all(
            isclose(actual, target, rel_tol=0, abs_tol=1e-6)
            for actual, target in zip(pose.rotation, self.rotation_ldraw)
        )


@dataclass(frozen=True)
class Piece:
    id: str
    part_id: str
    color: int
    pose: Pose
    contacts: tuple[str, ...] = ()
    connection_types: tuple[str, ...] = ()
    hinge_angles: tuple[float, ...] = ()
    submodel_id: str | None = None


@dataclass
class Model:
    allowed: frozenset[str] | None
    owner: str | None = None
    inventory: dict[str, int] | None = None
    color_inventory: dict[tuple[str, int], int] | None = None
    revision: int = 0
    name: str | None = None
    reference_frame: ModelFrame | None = None
    pieces: list[Piece] = field(default_factory=list)
    index: SpatialHash = field(default_factory=SpatialHash)
    candidates: dict[str, Piece] = field(default_factory=dict)
    pair_candidates: dict[str, tuple[Piece, Piece]] = field(default_factory=dict)
    transform_undo: list[dict] | dict | None = None
    mold_references: dict = field(default_factory=dict)
    submodels: dict = field(default_factory=dict)
    submodel_candidates: dict = field(default_factory=dict)


class Engine:
    def __init__(self, mechanics: Mechanics, storage=None):
        self.mechanics = mechanics
        self.storage = storage
        self.models: dict[str, Model] = {}
        self.lock = RLock()

    def create_model(self, allowed_parts=None, *, inventory=None, color_inventory=None, name=None, owner=None,
                     allow_mold_references=False, catalog_database=None):
        with self.lock:
            parts = None if allowed_parts is None else frozenset(allowed_parts)
            if inventory is not None and color_inventory is not None:
                raise ValueError('Choose inventory or color_inventory, not both')
            stock = None if inventory is None else dict(inventory)
            if stock is not None and any(type(count) is not int or count < 0 for count in stock.values()):
                raise ValueError('Inventory quantities must be non-negative integers')
            entries = None if color_inventory is None else [
                ColorInventoryEntry.model_validate(row) for row in color_inventory]
            declared = set(parts or ()) | set(stock or ()) | {row.part_id for row in entries or ()}
            mold_references = {}
            if allow_mold_references:
                if entries is None:
                    raise ValueError('Mold references require finite color_inventory')
                from .mold_inventory import resolve_mold_references, source_id
                requested = {row.part_id for row in entries if source_id(row.part_id) is not None
                             and not self.mechanics.capabilities(row.part_id)}
                mold_references = resolve_mold_references(self.mechanics,
                    [source_id(part) for part in requested], database=catalog_database)
            unsupported = sorted(part for part in declared if part not in mold_references
                                 and not self.mechanics.capabilities(part))
            if unsupported:
                raise ValueError(f'Unsupported parts: {", ".join(unsupported)}')
            colored = None if entries is None else {}
            for row in entries or ():
                self._validate_color(row.color, physical=True)
                key = (row.part_id if row.part_id in mold_references else self.mechanics.canonical_part_id(row.part_id), row.color)
                if key in colored:
                    raise ValueError(f'Duplicate canonical color inventory entry: {key[0]} color {key[1]}')
                colored[key] = row.quantity
            model_id = uuid4().hex
            model = Model(parts, owner=owner, inventory=stock, color_inventory=colored, name=self._name(name), mold_references=mold_references)
            if self.storage is not None:
                self.storage.create(model_id, owner, self._snapshot(model))
            self.models[model_id] = model
            return {'model_id': model_id, 'revision': 0,
                    **({'mold_references': mold_references} if mold_references else {})}

    @staticmethod
    def _snapshot(model):
        return {
            'allowed': None if model.allowed is None else sorted(model.allowed),
            'inventory': model.inventory,
            **({'color_inventory': [{'part_id': part, 'color': color, 'quantity': count}
                                    for (part, color), count in sorted(model.color_inventory.items())]}
               if model.color_inventory is not None else {}),
            **({'mold_references': model.mold_references} if model.mold_references else {}),
            **({'submodels': model.submodels} if model.submodels else {}),
            'name': model.name,
            'reference_frame': model.reference_frame.data() if model.reference_frame else None,
            'pieces': Engine._piece_rows(model.pieces),
            'transform_undo': model.transform_undo,
        }

    @staticmethod
    def _piece_rows(pieces):
        return [{'id': p.id, 'part_id': p.part_id, 'color': p.color, 'pose': p.pose.as_list(),
                 'contacts': p.contacts, 'connection_types': p.connection_types, 'hinge_angles': p.hinge_angles,
                 **({'submodel_id': p.submodel_id} if p.submodel_id else {})}
                for p in pieces]

    def _restore(self, owner, revision, snapshot):
        allowed = snapshot['allowed']
        model = Model(None if allowed is None else frozenset(allowed), owner=owner,
                      inventory=snapshot['inventory'],
                      color_inventory=({(row['part_id'], row['color']): row['quantity']
                                        for row in snapshot['color_inventory']}
                                       if snapshot.get('color_inventory') is not None else None),
                      revision=revision, name=snapshot.get('name'),
                      reference_frame=ModelFrame(**snapshot['reference_frame']) if snapshot.get('reference_frame') else None,
                      transform_undo=snapshot.get('transform_undo'), mold_references=snapshot.get('mold_references', {}),
                      submodels=snapshot.get('submodels', {}))
        for row in snapshot['pieces']:
            pose = Pose.from_ldraw(row['pose'][:3], row['pose'][3:])
            piece = Piece(row['id'], row['part_id'], row['color'], pose, tuple(row['contacts']),
                          tuple(row['connection_types']), tuple(row['hinge_angles']), row.get('submodel_id'))
            model.index.put(self.mechanics.placed(piece.id, len(model.pieces), self._geometry_id(model, piece.part_id), pose))
            model.pieces.append(piece)
        return model

    def _model(self, model_id, expected_revision=None, *, owner=None):
        model = self.models.get(model_id)
        if self.storage is not None:
            row = self.storage.load(model_id, owner)
            if row is None:
                raise ValueError('Unknown model')
            revision, snapshot = row
            if model is None or model.owner != owner or model.revision != revision:
                model = self._restore(owner, revision, snapshot)
                self.models[model_id] = model
        if model is None or model.owner != owner:
            raise ValueError('Unknown model')
        if expected_revision is not None and model.revision != expected_revision:
            raise ValueError(f'Stale revision: current revision is {model.revision}')
        return model

    def list_models(self, limit=32, offset=0, *, owner=None):
        with self.lock:
            if not 1 <= limit <= 64 or offset < 0:
                raise ValueError('Limit must be between 1 and 64 and offset must be nonnegative')
            if self.storage is not None:
                return self.storage.list_models(owner, limit, offset)
            return list(islice(
                ({'model_id': key, 'revision': model.revision, 'piece_count': len(model.pieces),
                  **({'name': model.name} if model.name is not None else {})}
                 for key, model in reversed(self.models.items()) if model.owner == owner),
                offset, offset + limit))

    @staticmethod
    def _name(name):
        if name is None:
            return None
        name = name.strip()
        if len(name) > 100 or any(ord(char) < 32 or ord(char) == 127 for char in name):
            raise ValueError('Model name must contain at most 100 printable characters')
        return name or None

    def rename_model(self, model_id, expected_revision, name, *, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            model.name = self._name(name)
            return self._changed(model_id, model)

    def set_model_frame(self, model_id, expected_revision, frame, *, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            if model.reference_frame == frame:
                return {'revision': model.revision, 'reference_frame': frame.data()}
            model.reference_frame = frame
            return {**self._changed(model_id, model), 'reference_frame': frame.data()}

    def duplicate_model(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            snapshot = self._snapshot(model)
            snapshot['inventory'] = None if model.inventory is None else dict(model.inventory)
            snapshot['transform_undo'] = None  # edit history belongs to the original instance IDs
            snapshot['name'] = ((model.name or f'Modell {model_id[:8]}')[:92] + ' (kopia)')
            ids = {row['id']: uuid4().hex for row in snapshot['pieces']}
            groups = {group: uuid4().hex for group in model.submodels}
            if groups:
                snapshot['submodels'] = submodels.remap_groups(model.submodels, groups)
            for row in snapshot['pieces']:
                if 'submodel_id' in row:
                    row['submodel_id'] = groups[row['submodel_id']]
                row['id'] = ids[row['id']]
                row['contacts'] = [ids[contact] for contact in row['contacts']]
            new_id = uuid4().hex
            copy = self._restore(owner, 0, snapshot)
            if self.storage is not None:
                self.storage.create(new_id, owner, snapshot)
            self.models[new_id] = copy
            return {'model_id': new_id, 'revision': 0}

    def delete_model(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            self._model(model_id, expected_revision, owner=owner)
            if self.storage is not None:
                self.storage.delete(model_id, owner, expected_revision)
            del self.models[model_id]

    @staticmethod
    def _geometry_id(model, part_id):
        reference = model.mold_references.get(part_id)
        return reference['ldraw_id'] if reference else part_id

    def _canonical_id(self, model, part_id):
        return part_id if part_id in model.mold_references else self.mechanics.canonical_part_id(part_id)

    def _catalog_part(self, model, part_id):
        part = self.mechanics.catalog_part(self._geometry_id(model, part_id))
        reference = model.mold_references.get(part_id)
        return replace(part, part_id=part_id, description=reference['source_name']) if part and reference else part

    @staticmethod
    def _reference_fields(model, part_id):
        if part_id in model.mold_references:
            return {'mechanical_reference': model.mold_references[part_id], 'geometry_approximate': True}
        return {}

    @staticmethod
    def _geometry_notice(model):
        return {'model_uses_mold_references': True,
                'validation_basis': 'related_geometry_for_approximate_parts',
                'physical_fit': 'not_verified'} if model.mold_references else {}

    def _bom(self, model):
        totals = Counter(((self._canonical_id(model, piece.part_id) if model.color_inventory is not None
                           else self._catalog_part(model, piece.part_id).ldraw_id), piece.color)
                         for piece in model.pieces)
        return [{**self._reference_fields(model, part), 'part_id': part, 'color': color, 'quantity': count}
                for (part, color), count in sorted(totals.items())]

    @staticmethod
    def _inventory_mode(model):
        return 'color' if model.color_inventory is not None else 'part' if model.inventory is not None else 'unlimited'

    def _stock_key(self, model, part_id, color):
        return ((self._canonical_id(model, part_id), color)
                if model.color_inventory is not None else part_id)

    @staticmethod
    def _stock(model):
        return model.color_inventory if model.color_inventory is not None else model.inventory

    @staticmethod
    def _stock_fields(key):
        return {'part_id':key[0], 'color':key[1]} if isinstance(key, tuple) else {'part_id':key}

    def _usage(self, model, pieces):
        return Counter(self._stock_key(model, p.part_id, p.color) for p in pieces)

    def _inventory(self, model):
        stock = self._stock(model)
        if stock is None:
            return None
        used = self._usage(model, model.pieces)
        return [{**self._stock_fields(key), **self._reference_fields(model, key[0] if isinstance(key, tuple) else key), 'total': count, 'used': used[key],
                 'remaining': count - used[key]}
                for key, count in sorted(stock.items())]

    def model_details(self, model_id, *, owner=None):
        with self.lock:
            model = self._model(model_id, owner=owner)
            return {'model_id': model_id, 'name': model.name, 'revision': model.revision,
                    'piece_count': len(model.pieces), 'bom': self._bom(model),
                    'inventory': self._inventory(model), 'inventory_mode': self._inventory_mode(model),
                    **({'mold_references': model.mold_references} if model.mold_references else {}),
                    **({'submodels': self._submodel_rows(model)} if model.submodels else {}),
                    'allowed_parts': None if model.allowed is None else sorted(model.allowed)}

    def _part(self, model, part_id, color):
        if model.allowed is not None and part_id not in model.allowed:
            raise ValueError('Part is not allowed in this model')
        if not self.mechanics.capabilities(self._geometry_id(model, part_id)):
            raise ValueError('Part is unsupported for the current placement families')
        self._validate_color(color)

    def _validate_color(self, color, *, physical=False):
        if (type(color) is not int or color == 24 or (physical and color == 16)
                or (color != 16 and self.mechanics.library.colours().get(color) is None)):
            raise ValueError('Unknown or invalid LDraw part color' + (' for color inventory' if physical else ''))

    def _inventory_shortage(self, model, part_id, color, required):
        stock = self._stock(model)
        if stock is None:
            return None
        key = self._stock_key(model, part_id, color)
        remaining = stock.get(key, 0) - self._usage(model, model.pieces)[key]
        if remaining < required:
            return {**self._stock_fields(key), 'required': required, 'remaining': remaining}
        return None

    def _require_inventory(self, model, part_id, color, required):
        shortage = self._inventory_shortage(model, part_id, color, required)
        if shortage is not None:
            raise ValueError(f'Insufficient inventory for {part_id} (color {color}): '
                             f'requires {required}, {shortage["remaining"]} remaining')

    def _inventory_search_result(self, model, part_id, color, required):
        shortage = self._inventory_shortage(model, part_id, color, required)
        if shortage is None:
            return None
        return {**self._geometry_notice(model), **self._reference_fields(model, part_id), 'revision': model.revision, 'candidates': [], 'rejected': {}, 'filtered_out': 0,
                'complete': True, 'truncated_by': None,
                'diagnostic': 'insufficient_inventory', 'inventory': shortage}

    def list_parts(self, model_id, query='', category=None, limit=32, offset=0, *,
                   required_connections=None, min_size_ldu=None, max_size_ldu=None,
                   allow_horizontal_rotation=True, minimum_quantity=None, color=None, owner=None):
        with self.lock:
            model = self._model(model_id, owner=owner)
            if not 1 <= limit <= 64 or offset < 0:
                raise ValueError('Limit must be between 1 and 64 and offset must be nonnegative')
            if minimum_quantity is not None and (type(minimum_quantity) is not int or minimum_quantity < 1):
                raise ValueError('Minimum quantity must be a positive integer')
            for size in (min_size_ldu, max_size_ldu):
                if size is not None and (len(size) != 3 or any(not isfinite(v) or v < 0 for v in size)):
                    raise ValueError('Size must contain three finite nonnegative LDU dimensions')
            if min_size_ldu is not None and max_size_ldu is not None and any(
                lo > hi for lo, hi in zip(min_size_ldu, max_size_ldu)
            ):
                raise ValueError('Minimum size must not exceed maximum size')
            if color is not None:
                self._validate_color(color, physical=True)
            required = set(required_connections or ())
            query = ' '.join(query.casefold().split())
            category = category.strip().casefold() if category else None
            stock = self._stock(model)
            used = self._usage(model, model.pieces) if stock is not None else None
            if model.color_inventory is not None:
                # A canonical stock row is listed once per color. Preserve an
                # explicit alias query/allowlist when selecting its lookup ID.
                ids = {}
                for part_id in sorted(model.allowed if model.allowed is not None
                                      else {part for part, _ in stock}):
                    canonical = self._canonical_id(model, part_id)
                    if canonical not in ids or part_id == canonical:
                        ids[canonical] = part_id
                match = self._catalog_part(model, query) if query else None
                if match is not None and (model.allowed is None or query in model.allowed):
                    ids[self._canonical_id(model, query)] = query
                catalog = ((self._catalog_part(model, ids[part]), c, stock[(part, c)] - used[(part, c)])
                           for part, c in sorted(stock) if part in ids and (color is None or c == color))
            elif model.inventory is not None:
                ids = model.inventory.keys()
                if model.allowed is not None:
                    ids = ids & model.allowed
                catalog = ((self._catalog_part(model, part), None, stock[part] - used[part])
                           for part in sorted(ids))
            elif model.allowed is not None:
                catalog = ((self._catalog_part(model, part), None, None) for part in sorted(model.allowed))
            elif query and (match := self._catalog_part(model, query)) is not None:
                catalog = ((match, None, None),)
            else:
                catalog = ((part, None, None) for part in self.mechanics.catalog)

            def size_matches(size):
                orientations = (size, (size[2], size[1], size[0])) if allow_horizontal_rotation else (size,)
                return any(
                    (min_size_ldu is None or all(v >= lo - 0.01 for v, lo in zip(candidate, min_size_ldu)))
                    and (max_size_ldu is None or all(v <= hi + 0.01 for v, hi in zip(candidate, max_size_ldu)))
                    for candidate in orientations
                )

            def matching():
                for part, stock_color, remaining in catalog:
                    if part is None or (category is not None and part.category.casefold() != category):
                        continue
                    if query not in ' '.join(f'{part.part_id} {part.ldraw_id} {part.description} {model.mold_references.get(part.part_id, {}).get("source_id", "")}'.casefold().split()):
                        continue
                    if minimum_quantity is not None and remaining is not None and remaining < minimum_quantity:
                        continue
                    connections = self.mechanics.capabilities(self._geometry_id(model, part.part_id))
                    if not connections or not required.issubset(connections):
                        continue
                    size = self.mechanics.catalog_size(self._geometry_id(model, part.part_id))
                    if not size_matches(size):
                        continue
                    yield {**self._reference_fields(model, part.part_id), 'part_id': part.part_id, 'description': part.description, 'category': part.category,
                           'ldraw_id': part.ldraw_id, 'connections': connections, 'size_ldu': size,
                           **({'color': stock_color, 'canonical_part_id': self._canonical_id(model, part.part_id)}
                              if stock_color is not None else {}),
                           **({'quantity_remaining': remaining} if stock is not None else {})}

            return list(islice(matching(), offset, offset + limit))

    def _changed(self, model_id, model, *, keep_transform_undo=False):
        if not keep_transform_undo:
            model.transform_undo = None
        if self.storage is not None:
            try:
                self.storage.save(model_id, model.owner, model.revision, self._snapshot(model))
            except Exception:
                # The durable row is authoritative, even if a connection failed
                # during commit. Discard local edits/candidates and reload next time.
                self.models.pop(model_id, None)
                raise
        model.revision += 1
        model.candidates.clear()
        model.pair_candidates.clear()
        model.submodel_candidates.clear()
        return {'revision': model.revision}

    def _append(self, model_id, model, part_id, color, pose, contacts=(), connection_types=(), hinge_angles=(), *, include_change_summary=False):
        piece = Piece(uuid4().hex, part_id, color, pose, contacts, connection_types, hinge_angles)
        placed = self.mechanics.placed(piece.id, len(model.pieces), self._geometry_id(model, part_id), pose)
        model.index.put(placed)
        model.pieces.append(piece)
        return {'instance_id': piece.id, **self._geometry_notice(model), **self._reference_fields(model, part_id), **self._changed(model_id, model),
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
        """Create an independent draft from the parent's current remaining stock."""
        with self.lock:
            parent = self._model(model_id, expected_revision, owner=owner)
            used = self._usage(parent, parent.pieces) if self._stock(parent) is not None else Counter()
            stock = self._stock(parent)
            remaining = None if stock is None else {key: count-used[key] for key,count in stock.items()}
            child = Model(parent.allowed, owner=owner,
                          inventory=remaining if parent.inventory is not None else None,
                          color_inventory=remaining if parent.color_inventory is not None else None,
                          name=self._name(name) or 'Delmodell',
                          mold_references=dict(parent.mold_references))
            child_id = uuid4().hex
            if self.storage is not None:
                self.storage.create(child_id, owner, self._snapshot(child))
            self.models[child_id] = child
            return {'model_id': child_id, 'revision': 0, 'parent_revision': parent.revision,
                    'inventory_reserved': False}

    def find_submodel_placements(self, model_id, expected_revision, submodel_id, submodel_revision,
                                 anchor_id, *, source_anchor_id=None, placement_filter=None, frame_filter=None, limit=8, owner=None):
        with self.lock:
            if model_id == submodel_id:
                raise ValueError('Cannot mount a model on itself')
            parent = self._model(model_id, expected_revision, owner=owner)
            source = self._model(submodel_id, submodel_revision, owner=owner)
            return submodels.search(self, model_id, parent, submodel_id, source, anchor_id,
                                    source_anchor_id, placement_filter, frame_filter, limit)

    def add_submodel(self, model_id, expected_revision, placement_id, *, owner=None):
        """Atomically mount a revision-bound, independently validated copy."""
        with self.lock:
            parent = self._model(model_id, expected_revision, owner=owner)
            candidate = parent.submodel_candidates.get(placement_id)
            if candidate is None:
                raise ValueError('Unknown submodel placement at this revision; search again')
            source = self._model(candidate.source_id, candidate.source_revision, owner=owner)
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
            pieces = [replace(piece, submodel_id=groups.get(original.submodel_id, group_id))
                      for original, piece in zip(source.pieces, pieces)]
            for i, piece in enumerate(pieces):
                trial.put(self.mechanics.placed(piece.id, len(parent.pieces)+i,
                          self._geometry_id(parent, piece.part_id), piece.pose))
            parent.pieces.extend(pieces)
            parent.index = trial
            parent.submodels[group_id] = {'name': source.name or 'Delmodell',
                                           'source_model_id': candidate.source_id,
                                           'source_revision': candidate.source_revision}
            parent.submodels.update(submodels.remap_groups(source.submodels, groups, group_id))
            return {'submodel_id': group_id, 'instance_ids': [p.id for p in pieces],
                    'contacts': contacts, 'piece_count': len(pieces),
                    **self._geometry_notice(parent), **self._changed(model_id, parent)}

    def seed_part(self, model_id, expected_revision, part_id, color=16, *, owner=None, include_change_summary=False):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            self._part(model, part_id, color)
            if model.pieces:
                raise ValueError('Model already has a seed')
            self._require_inventory(model, part_id, color, 1)
            return self._append(model_id, model, part_id, color, Pose(), include_change_summary=include_change_summary)

    def find_placements(self, model_id, expected_revision, part_id, color=16, anchor_id=None, limit=20, *,
                        side_studs_only=False, placement_filter=None, anchor_intent=None, frame_filter=None, constraints=None, preferences=None, owner=None,
                        diagnostic_target=None, diagnostic_radius=40):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            self._part(model, part_id, color)
            if frame_filter is not None and model.reference_frame is None:
                raise ValueError('Set the model reference frame before using frame filters')
            if not model.pieces:
                raise ValueError('Seed the model before searching')
            if not 1 <= limit <= 64:
                raise ValueError('Limit must be between 1 and 64')
            if anchor_id is None:
                anchors = model.index.all()
            else:
                anchor = model.index.get(anchor_id)
                if anchor is None:
                    raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
                anchors = [anchor]
            top_anchor = None
            if anchor_intent is not None:
                if anchor_id is None:
                    raise ValueError('anchor_id is required for relative placement')
                if anchor_intent.top_region is not None and side_studs_only:
                    raise ValueError('Anchor top region conflicts with side_studs_only')
                moving = self.mechanics.info(self._geometry_id(model, part_id))
                anchor_intent.validate(anchor, moving)
                anchor_inverse = anchor.pose.inverse()
                if anchor_intent.top_region is not None:
                    top_anchor = anchor_id
            if constraints is not None:
                moving_bounds = self.mechanics.info(self._geometry_id(model, part_id)).shape.bounds
                reference_values = constraints.prepare(model.reference_frame, model.index, moving_bounds)
            if preferences is not None:
                moving_bounds = self.mechanics.info(self._geometry_id(model, part_id)).shape.bounds
                preferences.prepare(model.reference_frame, moving_bounds)
            if (shortage := self._inventory_search_result(model, part_id, color, 1)) is not None:
                return shortage
            ranked_search = preferences is not None or diagnostic_target is not None
            def target_rank(pose):
                if diagnostic_target is None:
                    return ()
                return (dist(pose.translation, diagnostic_target.translation),
                        sum((a-b)**2 for a,b in zip(pose.rotation,diagnostic_target.rotation)))

            found = []
            rejected = Counter()
            filtered_by = Counter()
            budget_reached = proposal_budget_reached = False
            proposals_seen = checked = 0

            def eligible():
                nonlocal proposals_seen, proposal_budget_reached
                proposals = self.mechanics.proposals(self._geometry_id(model, part_id), anchors, side_studs_only=side_studs_only)
                for pose in proposals:
                    # Only the optional look-ahead/ranking pass needs a separate
                    # enumeration cap; preserve existing exact-search behavior.
                    if ranked_search and proposals_seen == MAX_PREFERENCE_PROPOSALS:
                        proposal_budget_reached = True
                        break
                    proposals_seen += 1
                    if diagnostic_target is not None and dist(pose.translation, diagnostic_target.translation) > diagnostic_radius:
                        filtered_by['diagnostic_radius'] += 1
                        continue
                    if placement_filter is not None and not placement_filter.matches(pose):
                        filtered_by['ldraw'] += 1
                        continue
                    if frame_filter is not None:
                        semantic = model.reference_frame.pose_data(pose)
                        if not frame_filter.matches(semantic['position_frame_ldu'], semantic['quarter_turns_frame']):
                            filtered_by['frame'] += 1
                            continue
                    relative = None
                    if anchor_intent is not None:
                        relative = anchor_intent.evaluate(pose, anchor_inverse, anchor.shape.bounds, moving.shape.bounds)
                        if relative is None:
                            filtered_by['anchor'] += 1
                            continue
                    constraint_result = None
                    if constraints is not None:
                        constraint_result = constraints.evaluate(model.reference_frame, pose, moving_bounds, reference_values)
                        if constraint_result is None:
                            filtered_by['constraints'] += 1
                            continue
                    preference_rank = () if preferences is None else preferences.rank(
                        model.reference_frame, pose, moving_bounds)
                    yield pose, relative, constraint_result, preference_rank

            # Consider the most promising eligible poses before spending the
            # expensive mechanical-check budget; bounded heap, stable ties.
            options = eligible()
            if ranked_search:
                options = nsmallest(MAX_POSES + 1, options,
                                    key=lambda entry: (target_rank(entry[0]), entry[3], entry[0].translation, entry[0].rotation))
            for pose, relative, constraint_result, preference_rank in options:
                if checked == MAX_POSES:
                    budget_reached = True
                    break
                checked += 1
                trace = {} if diagnostic_target is not None else None
                contacts, collision, connection_types, hinge_angles = self.mechanics.check(
                    self._geometry_id(model, part_id), pose, model.index, side_anchor=anchor_id if side_studs_only else None,
                    top_anchor=top_anchor, evidence=trace)
                if collision != 'verified':
                    solid_rejection = collision == 'rejected' and (
                        trace is None or trace.get('blocking_collision',{}).get('geometry_basis') == 'solid_overlap')
                    rejected['collision' if solid_rejection else 'collision_unknown'] += 1
                elif (not contacts or (anchor_id is not None and anchor_id not in contacts)
                      or (side_studs_only and 'side_stud' not in connection_types)):
                    rejected['no_free_contact'] += 1
                else:
                    found.append((pose, contacts, connection_types, hinge_angles, relative, constraint_result,
                                  preference_rank))

            def rank(result):
                pose, contacts, _, _, relative, _, preference_rank = result
                return (target_rank(pose), preference_rank, (relative or {}).get('center_distance_squared_ldu', 0), -len(contacts),
                        sum(v*v for v in pose.translation), pose.translation, pose.rotation)

            found.sort(key=rank)
            candidates = []
            for pose, contacts, connection_types, hinge_angles, relative, constraint_result, preference_rank in found[:limit]:
                key = repr((model_id, model.revision, part_id, color, pose)).encode()
                candidate_id = sha256(key).hexdigest()
                if diagnostic_target is None:
                    model.candidates[candidate_id] = Piece(candidate_id, part_id, color, pose, contacts, connection_types, hinge_angles)
                candidates.append({
                    **({'placement_id': candidate_id} if diagnostic_target is None else
                       {'distance_ldu': target_rank(pose)[0]}), 'position_ldu': pose.translation,
                    'quarter_turns': self._quarter_turns(pose), 'rotation_ldraw': pose.rotation,
                    'contacts': contacts, 'checks': self._checks(connection_types),
                    'hinge_angles_deg': hinge_angles,
                })
                if relative is not None:
                    candidates[-1]['anchor_alignment'] = relative
                if constraint_result is not None:
                    candidates[-1]['constraints'] = constraint_result
                if preferences is not None:
                    candidates[-1]['preference_rank'] = preference_rank
                if model.reference_frame is not None:
                    candidates[-1].update(model.reference_frame.pose_data(pose))
            return {
                **self._geometry_notice(model), **self._reference_fields(model, part_id),
                'revision': model.revision, 'candidates': candidates, 'rejected': dict(rejected),
                'filtered_out': sum(filtered_by.values()),
                'complete': not budget_reached and not proposal_budget_reached and len(found) <= limit,
                'truncated_by': ('pose_budget' if budget_reached else 'proposal_budget' if proposal_budget_reached
                                 else 'result_limit' if len(found) > limit else None),
                'search': {
                    'proposals_seen': proposals_seen, 'filtered_by': dict(filtered_by),
                    'checked': checked, 'verified': len(found),
                    'pose_budget': MAX_POSES,
                    'proposal_budget': MAX_PREFERENCE_PROPOSALS if ranked_search else None,
                    'truncation_reasons': [reason for reason, active in (
                        ('pose_budget', budget_reached), ('proposal_budget', proposal_budget_reached),
                        ('result_limit', len(found) > limit)) if active],
                },
                **({'diagnostic': ('search_incomplete' if budget_reached or proposal_budget_reached
                                   else 'all_proposals_filtered' if proposals_seen and not checked
                                   else 'no_verified_placement')} if not candidates else {}),
            }

    def diagnose_placement(self, model_id, expected_revision, part_id, color=16, *,
                           position_ldu=None, position_frame_ldu=None, rotation_ldraw=ROTATIONS[0],
                           anchor_id=None, side_studs_only=False, placement_filter=None,
                           frame_filter=None, constraints=None, anchor_intent=None, suggestion_radius_ldu=0, owner=None):
        """Read-only exact pose check, optionally followed by bounded nearby search."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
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
            result = {**self._geometry_notice(model), **self._reference_fields(model, part_id), 'revision':model.revision, 'part_id':part_id, 'color':color,
                      'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
                      **(model.reference_frame.pose_data(pose) if model.reference_frame else {}),
                      'valid':False, 'reasons':[], 'suggestions':[]}
            if model.allowed is not None and part_id not in model.allowed:
                return {**result, 'reasons':['part_not_allowed'], 'mechanical_status':'not_checked'}
            self._validate_color(color)
            if not self.mechanics.capabilities(self._geometry_id(model, part_id)):
                info = self._catalog_part(model, part_id)
                return {**result, 'reasons':['unsupported_part' if info is not None else 'unknown_or_unsupported_part'],
                        'mechanical_status':'unknown', 'catalog_metadata_available':info is not None}
            shortage = self._inventory_shortage(model,part_id,color,1)
            if shortage is not None:
                result['inventory'] = shortage
                result['reasons'].append('insufficient_inventory')
            filtered = []
            if placement_filter is not None and not placement_filter.matches(pose):
                filtered.append('ldraw')
            if frame_filter is not None:
                data = model.reference_frame.pose_data(pose)
                if not frame_filter.matches(data['position_frame_ldu'],data['quarter_turns_frame']):
                    filtered.append('frame')
            top_anchor = None
            if anchor_intent is not None:
                if anchor_id is None:
                    raise ValueError('anchor_id is required for relative placement')
                if anchor_intent.top_region is not None and side_studs_only:
                    raise ValueError('Anchor top region conflicts with side_studs_only')
                anchor = model.index.get(anchor_id)
                moving = self.mechanics.info(self._geometry_id(model, part_id))
                anchor_intent.validate(anchor,moving)
                alignment = anchor_intent.evaluate(pose,anchor.pose.inverse(),anchor.shape.bounds,moving.shape.bounds)
                if alignment is None:
                    filtered.append('anchor')
                else:
                    result['anchor_alignment'] = alignment
                if anchor_intent.top_region is not None:
                    top_anchor = anchor_id
            if constraints is not None:
                bounds = self.mechanics.info(self._geometry_id(model, part_id)).shape.bounds
                refs = constraints.prepare(model.reference_frame,model.index,bounds)
                match = constraints.evaluate(model.reference_frame,pose,bounds,refs)
                if match is None:
                    filtered.append('constraints')
                else:
                    result['constraints'] = match
            result['filtered_by'] = filtered
            if filtered:
                result['reasons'].append('hard_filter')
            evidence = {}
            contacts, collision, kinds, hinges = self.mechanics.check(
                self._geometry_id(model, part_id),pose,model.index,side_anchor=anchor_id if side_studs_only else None,
                top_anchor=top_anchor,evidence=evidence)
            if collision == 'rejected':
                # The validator also rejects its conservative slab fallback.
                # That is not evidence of a verified solid collision.
                reason = ('collision' if evidence.get('blocking_collision',{}).get('geometry_basis') == 'solid_overlap'
                          else 'collision_unknown')
            elif collision == 'unknown':
                reason = 'collision_unknown'
            elif evidence.get('contact_check') == 'required_anchor_contact_missing':
                reason = 'required_anchor_contact_missing'
            elif not contacts or (side_studs_only and 'side_stud' not in kinds):
                reason = 'no_free_contact'
            elif anchor_id is not None and anchor_id not in contacts:
                reason = 'required_anchor_contact_missing'
            else:
                reason = None
            if reason:
                result['reasons'].append(reason)
            result.update({'valid':not result['reasons'], 'mechanical_status':reason or 'verified',
                           'collision_check':collision, 'contacts':contacts,
                           'checks':{**self._checks(kinds), 'formblocks_overlap':collision},
                           'hinge_angles_deg':hinges, 'evidence':evidence})
            if suggestion_radius_ldu and not result['valid'] and shortage is None:
                search = self.find_placements(model_id,expected_revision,part_id,color,anchor_id,
                             MAX_DIAGNOSTIC_SUGGESTIONS,side_studs_only=side_studs_only,
                             placement_filter=placement_filter,frame_filter=frame_filter,constraints=constraints,
                             anchor_intent=anchor_intent,owner=owner,diagnostic_target=pose,diagnostic_radius=suggestion_radius_ldu)
                result['suggestions'] = search.pop('candidates')
                result['suggestion_search'] = search
            return result

    def find_symmetric_placements(self, model_id, expected_revision, part_id, anchor_id, *,
                                  mirror_axis=None, anchor_end=None, negative_quarter_turns=None,
                                  color=16, limit=8, positive_anchor_id=None, mirror_plane_frame=None, negative_constraints=None, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            self._part(model, part_id, color)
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
                moving_bounds = self.mechanics.info(self._geometry_id(model, part_id)).shape.bounds
                references = negative_constraints.prepare(model.reference_frame, model.index, moving_bounds)
            if (shortage := self._inventory_search_result(model, part_id, color, 2)) is not None:
                return shortage
            part_axes = mesh_mirror_axes(self.mechanics.service, self.mechanics.info(self._geometry_id(model, part_id)).name)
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
            for source in self.mechanics.proposals(self._geometry_id(model, part_id), [anchor]):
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
            return {**self._geometry_notice(model), **self._reference_fields(model, part_id),
                'revision': model.revision, 'candidates': candidates, 'rejected': dict(rejected),
                    'complete': not budget_reached and len(found) <= limit,
                    'truncated_by': 'pair_budget' if budget_reached else 'result_limit' if len(found) > limit else None,
                    'diagnostic': None, 'mirror_plane_frame': mirror_plane_frame}

    def _verify_pair(self, model, part_id, color, poses, anchor_ids, trial, order, rejected):
        seats = []
        try:
            for pose, anchor_id in zip(poses, anchor_ids):
                contacts, collision, kinds, hinge_angles = self.mechanics.check(self._geometry_id(model, part_id), pose, trial)
                if collision != 'verified':
                    rejected['collision' if collision == 'rejected' else 'collision_unknown'] += 1
                    return None
                if anchor_id not in contacts:
                    rejected['no_free_anchor_contact'] += 1
                    return None
                piece = Piece(uuid4().hex, part_id, color, pose, contacts, kinds, hinge_angles)
                trial.put(self.mechanics.placed(piece.id, order + len(seats), self._geometry_id(model, part_id), pose))
                seats.append(piece)
            return tuple(seats)
        finally:
            for piece in seats:
                trial.remove(piece.id)

    def add_placement_pair(self, model_id, expected_revision, pair_id, *, owner=None, include_change_summary=False):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            seats = model.pair_candidates.get(pair_id)
            if seats is None:
                raise ValueError('Unknown placement pair at this revision')
            self._require_inventory(model, seats[0].part_id, seats[0].color, len(seats))
            placed = [self.mechanics.placed(p.id, len(model.pieces) + i, self._geometry_id(model, p.part_id), p.pose)
                      for i, p in enumerate(seats)]
            try:
                model.index.extend(placed)
            except Exception:
                for piece in placed:
                    model.index.remove(piece.key)
                raise
            model.pieces.extend(seats)
            return {'instance_ids': [p.id for p in seats], **self._geometry_notice(model), **self._changed(model_id, model),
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
            model = self._model(model_id, expected_revision, owner=owner)
            candidate = model.candidates.get(placement_id)
            if candidate is None:
                raise ValueError('Unknown placement at this revision')
            self._part(model, candidate.part_id, candidate.color)
            self._require_inventory(model, candidate.part_id, candidate.color, 1)
            contacts, collision, connection_types, hinge_angles = self.mechanics.check(self._geometry_id(model, candidate.part_id), candidate.pose, model.index)
            if not contacts or collision != 'verified':
                raise ValueError('Placement no longer passes the supported checks')
            return self._append(model_id, model, candidate.part_id, candidate.color, candidate.pose, contacts, connection_types, hinge_angles, include_change_summary=include_change_summary)

    def transform_parts(self, model_id, expected_revision, changes, *, dry_run=False, owner=None):
        """Validate requested final poses in a private index before a single revision commit."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            if model.reference_frame is None:
                raise ValueError('Set the model reference frame before transforming parts')
            ids = [change.instance_id for change in changes]
            if not 1 <= len(ids) <= MAX_CHANGES or len(set(ids)) != len(ids):
                raise ValueError(f'Provide one to {MAX_CHANGES} distinct instance IDs')
            by_id = {p.id:p for p in model.pieces}
            if any(instance not in by_id for instance in ids):
                raise ValueError('Unknown transform instance')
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
                    # An exact rotation never silently snaps. Offer only a fully
                    # validated vertical correction for pure rotation requests.
                    suggestions = {c.instance_id:SnapTransform() for c in changes
                                   if any(c.angles) and c.translate_frame_ldu is None
                                   and c.translate_studs is None}
                    if suggestions:
                        suggestion, _, _ = self._snap_transform(model, poses, suggestions, result)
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
            if not result['valid'] or dry_run or not result['changes']:
                return result
            model.transform_undo = self._piece_rows(model.pieces)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._changed(model_id, model, keep_transform_undo=True), 'applied':True}

    def replace_parts(self, model_id, expected_revision, changes, *, dry_run=False, owner=None):
        """Atomically replace part IDs/colors, preserving instance IDs and poses."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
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
                self._part(model, part_id, color)
                if (part_id, color) != (old.part_id, old.color):
                    edits[old.id] = replace(old, part_id=part_id, color=color)
            # Check net stock of the entire final assembly, not intermediate edits.
            stock = self._stock(model)
            if stock is not None:
                used = self._usage(model, (edits.get(p.id, p) for p in model.pieces))
                for key, count in sorted(used.items()):
                    available = stock.get(key, 0)
                    if count > available:
                        return {'revision':model.revision, 'valid':False, 'applied':False,
                                'changes':[], 'diagnostic':{'reason':'insufficient_inventory',
                                **self._stock_fields(key), 'required_total':count, 'available_total':available}}
            result, rebuilt, trial = self._evaluate_edits(model, edits, replacement=True)
            if not result['valid'] or dry_run or not result['changes']:
                return result
            model.transform_undo = self._piece_rows(model.pieces)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._changed(model_id, model, keep_transform_undo=True), 'applied':True}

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
                'pieces': self._piece_rows(model.pieces),
                'submodels': {key: dict(value) for key,value in model.submodels.items()}}

    def transform_submodel(self, model_id, expected_revision, submodel_id, transform, *, dry_run=False, owner=None):
        """Apply one rigid delta to the mounted group, replaying all affected pieces."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            members = self._group_members(model, submodel_id)
            if model.reference_frame is None:
                raise ValueError('Set the model reference frame before transforming submodels')
            pivot = next((p for p in members if p.id == transform.pivot_instance_id), None)
            if transform.pivot_instance_id is not None and pivot is None:
                raise ValueError('Pivot instance must belong to the mounted submodel')
            pivot = pivot or members[0]
            target = transform.pose(model.reference_frame, pivot.pose)
            delta = target.compose(pivot.pose.inverse())
            poses = {} if target == pivot.pose else {p.id: delta.compose(p.pose) for p in members}
            result, rebuilt, trial = self._evaluate_transform(model, poses)
            result.update(submodel_id=submodel_id, pivot_instance_id=pivot.id,
                          instance_ids=[p.id for p in members])
            if not result['valid'] or not result['changes']:
                return result
            # A rigid correction must keep the group's previously observed
            # internal contacts, not merely leave one connected component.
            member_ids = {p.id for p in members}
            replayed = {p.id:p for p in rebuilt if p.id in member_ids}
            for p in members:
                if not (set(p.contacts) & member_ids).issubset(replayed[p.id].contacts):
                    return {**result, 'valid':False, 'changes':[],
                            'diagnostic':{'reason':'submodel_internal_contact_changed','instance_id':p.id}}
            if dry_run:
                return result
            model.transform_undo = self._group_undo_state(model, submodel_id, 'submodel_transform', members)
            model.pieces, model.index = rebuilt, trial
            return {**result, **self._changed(model_id, model, keep_transform_undo=True), 'applied':True}

    def detach_submodel(self, model_id, expected_revision, submodel_id, *, dry_run=False, owner=None):
        """Remove the entire group only when the remaining assembly still validates."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            members = self._group_members(model, submodel_id)
            removed = frozenset(p.id for p in members)
            result, rebuilt, trial = self._evaluate_edits(model, {}, removed=removed)
            result.update(submodel_id=submodel_id, instance_ids=[p.id for p in members],
                          piece_count=len(members))
            if not result['valid']:
                return result
            # Finite stock is derived from mounted pieces. No stock quantity
            # is changed directly; deleting a group releases precisely its usage.
            if self._stock(model) is not None:
                result['released_inventory'] = [{**self._stock_fields(key), 'quantity': count}
                    for key,count in sorted(self._usage(model, members).items())]
            if dry_run:
                return result
            model.transform_undo = self._group_undo_state(model, submodel_id, 'submodel_detach', members)
            model.pieces, model.index = rebuilt, trial
            for group in submodels.subtree(model.submodels, submodel_id):
                del model.submodels[group]
            return {**result, **self._changed(model_id, model, keep_transform_undo=True), 'applied':True}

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
        result = {**self._geometry_notice(model), 'revision':model.revision, 'valid':True, 'applied':False,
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
            recheck |= (updated.part_id, pose) != (piece.part_id, piece.pose)
            if recheck and order != 0:
                contacts, collision, kinds, hinges = self.mechanics.check(self._geometry_id(model, updated.part_id), pose, trial)
                if collision != 'verified' or (not contacts and updated.submodel_id is None):
                    reason = ('collision' if collision == 'rejected' else 'collision_unknown'
                              if collision != 'verified' else 'no_free_contact')
                    return {**result, 'valid':False, 'diagnostic':{
                        'instance_id':piece.id, 'reason':reason, 'selected':piece.id in edits}}, None, None
                updated = replace(updated, contacts=contacts, connection_types=kinds, hinge_angles=hinges)
            trial.put(self.mechanics.placed(updated.id, order, self._geometry_id(model, updated.part_id), pose))
            rebuilt.append(updated)
            if piece.id in edits:
                row = {'instance_id':piece.id,
                    'previous_position_ldu':piece.pose.translation, 'previous_rotation_ldraw':piece.pose.rotation,
                    'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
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
            prefix = [self.mechanics.placed(p.id, i, self._geometry_id(model, p.part_id), poses.get(p.id,p.pose))
                      for i,p in enumerate(pieces[:order])]
            candidates = {target:0.0}
            if prefix:
                for pose in self.mechanics.proposals(self._geometry_id(model, piece.part_id), prefix):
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
                    contacts, collision, _, _ = self.mechanics.check(self._geometry_id(model, piece.part_id), pose, index)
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

    def undo(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            if isinstance(model.transform_undo, dict):
                record = model.transform_undo
                snapshot = {**self._snapshot(model), 'pieces':record['pieces'],
                            'submodels':record['submodels'], 'transform_undo':None}
                restored = self._restore(model.owner, model.revision, snapshot)
                model.pieces, model.index, model.submodels = restored.pieces, restored.index, restored.submodels
                return {'undone':record['kind'], 'submodel_id':record['submodel_id'],
                        'instance_ids':record['instance_ids'], **self._changed(model_id, model)}
            if model.transform_undo is not None:
                snapshot = {**self._snapshot(model), 'pieces':model.transform_undo, 'transform_undo':None}
                restored = self._restore(model.owner, model.revision, snapshot)
                pairs = list(zip(restored.pieces, model.pieces))
                replacement = any((old.part_id, old.color) != (current.part_id, current.color)
                                  for old, current in pairs)
                ids = [old.id for old, current in pairs
                       if (old.part_id, old.color, old.pose) != (current.part_id, current.color, current.pose)]
                model.pieces, model.index = restored.pieces, restored.index
                return {'undone':'replacement' if replacement else 'transform', 'instance_ids':ids, **self._changed(model_id, model)}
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
                        **self._changed(model_id, model)}
            piece = model.pieces.pop()
            model.index.remove(piece.id)
            return {'instance_id': piece.id, **self._changed(model_id, model)}

    def placement_preview_snapshot(self, model_id, expected_revision, placement_ids, *, owner=None):
        """Read a consistent base and alternative candidate snapshots; never mount them."""
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            if not 1 <= len(placement_ids) <= 4 or len(set(placement_ids)) != len(placement_ids):
                raise ValueError('Provide one to four distinct placement IDs')
            def row(piece):
                return {**self._reference_fields(model, piece.part_id), 'instance_id':piece.id, 'part_id': piece.part_id, 'ldraw_id': self._catalog_part(model, piece.part_id).ldraw_id,
                        'color': piece.color, 'position_ldu': piece.pose.translation,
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
                    source = self._model(candidate.source_id, candidate.source_revision, owner=owner)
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
            self._model(model_id, expected_revision, owner=owner)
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
                      instance_ids=None, bounds_ldu=None, limit=None, offset=0):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            filtered = instance_ids is not None or bounds_ldu is not None or limit is not None or offset != 0
            pieces = model.pieces
            unknown_bounds = 0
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
            result = {**self._geometry_notice(model), 'revision': model.revision, 'pieces': [
                {**self._reference_fields(model, p.part_id), 'instance_id': p.id, 'part_id': p.part_id,
                 'ldraw_id': self._catalog_part(model, p.part_id).ldraw_id, 'color': p.color, 'position_ldu': p.pose.translation,
                 **({'submodel_id': p.submodel_id} if p.submodel_id else {}),
                 'quarter_turns': self._quarter_turns(p.pose), 'rotation_ldraw': p.pose.rotation,
                 'contacts': p.contacts, 'checks': self._checks(p.connection_types), 'hinge_angles_deg': p.hinge_angles,
                 **({'geometry': geometry(model.index.get(p.id))} if include_geometry else {}),
                 **(model.reference_frame.pose_data(p.pose) if model.reference_frame else {})}
                for p in pieces
            ]}
            if filtered:
                result['selection'] = {'total_matches':total,'offset':offset,'returned':len(pieces),
                                       'has_more':offset+len(pieces)<total,'unknown_bounds':unknown_bounds}
            result['reference_frame'] = model.reference_frame.data() if model.reference_frame else None
            if model.submodels:
                result['submodels'] = self._submodel_rows(model)
            if self._stock(model) is not None:
                result['inventory'] = self._inventory(model)
                if model.color_inventory is not None:
                    result['inventory_mode'] = 'color'
            if model.name is not None:
                result['name'] = model.name
            return result

    def export_model(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            model = self._model(model_id, expected_revision, owner=owner)
            if not model.pieces:
                raise ValueError('Model is empty')
            lines = submodels.export_lines(self, model)
            mpd = '\n'.join(lines) + '\n'
            return {
                'filename': 'model.mpd', 'model_id': model_id, 'revision': model.revision,
                'mpd': mpd, 'sha256': sha256(mpd.encode()).hexdigest(),
                'bom': self._bom(model),
                **({'submodels': self._submodel_rows(model)} if model.submodels else {}),
                **({'inventory': self._inventory(model), 'inventory_mode': 'color'}
                   if model.color_inventory is not None else {}),
                'formblocks_commit': FORMBLOCKS_COMMIT, 'physical_build': 'not_tested',
                **({'mold_references': model.mold_references, 'geometry_approximate': any(p.part_id in model.mold_references for p in model.pieces)} if model.mold_references else {}),
            }

