"""Model-frame construction envelope, named targets and conservative keep-outs."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .relative_constraints import frame_bounds

EPSILON = 0.001  # LDU; touching a boundary is allowed
VolumeName = Annotated[str, Field(min_length=1,max_length=64,pattern=r'^[A-Za-z0-9_-]+$')]
Coordinate = Annotated[float, Field(allow_inf_nan=False,ge=-1000000,le=1000000)]
Point = tuple[Coordinate, Coordinate, Coordinate]
Box = tuple[Point, Point]


def ordered(box):
    if any(hi-lo <= EPSILON for lo,hi in zip(*box)):
        raise ValueError('Volume must have strictly positive extent on all three axes')
    return box


class NamedVolume(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    name: VolumeName
    bounds_frame_ldu: Box

    @model_validator(mode='after')
    def validate_bounds(self):
        ordered(self.bounds_frame_ldu)
        return self


class ConstructionSpace(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    envelope: Box | None = None
    reserved: Annotated[tuple[NamedVolume,...], Field(max_length=32)] = ()
    regions: Annotated[tuple[NamedVolume,...], Field(max_length=32)] = ()

    @model_validator(mode='after')
    def validate_space(self):
        if self.envelope is not None:
            ordered(self.envelope)
        names = [v.name for v in (*self.reserved,*self.regions)]
        if len(set(names)) != len(names):
            raise ValueError('Construction volume names must be unique')
        return self

    def region(self, name):
        if name is None:
            return None
        for region in self.regions:
            if region.name == name:
                return region
        raise ValueError('Unknown construction_region')


def contains(outer, inner):
    return all(a-EPSILON <= c and d <= b+EPSILON
               for a,b,c,d in zip(outer[0],outer[1],inner[0],inner[1]))


def intersects(a,b):
    return all(min(hi1,hi2)-max(lo1,lo2)>EPSILON
               for lo1,hi1,lo2,hi2 in zip(a[0],a[1],b[0],b[1]))


def prepare(model, region=None):
    """Resolve named target up front, even if a search finds no matching part."""
    space = model.construction_space
    if region is not None and space is None:
        raise ValueError('Unknown construction_region')
    return space.region(region) if space is not None else None


def violation(space, frame, pose, bounds, region=None):
    """One deterministic violation; uses transformed full-geometry AABB.

    Bounds uncertainty fails closed wherever a hard spatial requirement exists.
    Named regions are optional per-placement targets, not global keep-ins.
    """
    if space is None or (space.envelope is None and not space.reserved and region is None):
        return None
    if frame is None:
        raise ValueError('Set the model reference frame before construction space')
    from math import isfinite
    if bounds is None or any(not isfinite(v) for row in bounds for v in row):
        return {'reason':'construction_bounds_unknown'}
    box = frame_bounds(frame,pose,bounds)
    if any(not isfinite(v) for row in box for v in row):
        return {'reason':'construction_bounds_unknown'}
    if space.envelope is not None and not contains(space.envelope,box):
        return {'reason':'outside_construction_envelope'}
    for volume in space.reserved:
        if intersects(volume.bounds_frame_ldu,box):
            return {'reason':'reserved_volume_overlap','volume':volume.name}
    if region is not None and not contains(region.bounds_frame_ldu,box):
        return {'reason':'outside_construction_region','volume':region.name}
    return None


def check(engine, model, part_id, pose, region=None):
    space = model.construction_space
    if space is None or (space.envelope is None and not space.reserved and region is None):
        return None
    bounds=engine.mechanics.info(engine._geometry_id(model,part_id)).shape.bounds
    return violation(space,model.reference_frame,pose,bounds,region)
