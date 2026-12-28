"""Mount a draft by saying which of its parts goes where on the parent.

The pose comes from a stud or a named connector, as for a single part. The draft
is then checked like any other submodel placement, and mounted the same way.
"""
from dataclasses import replace
from hashlib import sha256
from typing import Annotated, Literal

from app.connect import Pose, SpatialHash
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import connector_seat, step_placement, submodels
from .build_steps import ConnectorAddress, StudCell
from .connector_requirements import PreparedSubmodelRequirements, SubmodelConnectorRequirement
from .mechanics import ROTATIONS
from .part_transform import LDU

InstanceId = Annotated[str, Field(min_length=1, max_length=128)]


class MountOn(BaseModel):
    """A part of the draft (own_instance_id) on a part of the model (instance_id)."""
    model_config = ConfigDict(extra='forbid')
    instance_id: InstanceId
    own_instance_id: InstanceId
    connector: ConnectorAddress | None = None
    own_connector: ConnectorAddress | None = None
    angle_deg: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] | None = None
    offset_ldu: LDU | None = None
    stud: StudCell = (0, 0)
    own_stud: StudCell = (0, 0)
    under: bool = False
    facing: Literal['forward', 'back', 'left', 'right'] | None = None  # Turns the whole draft.

    @model_validator(mode='after')
    def validate_request(self):
        if self.connector is None:
            if (self.own_connector, self.angle_deg, self.offset_ldu) != (None, None, None):
                raise ValueError('own_connector, angle_deg and offset_ldu need connector')
        elif self.under or self.facing or {'stud', 'own_stud'} & self.model_fields_set:
            raise ValueError('Give a stud or a connector, not both')
        return self


class Mount(BaseModel):
    model_config = ConfigDict(extra='forbid')
    submodel_id: InstanceId
    submodel_revision: Annotated[int, Field(strict=True, ge=0)]
    on: MountOn


def _turned(frame, facing):
    """The rotation that turns a draft built facing forward the given way."""
    if facing is None:
        return Pose(ROTATIONS[0])
    front = Pose(step_placement.facing_rotation(frame, facing))
    return front.compose(Pose(step_placement.facing_rotation(frame, 'forward')).inverse())


def _solve(engine, parent, source, on):
    """(pose, seat, requirements) for the draft; seat has 'reason' when refused."""
    anchor = next((p for p in parent.pieces if p.id == on.instance_id), None)
    if anchor is None:
        raise ValueError('on.instance_id must name a mounted instance')
    piece = next((p for p in source.pieces if p.id == on.own_instance_id), None)
    if piece is None:
        raise ValueError('on.own_instance_id must name a part of the submodel')
    frame = step_placement.frame_of(parent)
    anchor_info = engine.mechanics.info(engine._inventory_rules.piece_geometry(parent, anchor))
    own_info = engine.mechanics.info(engine._inventory_rules.piece_geometry(source, piece))
    trial = SpatialHash()
    trial.extend(parent.index.all())

    def evaluate(pose, required):
        _, reason = submodels.evaluate(engine, parent, source, pose, anchor.id, trial, None, piece.id, required)
        return reason

    if on.connector is None:
        turn = _turned(frame, on.facing)
        turned = turn.compose(Pose(piece.pose.rotation)).rotation
        placed = step_placement.on_stud(frame, anchor_info, anchor.pose, own_info, turned,
                                        on.stud, on.own_stud, under=on.under)
        pose = placed.compose(piece.pose.inverse())
        pose = Pose.from_ldraw([round(v, 6) + 0.0 for v in pose.translation],
                               [round(v, 9) + 0.0 for v in pose.rotation])
        reason = evaluate(pose, None)
        return pose, {'reason': reason} if reason else {}, None

    target, held, sources = connector_seat.pairs_to_try(
        engine.mechanics, anchor_info, own_info, on.connector, on.own_connector)

    def requirement(index):
        row = SubmodelConnectorRequirement(
            source_instance_id=piece.id, target_instance_id=anchor.id,
            target_connector_id=on.connector,
            target_profile_version=connector_seat.profile_identity(engine.mechanics, anchor_info)[1],
            source_connector_id=f'c{index+1}',
            source_profile_version=connector_seat.profile_identity(engine.mechanics, own_info)[1])
        return PreparedSubmodelRequirements((row,), ((piece.id, anchor.id, target, index),))

    pose, seat = connector_seat.first_accepted(
        frame, held.placed(anchor.pose), {i: c.placed(piece.pose) for i, c in sources.items()},
        lambda i, pose: evaluate(pose, requirement(i)), angle_deg=on.angle_deg, offset_ldu=on.offset_ldu)
    return pose, seat, requirement(int(seat['own_connector'][1:]) - 1)


