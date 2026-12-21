"""Explicit rigid corrections around instance origins or local pivots."""
from math import isfinite
from typing import Annotated, Literal

from app.connect import Pose
from app.connect.vec import rotation_about
from pydantic import BaseModel, ConfigDict, Field, model_validator


LDU = Annotated[float, Field(ge=-20000, le=20000, allow_inf_nan=False)]
Studs = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]
QuarterTurn = Literal[-270, -180, -90, 0, 90, 180, 270]
MAX_CHANGES = 16
MAX_SNAP_BRANCHES = 256
SNAP_AXES = ("right", "up", "forward")


class StudShift(BaseModel):
    model_config = ConfigDict(extra='forbid')
    right: Studs = 0
    left: Studs = 0
    forward: Studs = 0
    backward: Studs = 0

    @model_validator(mode='after')
    def opposing_directions(self):
        if (self.right and self.left) or (self.forward and self.backward):
            raise ValueError('Choose one direction per horizontal axis')
        return self


class SnapTransform(BaseModel):
    """Bounded correction of the requested pose; orientation never changes."""
    model_config = ConfigDict(extra='forbid')
    axes: Annotated[list[Literal['right', 'up', 'forward']], Field(min_length=1, max_length=3)] = Field(default_factory=lambda: ['up'])
    max_distance_ldu: Annotated[float, Field(gt=0, le=80, allow_inf_nan=False)] = 20

    @model_validator(mode='after')
    def unique_axes(self):
        if len(set(self.axes)) != len(self.axes):
            raise ValueError('Snap axes must be distinct')
        return self

    def distance_squared(self, frame, target, candidate):
        if any(abs(a-b) > 1e-6 for a,b in zip(target.rotation, candidate.rotation)):
            return None
        delta = tuple(a-b for a,b in zip(frame.coordinates(candidate.translation),
                                        frame.coordinates(target.translation)))
        if any(abs(d) > 1e-6 for axis,d in zip(SNAP_AXES, delta) if axis not in self.axes):
            return None
        distance = sum(d*d for d in delta)
        return distance if distance <= self.max_distance_ldu**2 + 1e-6 else None


class RigidTransform(BaseModel):
    """Common explicit rotation/translation in the semantic model frame."""
    model_config = ConfigDict(extra='forbid')
    rotate_x_deg: QuarterTurn = 0
    rotate_y_deg: QuarterTurn = 0
    rotate_z_deg: QuarterTurn = 0
    pivot_local_ldu: tuple[LDU, LDU, LDU] | None = None
    translate_frame_ldu: tuple[LDU, LDU, LDU] | None = None
    translate_studs: StudShift | None = None

    @model_validator(mode='after')
    def one_translation(self):
        if self.translate_studs is not None and self.translate_frame_ldu is not None:
            raise ValueError('Choose translate_frame_ldu or translate_studs, not both')
        if sum(bool(angle) for angle in self.angles) > 1:
            raise ValueError('Choose at most one nonzero rotation axis per change')
        if self.pivot_local_ldu is not None and not any(self.angles):
            raise ValueError('A pivot requires a nonzero rotation')
        return self

    @property
    def angles(self):
        return self.rotate_x_deg, self.rotate_y_deg, self.rotate_z_deg

    def rotated_pose(self, frame, original):
        # Frame-aligned LDraw axes: X=right, Y=down, Z=back.
        # Apply the world-space turn to the orientation, preserving the
        # original world point corresponding to the chosen local pivot.
        reference = Pose(frame.ldraw_pose().rotation)
        axis_index = next((i for i,angle in enumerate(self.angles) if angle),1)
        axis = tuple(float(i == axis_index) for i in range(3))
        turn = Pose(rotation_about(axis, self.angles[axis_index] // 90))
        rotation = reference.compose(turn).compose(reference.inverse()).compose(Pose(original.rotation))
        pivot = self.pivot_local_ldu or (0,0,0)
        origin = tuple(a-b for a,b in zip(original.point(pivot),rotation.point(pivot)))
        return Pose(rotation.rotation, origin)

    def pose(self, frame, original):
        shift = self.translate_frame_ldu or (0, 0, 0)
        if self.translate_studs is not None:
            s = self.translate_studs
            shift = (20*(s.right-s.left), 0, 20*(s.forward-s.backward))
        delta = tuple(sum(axis[i]*value for axis, value in zip(frame.vectors, shift)) for i in range(3))
        return self.rotated_pose(frame, original).moved(delta)

    def with_geometry_center(self, bounds):
        """Resolve the default pivot once, in local geometry coordinates."""
        if self.pivot_local_ldu is not None or not any(self.angles):
            return self
        if bounds is None or any(not isfinite(v) for side in bounds for v in side):
            raise ValueError('Geometry has no finite bounds; provide pivot_local_ldu explicitly')
        center = tuple((lo + hi) / 2 for lo, hi in zip(*bounds))
        return self.model_copy(update={'pivot_local_ldu': center})

    def exact_fields(self, frame, original, position):
        """Return replayable rotation, pivot and exact translation (without snap)."""
        rotated = self.rotated_pose(frame, original)
        delta = tuple(a-b for a,b in zip(frame.coordinates(position),frame.coordinates(rotated.translation)))
        result = {'rotate_y_deg':self.rotate_y_deg, 'translate_frame_ldu':delta}
        if self.rotate_x_deg:
            result['rotate_x_deg'] = self.rotate_x_deg
        if self.rotate_z_deg:
            result['rotate_z_deg'] = self.rotate_z_deg
        if self.pivot_local_ldu is not None:
            result['pivot_local_ldu'] = self.pivot_local_ldu
        return result


class PartTransform(RigidTransform):
    instance_id: str
    snap: SnapTransform | None = None

    def resolved(self, frame, original, position):
        return {'instance_id':self.instance_id, **self.exact_fields(frame, original, position)}


class SubmodelTransform(RigidTransform):
    """Rigid group correction; optional snap translates all members together."""
    pivot_instance_id: str | None = None
    snap: SnapTransform | None = None




class PartReplacement(BaseModel):
    """Replace an existing part or its color at exactly the same pose."""
    model_config = ConfigDict(extra='forbid')
    instance_id: str
    part_id: Annotated[str, Field(min_length=1)] | None = None
    color: Annotated[int, Field(strict=True)] | None = None

    @model_validator(mode='after')
    def require_change(self):
        if self.part_id is None and self.color is None:
            raise ValueError('Provide part_id or color')
        return self
