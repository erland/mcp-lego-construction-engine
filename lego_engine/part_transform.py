"""Explicit rigid corrections around instance origins in the model frame."""
from typing import Annotated, Literal

from app.connect import Pose
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mechanics import ROTATIONS

LDU = Annotated[float, Field(ge=-20000, le=20000, allow_inf_nan=False)]
Studs = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]
MAX_CHANGES = 16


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


class PartTransform(BaseModel):
    model_config = ConfigDict(extra='forbid')
    instance_id: str
    rotate_y_deg: Literal[-270, -180, -90, 0, 90, 180, 270] = 0
    translate_frame_ldu: tuple[LDU, LDU, LDU] | None = None
    translate_studs: StudShift | None = None

    @model_validator(mode='after')
    def one_translation(self):
        if self.translate_studs is not None and self.translate_frame_ldu is not None:
            raise ValueError('Choose translate_frame_ldu or translate_studs, not both')
        return self

    def pose(self, frame, original):
        shift = self.translate_frame_ldu or (0, 0, 0)
        if self.translate_studs is not None:
            s = self.translate_studs
            shift = (20*(s.right-s.left), 0, 20*(s.forward-s.backward))
        delta = tuple(sum(axis[i]*value for axis, value in zip(frame.vectors, shift)) for i in range(3))
        # Conjugate the quarter turn by the frame's proper LDraw orientation.
        # Zero translation here: rotate about the part's own origin, not the frame origin.
        reference = Pose(frame.ldraw_pose().rotation)
        turn = Pose(ROTATIONS[(self.rotate_y_deg // 90) % 4])
        rotation = reference.compose(turn).compose(reference.inverse()).compose(Pose(original.rotation)).rotation
        return Pose(rotation, tuple(a+b for a,b in zip(original.translation, delta)))
