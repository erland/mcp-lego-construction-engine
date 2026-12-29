"""Model state, ownership, revision lifecycle and durable snapshots."""
from collections import Counter
from dataclasses import dataclass, field
from itertools import islice
from threading import RLock
from uuid import uuid4

from app.connect import Pose, SpatialHash

from . import mechanism, submodels
from .model_frame import ModelFrame
from .construction_space import ConstructionSpace
from .connector_requirements import ConnectorGuard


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
    build_step_id: str | None = None
    connector_guard: ConnectorGuard | None = None
    joint_angle: float | None = None  # degrees; None is the source pose
    loose: bool = False  # placed on purpose without having to touch anything
    compression: float | None = None  # LDU a shock absorber is pushed together
    bend: tuple | None = None  # degrees a universal joint is bent about its two arms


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
    construction_space: ConstructionSpace | None = None
    draft_origin: dict | None = None  # provenance, never a live link to a parent
    # Parts that joint moves never carry. IDs of removed parts stay, so undo brings them back fixed.
    fixed: tuple[str, ...] = ()
    sliders: tuple[mechanism.Slider, ...] = ()


class ModelRegistry:
    """Owns the shared lock and model cache; Engine holds the lock for edits."""

    def __init__(self, mechanics, inventory, storage=None):
        self.mechanics = mechanics
        self.inventory = inventory
        self.storage = storage
        self.models: dict[str, Model] = {}
        self.lock = RLock()

    def create_model(self, allowed_parts=None, *, inventory=None, color_inventory=None, name=None, owner=None,
                     allow_mold_references=None, catalog_database=None):
        with self.lock:
            parts, stock, colored, mold_references = self.inventory.prepare(
                allowed_parts, inventory, color_inventory,
                allow_mold_references=allow_mold_references, catalog_database=catalog_database)
            model_id = uuid4().hex
            model = Model(parts, owner=owner, inventory=stock, color_inventory=colored, name=self.name(name), mold_references=mold_references)
            if self.storage is not None:
                self.storage.create(model_id, owner, self.snapshot(model))
            self.models[model_id] = model
            return {'model_id': model_id, 'revision': 0,
                    **({'mold_references': mold_references} if mold_references else {})}

    @staticmethod
    def snapshot(model):
        return {
            'allowed': None if model.allowed is None else sorted(model.allowed),
            'inventory': model.inventory,
            **({'color_inventory': [{'part_id': part, 'color': color, 'quantity': count}
                                    for (part, color), count in sorted(model.color_inventory.items())]}
               if model.color_inventory is not None else {}),
            **({'mold_references': model.mold_references} if model.mold_references else {}),
            **({'submodels': model.submodels} if model.submodels else {}),
            **({'mechanism': declared} if (declared := mechanism.data(model)) else {}),
            'name': model.name,
            **({'draft_origin': model.draft_origin} if model.draft_origin is not None else {}),
            'reference_frame': model.reference_frame.data() if model.reference_frame else None,
            **({'construction_space':model.construction_space.model_dump(mode='json')} if model.construction_space is not None else {}),
            'pieces': ModelRegistry.piece_rows(model.pieces),
            'transform_undo': model.transform_undo,
        }

    @staticmethod
    def piece_rows(pieces):
        return [{'id': p.id, 'part_id': p.part_id, 'color': p.color, 'pose': p.pose.as_list(),
                 'contacts': p.contacts, 'connection_types': p.connection_types, 'hinge_angles': p.hinge_angles,
                 **({'submodel_id': p.submodel_id} if p.submodel_id else {}),
                 **({'build_step_id': p.build_step_id} if p.build_step_id else {}),
                 **({'joint_angle': p.joint_angle} if p.joint_angle else {}),
                 **({'loose': True} if p.loose else {}),
                 **({'compression': p.compression} if p.compression else {}),
                 **({'bend': list(p.bend)} if p.bend else {})}
                for p in pieces]

    def restore(self, owner, revision, snapshot):
        allowed = snapshot['allowed']
        model = Model(None if allowed is None else frozenset(allowed), owner=owner,
                      inventory=snapshot['inventory'],
                      color_inventory=({(row['part_id'], row['color']): row['quantity']
                                        for row in snapshot['color_inventory']}
                                       if snapshot.get('color_inventory') is not None else None),
                      revision=revision, name=snapshot.get('name'),
                      reference_frame=ModelFrame(**snapshot['reference_frame']) if snapshot.get('reference_frame') else None,
                      construction_space=ConstructionSpace.model_validate(snapshot['construction_space']) if snapshot.get('construction_space') is not None else None,
                      transform_undo=snapshot.get('transform_undo'), mold_references=snapshot.get('mold_references', {}),
                      submodels=snapshot.get('submodels', {}), draft_origin=snapshot.get('draft_origin'),
                      fixed=tuple(snapshot.get('mechanism', {}).get('fixed', ())),
                      sliders=tuple(map(mechanism.Slider.restore, snapshot.get('mechanism', {}).get('sliders', ()))))
        for row in snapshot['pieces']:
            pose = Pose.from_ldraw(row['pose'][:3], row['pose'][3:])
            piece = Piece(row['id'], row['part_id'], row['color'], pose, tuple(row['contacts']),
                          tuple(row['connection_types']), tuple(row['hinge_angles']), row.get('submodel_id'),
                          row.get('build_step_id'), joint_angle=row.get('joint_angle'), loose=row.get('loose', False),
                          compression=row.get('compression'),
                          bend=tuple(row['bend']) if row.get('bend') else None)
            model.index.put(self.mechanics.placed(piece.id, len(model.pieces), self.inventory.piece_geometry(model, piece), pose))
            model.pieces.append(piece)
        return model

    def get(self, model_id, expected_revision=None, *, owner=None):
        model = self.models.get(model_id)
        if self.storage is not None:
            row = self.storage.load(model_id, owner)
            if row is None:
                raise ValueError('Unknown model')
            revision, snapshot = row
            if model is None or model.owner != owner or model.revision != revision:
                model = self.restore(owner, revision, snapshot)
                self.models[model_id] = model
        if model is None or model.owner != owner:
            raise ValueError('Unknown model')
        if expected_revision is not None and model.revision != expected_revision:
            raise ValueError(f'Stale revision: current revision is {model.revision}')
        return model

    def get_revision(self, model_id, revision, *, owner=None):
        """Detached historical model; never cache it or expose candidate state."""
        if self.storage is None or type(revision) is not int or not 0 <= revision <= 2**63-1:
            raise ValueError('Unknown model revision')
        row = self.storage.load_revision(model_id, owner, revision)
        if row is None:
            raise ValueError('Unknown model revision')
        return self.restore(owner, revision, row[0])

    def list_revisions(self, model_id, *, owner=None, limit=21, before_revision=None):
        with self.lock:
            if self.storage is None:
                raise ValueError('Version history requires PostgreSQL')
            if type(limit) is not int or not 1 <= limit <= 64:
                raise ValueError('Limit must be between 1 and 64')
            if before_revision is not None and (type(before_revision) is not int or not 0 <= before_revision <= 2**63-1):
                raise ValueError('Invalid revision')
            return self.storage.list_revisions(model_id, owner, limit, before_revision)

    def list_models(self, limit=32, offset=0, *, owner=None, query=None):
        """Newest first; query keeps names containing it and ids starting with it."""
        with self.lock:
            if not 1 <= limit <= 64 or offset < 0:
                raise ValueError('Limit must be between 1 and 64 and offset must be nonnegative')
            if self.storage is not None:
                return self.storage.list_models(owner, limit, offset, **({'query': query} if query else {}))
            return list(islice(
                ({'model_id': key, 'revision': model.revision, 'piece_count': len(model.pieces),
                  **({'name': model.name} if model.name is not None else {})}
                 for key, model in reversed(self.models.items()) if model.owner == owner
                 and (not query or query.lower() in (model.name or '').lower() or key.startswith(query.lower()))),
                offset, offset + limit))

    def list_portal_models(self, limit=32, offset=0, *, owner=None, query=None):
        """Add display-only roles to the paginated list; never hide a model."""
        with self.lock:
            rows = self.list_models(limit, offset, owner=owner, query=query)
            ids = [row['model_id'] for row in rows]
            if not ids:
                return rows
            if self.storage is not None:
                roles = self.storage.model_roles(owner, ids)
            else:
                used = {g.get('source_model_id') for m in self.models.values() if m.owner==owner
                        for g in m.submodels.values()}
                roles = {key: {'draft_origin':self.models[key].draft_origin,
                               'mounted_source':key in used} for key in ids}
            return [{**row, **roles.get(row['model_id'],{})} for row in rows]

    @staticmethod
    def name(name):
        if name is None:
            return None
        name = name.strip()
        if len(name) > 100 or any(ord(char) < 32 or ord(char) == 127 for char in name):
            raise ValueError('Model name must contain at most 100 printable characters')
        return name or None

    def rename_model(self, model_id, expected_revision, name, *, owner=None):
        with self.lock:
            model = self.get(model_id, expected_revision, owner=owner)
            model.name = self.name(name)
            return self.changed(model_id, model)

    def set_model_frame(self, model_id, expected_revision, frame, *, owner=None):
        with self.lock:
            model = self.get(model_id, expected_revision, owner=owner)
            if model.reference_frame == frame:
                return {'revision': model.revision, 'reference_frame': frame.data()}
            if model.construction_space is not None:
                raise ValueError('Clear construction space before changing model reference frame')
            model.reference_frame = frame
            return {**self.changed(model_id, model), 'reference_frame': frame.data()}

    def set_mechanism(self, model_id, expected_revision, fixed, sliders=(), *, owner=None):
        """Replace the parts that stand still or slide when joints move."""
        with self.lock:
            model = self.get(model_id, expected_revision, owner=owner)
            fixed, sliders = mechanism.declare(model, fixed, sliders)
            if (set(fixed), set(sliders)) != (set(model.fixed), set(model.sliders)):
                model.fixed, model.sliders = fixed, sliders
                # Pieces are unchanged, so the last edit can still be undone.
                self.changed(model_id, model, keep_transform_undo=True)
            return {'revision': model.revision, 'mechanism': mechanism.describe(model)}

    def duplicate_model(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            model = self.get(model_id, expected_revision, owner=owner)
            return self._duplicate_snapshot(model_id, model, owner, ' (kopia)')

    def copy_revision(self, model_id, source_revision, *, owner=None, add_inventory=None,
                      allow_mold_references=False, catalog_database=None):
        with self.lock:
            model = self.get_revision(model_id, source_revision, owner=owner)
            stock = None if not add_inventory else self.inventory.extended(
                model, add_inventory, allow_mold_references=allow_mold_references,
                catalog_database=catalog_database)
            return self._duplicate_snapshot(model_id, model, owner, f' (kopia rev {source_revision})', stock)

    def _duplicate_snapshot(self, model_id, model, owner, suffix, stock=None):
        """Copy an authorized active or detached snapshot under new IDs."""
        snapshot = self.snapshot(model)
        snapshot['inventory'] = None if model.inventory is None else dict(model.inventory)
        snapshot['transform_undo'] = None  # edit history belongs to the original instance IDs
        snapshot.pop('draft_origin', None)  # copies are independent models
        snapshot['name'] = (model.name or f'Modell {model_id[:8]}')[:100-len(suffix)] + suffix
        ids = {row['id']: uuid4().hex for row in snapshot['pieces']}
        groups = {group: uuid4().hex for group in model.submodels}
        if groups:
            snapshot['submodels'] = submodels.remap_groups(model.submodels, groups)
        steps = {step: uuid4().hex for step in dict.fromkeys(
            row['build_step_id'] for row in snapshot['pieces'] if 'build_step_id' in row)}
        for row in snapshot['pieces']:
            if 'build_step_id' in row:
                row['build_step_id'] = steps[row['build_step_id']]
            if 'submodel_id' in row:
                row['submodel_id'] = groups[row['submodel_id']]
            row['id'] = ids[row['id']]
            row['contacts'] = [ids[contact] for contact in row['contacts']]
        if declared := snapshot.get('mechanism'):
            snapshot['mechanism'] = {
                'fixed': [ids[i] for i in declared.get('fixed', ()) if i in ids],
                'sliders': [{**row, 'instance_id': ids[row['instance_id']]}
                            for row in declared.get('sliders', ()) if row['instance_id'] in ids]}
        if stock is not None:
            colored, mold_references, allowed = stock
            snapshot['color_inventory'] = [{'part_id': part, 'color': color, 'quantity': quantity}
                                           for (part, color), quantity in sorted(colored.items())]
            if mold_references:
                snapshot['mold_references'] = mold_references
            snapshot['allowed'] = None if allowed is None else sorted(allowed)
        new_id = uuid4().hex
        copy = self.restore(owner, 0, snapshot)
        if self.storage is not None:
            self.storage.create(new_id, owner, snapshot)
        self.models[new_id] = copy
        return {'model_id': new_id, 'revision': 0}

    def restore_revision(self, model_id, expected_revision, source_revision, *, owner=None):
        with self.lock:
            if type(expected_revision) is not int or expected_revision < 0:
                raise ValueError('Expected revision must be a nonnegative integer')
            current = self.get(model_id, expected_revision, owner=owner)
            restored = self.get_revision(model_id, source_revision, owner=owner)
            if source_revision >= current.revision:
                raise ValueError('Restore requires an earlier revision')
            # Commit a detached historical state against the current revision.
            # changed() clears transient undo/candidates and uses the same durable CAS;
            # only publish the new cached state after the transaction succeeds.
            restored.revision = current.revision
            result = self.changed(model_id, restored)
            self.models[model_id] = restored
            return {**result, 'restored_from_revision': source_revision}

    def delete_model(self, model_id, expected_revision, *, owner=None):
        with self.lock:
            self.get(model_id, expected_revision, owner=owner)
            if self.storage is not None:
                self.storage.delete(model_id, owner, expected_revision)
            del self.models[model_id]

    def changed(self, model_id, model, *, keep_transform_undo=False):
        if not keep_transform_undo:
            model.transform_undo = None
        if self.storage is not None:
            try:
                self.storage.save(model_id, model.owner, model.revision, self.snapshot(model))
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

    def create_submodel(self, model_id, expected_revision, name=None, *, owner=None):
        """Create an independent draft from the parent's current remaining stock."""
        with self.lock:
            parent = self.get(model_id, expected_revision, owner=owner)
            used = self.inventory.usage(parent, parent.pieces) if self.inventory.stock(parent) is not None else Counter()
            stock = self.inventory.stock(parent)
            remaining = None if stock is None else {key: count-used[key] for key,count in stock.items()}
            child = Model(parent.allowed, owner=owner,
                          inventory=remaining if parent.inventory is not None else None,
                          color_inventory=remaining if parent.color_inventory is not None else None,
                          name=self.name(name) or 'Delmodell',
                          mold_references=dict(parent.mold_references),
                          draft_origin={'parent_model_id':model_id,'parent_revision':parent.revision})
            child_id = uuid4().hex
            if self.storage is not None:
                self.storage.create(child_id, owner, self.snapshot(child))
            self.models[child_id] = child
            return {'model_id': child_id, 'revision': 0, 'parent_revision': parent.revision,
                    'inventory_reserved': False}