def prepare(engine, parent, source, request):
    """The checked placement of a draft, without mounting it."""
    shortage = submodels.validate_source(engine, parent, source)
    if shortage:
        return None, None, {'reason': 'insufficient_inventory', 'inventory_shortages': shortage}
    try:
        pose, seat, required = _solve(engine, parent, source, request.on)
    except ValueError as exc:
        return None, None, {'reason': 'no_such_seat', 'message': str(exc)}
    candidate = submodels.SubmodelCandidate(
        request.submodel_id, source.revision, request.on.instance_id, pose, request.on.own_instance_id, required)
    return candidate, seat, ({'reason': seat['reason']} if 'reason' in seat else None)


def mount(engine, model_id, expected_revision, request, *, dry_run=True, owner=None):
    with engine.lock:
        request = Mount.model_validate(request)
        if model_id == request.submodel_id:
            raise ValueError('Cannot mount a model on itself')
        parent = engine._registry.get(model_id, expected_revision, owner=owner)
        source = engine._registry.get(request.submodel_id, request.submodel_revision, owner=owner)
        candidate, seat, failure = prepare(engine, parent, source, request)
        seat = {k: v for k, v in (seat or {}).items() if k != 'reason'}
        if failure:
            return {'valid': False, 'applied': False, 'revision': parent.revision,
                    'diagnostic': {**failure, **seat,
                                   **({'position_ldu': candidate.pose.translation} if candidate else {})}}
        result = {'valid': True, 'applied': False, 'revision': parent.revision,
                  'position_ldu': candidate.pose.translation, 'rotation_ldraw': candidate.pose.rotation,
                  'piece_count': len(source.pieces), **({'seat': seat} if seat else {}),
                  **engine._geometry_notice(parent), 'physical_build': 'not_tested'}
        if not dry_run:
            placement_id = sha256(repr((model_id, parent.revision, candidate)).encode()).hexdigest()
            parent.submodel_candidates[placement_id] = candidate
            result.update(engine.add_submodel(model_id, expected_revision, placement_id, owner=owner),
                          applied=True)
        return result


def preview_rows(engine, model_id, expected_revision, request, *, owner=None):
    """The model and the draft's parts where they would go, accepted or not."""
    with engine.lock:
        request = Mount.model_validate(request)
        parent = engine._registry.get(model_id, expected_revision, owner=owner)
        source = engine._registry.get(request.submodel_id, request.submodel_revision, owner=owner)
        candidate, seat, failure = prepare(engine, parent, source, request)
        base = {'revision': parent.revision, 'pieces': [engine._preview_row(parent, p) for p in parent.pieces],
                'reference_frame': parent.reference_frame.data() if parent.reference_frame else None}
        rows = []
        for i, piece in enumerate(source.pieces if candidate else ()):
            placed = replace(piece, pose=candidate.pose.compose(piece.pose))
            rows.append({**engine._preview_row(source, placed), 'instance_id': f'new-{i+1}', 'ref': piece.id,
                         **({'refused': failure['reason']} if failure else {})})
        result = {'valid': failure is None, **({'diagnostics': [failure]} if failure else {}),
                  **({'seat': {k: v for k, v in seat.items() if k != 'reason'}} if seat else {})}
        return base, rows, result
