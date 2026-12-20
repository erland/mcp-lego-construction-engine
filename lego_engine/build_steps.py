"""Ordered exact-pose building steps; no model mutation during evaluation."""
from typing import Annotated, Literal
from uuid import uuid4

from app.connect import Pose, SpatialHash
from app.connect.vec import determinant, dot
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mechanics import ROTATIONS
from . import construction_space
from .model_state import Piece
from .part_transform import LDU

MAX_STEP_PARTS = 16
LocalRef = Annotated[str, Field(min_length=1, max_length=32, pattern=r'^[A-Za-z0-9_-]+$')]
MatrixValue = Annotated[float, Field(ge=-1.000001, le=1.000001, allow_inf_nan=False)]


class BuildStepPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ref: LocalRef
    part_id: Annotated[str, Field(min_length=1, max_length=128)]
    color: Annotated[int, Field(strict=True, ge=0)] = 16
    position_ldu: tuple[LDU, LDU, LDU] | None = None
    position_frame_ldu: tuple[LDU, LDU, LDU] | None = None
    rotation_ldraw: tuple[MatrixValue, MatrixValue, MatrixValue, MatrixValue, MatrixValue,
                          MatrixValue, MatrixValue, MatrixValue, MatrixValue] | None = None
    quarter_turns: Literal[0, 1, 2, 3] | None = None
    quarter_turns_frame: Literal[0, 1, 2, 3] | None = None
    anchor_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    anchor_ref: LocalRef | None = None
    construction_region: construction_space.VolumeName | None = None

    @model_validator(mode='after')
    def validate_request(self):
        if (self.position_ldu is None) == (self.position_frame_ldu is None):
            raise ValueError('Provide exactly one of position_ldu or position_frame_ldu')
        if sum(v is not None for v in (self.rotation_ldraw, self.quarter_turns, self.quarter_turns_frame)) > 1:
            raise ValueError('Choose at most one rotation representation')
        if self.anchor_id is not None and self.anchor_ref is not None:
            raise ValueError('Choose anchor_id or anchor_ref')
        if self.rotation_ldraw is not None:
            axes = [self.rotation_ldraw[i:i+3] for i in range(0, 9, 3)]
            if (any(abs(dot(a, b) - (i == j)) > 1e-6 for i, a in enumerate(axes) for j, b in enumerate(axes))
                    or abs(determinant(self.rotation_ldraw) - 1) > 1e-6):
                raise ValueError('Rotation must be a proper orthonormal matrix')
        return self

    def pose(self, frame):
        if (self.position_frame_ldu is not None or self.quarter_turns_frame is not None) and frame is None:
            raise ValueError('Set the model reference frame before using frame coordinates')
        position = self.position_ldu
        if self.position_frame_ldu is not None:
            position = tuple(frame.origin_ldu[i] + sum(v * axis[i] for v, axis in
                             zip(self.position_frame_ldu, frame.vectors)) for i in range(3))
        rotation = self.rotation_ldraw or ROTATIONS[self.quarter_turns or 0]
        if self.quarter_turns_frame is not None:
            rotation = frame.ldraw_pose().compose(Pose(ROTATIONS[self.quarter_turns_frame])).rotation
        return Pose.from_ldraw(position, rotation)


def evaluate(engine, model, parts):
    """Return all validated pieces and a private index, or one compact failure."""
    if not 1 <= len(parts) <= MAX_STEP_PARTS:
        raise ValueError(f'Provide one to {MAX_STEP_PARTS} parts')
    parts = [BuildStepPart.model_validate(row) for row in parts]
    if len({row.ref for row in parts}) != len(parts):
        raise ValueError('Build step refs must be unique')
    poses = [row.pose(model.reference_frame) for row in parts]
    refs = {}
    trial = SpatialHash()
    trial.extend(model.index.all())
    pieces = []
    step_id = uuid4().hex
    stock = engine._inventory_rules.stock(model)
    used = engine._inventory_rules.usage(model, model.pieces) if stock is not None else None

    def failure(row, reason, **details):
        return {'valid': False, 'applied': False, 'revision': model.revision,
                'diagnostic': {'ref': row.ref, 'reason': reason, **details}}, None, None

    for row, pose in zip(parts, poses):
        anchor = row.anchor_id
        if row.anchor_ref is not None:
            if row.anchor_ref not in refs:
                raise ValueError('anchor_ref must name an earlier part in this step')
            anchor = refs[row.anchor_ref]
        elif anchor is not None and model.index.get(anchor) is None:
            raise ValueError('anchor_id must name a mounted instance')
        try:
            engine._part(model, row.part_id, row.color)
        except ValueError as exc:
            return failure(row, 'invalid_part_or_color', message=str(exc))
        if stock is not None:
            key = engine._inventory_rules.stock_key(model, row.part_id, row.color)
            remaining = stock.get(key, 0) - used[key]
            if remaining < 1:
                return failure(row, 'insufficient_inventory', **engine._stock_fields(key),
                               required=1, remaining=remaining)
            used[key] += 1
        region = construction_space.prepare(model,row.construction_region)
        if violation := construction_space.check(engine,model,row.part_id,pose,region):
            reason = violation.pop('reason')
            return failure(row,reason,**violation)
        part_id = engine._geometry_id(model, row.part_id)
        if not model.pieces and not pieces:
            if anchor is not None or pose != Pose():
                return failure(row, 'seed_requires_origin')
            contacts, kinds, hinges = (), (), ()
        else:
            contacts, collision, kinds, hinges = engine.mechanics.check(part_id, pose, trial)
            if collision != 'verified':
                return failure(row, 'collision' if collision == 'rejected' else 'collision_unknown')
            if not contacts:
                return failure(row, 'no_free_contact')
            if anchor is not None and anchor not in contacts:
                return failure(row, 'required_anchor_contact_missing')
        piece = Piece(uuid4().hex, row.part_id, row.color, pose, contacts, kinds, hinges,
                      build_step_id=step_id)
        trial.put(engine.mechanics.placed(piece.id, len(model.pieces)+len(pieces), part_id, pose))
        refs[row.ref] = piece.id
        pieces.append(piece)
    reverse = {value: key for key, value in refs.items()}
    rows = [{'ref': row.ref, 'part_id': p.part_id, 'color': p.color,
             'position_ldu': p.pose.translation, 'rotation_ldraw': p.pose.rotation,
             'contacts': [{'ref': reverse[c]} if c in reverse else {'instance_id': c} for c in sorted(p.contacts, key=lambda c: (c not in reverse, reverse.get(c, c)))],
             **engine._reference_fields(model, p.part_id)}
            for row, p in zip(parts, pieces)]
    return {'valid': True, 'applied': False, 'revision': model.revision, 'parts': rows,
            **engine._geometry_notice(model), 'physical_build': 'not_tested'}, pieces, trial
