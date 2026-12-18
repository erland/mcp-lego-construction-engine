"""Hard constraints and soft geometric preferences in the model frame."""
from typing import Annotated, Literal

from app.connect.spatial import placed_box
from pydantic import BaseModel, ConfigDict, Field

Axis = Literal['right', 'up', 'forward']
Feature = Literal['origin', 'min', 'max', 'center']
AXIS_INDEX = {'right': 0, 'up': 1, 'forward': 2}
Finite = Annotated[float, Field(allow_inf_nan=False)]
Tolerance = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class RelativeRelation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reference_id: str
    axis: Axis
    moving_feature: Feature = 'origin'
    reference_feature: Feature = 'origin'
    offset_ldu: Finite = 0
    tolerance_ldu: Tolerance = 0.01


class RelativeConstraints(BaseModel):
    model_config = ConfigDict(extra='forbid')
    orientation: Literal['longitudinal', 'transverse'] | None = None
    relations: Annotated[list[RelativeRelation], Field(max_length=8)] = Field(default_factory=list)

    def prepare(self, frame, index, moving_bounds):
        if frame is None:
            raise ValueError('Set the model reference frame before using constraints')
        references = []
        for relation in self.relations:
            reference = index.get(relation.reference_id)
            if reference is None:
                raise ValueError('Unknown constraint reference instance')
            references.append(feature(frame, reference.pose, reference.shape.bounds,
                                      relation.axis, relation.reference_feature))
        if (self.orientation or any(r.moving_feature != 'origin' for r in self.relations)) and moving_bounds is None:
            raise ValueError('Missing bounds for placement constraints')
        return references

    def evaluate(self, frame, pose, moving_bounds, references):
        orientation = None
        if self.orientation:
            bounds = frame_bounds(frame, pose, moving_bounds)
            right = bounds[1][0] - bounds[0][0]
            forward = bounds[1][2] - bounds[0][2]
            if abs(right - forward) <= 0.01:
                return None  # no distinct horizontal long axis
            orientation = 'longitudinal' if forward > right else 'transverse'
            if orientation != self.orientation:
                return None
        details = []
        for relation, reference_value in zip(self.relations, references):
            moving_value = feature(frame, pose, moving_bounds, relation.axis, relation.moving_feature)
            actual = moving_value - reference_value
            error = actual - relation.offset_ldu
            if abs(error) > relation.tolerance_ldu:
                return None
            details.append({**relation.model_dump(), 'actual_offset_ldu': actual, 'deviation_ldu': error})
        return {'orientation': orientation, 'relations': details,
                'geometry': 'transformed_full_ldraw_bounds'}


def frame_bounds(frame, pose, bounds):
    if bounds is None:
        raise ValueError('Missing bounds for placement constraints')
    lo, hi = placed_box(pose, bounds)
    a, b = frame.coordinates(lo), frame.coordinates(hi)
    return tuple(map(min, zip(a,b))), tuple(map(max, zip(a,b)))


def feature(frame, pose, bounds, axis, name):
    i = AXIS_INDEX[axis]
    if name == 'origin':
        return frame.coordinates(pose.translation)[i]
    lo, hi = frame_bounds(frame, pose, bounds)
    return lo[i] if name == 'min' else hi[i] if name == 'max' else (lo[i]+hi[i])/2


class PlacementPreferences(BaseModel):
    """Optional ranking only: never a condition for physical validity."""
    model_config = ConfigDict(extra='forbid')
    centered: bool = False
    region: Literal['front', 'back', 'left', 'right'] | None = None
    orientation: Literal['longitudinal', 'transverse'] | None = None

    def prepare(self, frame, moving_bounds):
        if frame is None:
            raise ValueError('Set the model reference frame before using preferences')
        if moving_bounds is None:
            raise ValueError('Missing bounds for placement preferences')

    def rank(self, frame, pose, moving_bounds):
        lo, hi = frame_bounds(frame, pose, moving_bounds)
        right, forward = (lo[0]+hi[0])/2, (lo[2]+hi[2])/2
        width, depth = hi[0]-lo[0], hi[2]-lo[2]
        orientation = None
        if abs(width-depth) > 0.01:
            orientation = 'longitudinal' if depth > width else 'transverse'
        # The values are lexicographic: orientation, transverse centering,
        # then extent toward the requested region. No arbitrary mixed units.
        return (int(self.orientation is not None and orientation != self.orientation),
                abs(right) if self.centered else 0,
                {'front': -forward, 'back': forward, 'left': right,
                 'right': -right, None: 0}[self.region])
