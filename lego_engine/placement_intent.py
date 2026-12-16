"""Geometry for intent expressed in a placed anchor's local frame."""
from dataclasses import dataclass
from math import isclose
from typing import Literal

from app.connect.spatial import placed_box

from .mechanics import ROTATIONS, top_stud

TopRegion = Literal[
    'center', 'min_x', 'max_x', 'min_z', 'max_z',
    'min_x_min_z', 'min_x_max_z', 'max_x_min_z', 'max_x_max_z',
]
REGION_EDGES = {
    'center': (),
    'min_x': ((0, 0),),
    'max_x': ((1, 0),),
    'min_z': ((0, 2),),
    'max_z': ((1, 2),),
    'min_x_min_z': ((0, 0), (0, 2)),
    'min_x_max_z': ((0, 0), (1, 2)),
    'max_x_min_z': ((1, 0), (0, 2)),
    'max_x_max_z': ((1, 0), (1, 2)),
}
ALIGNMENT_TOLERANCE_LDU = 0.01


@dataclass(frozen=True)
class AnchorIntent:
    top_region: TopRegion | None = None
    quarter_turns: tuple[int, ...] | None = None

    def __post_init__(self):
        if self.top_region is not None and self.top_region not in REGION_EDGES:
            raise ValueError('Unknown anchor top region')
        if self.quarter_turns is not None and (
            not self.quarter_turns or any(turn not in range(4) for turn in self.quarter_turns)
        ):
            raise ValueError('Anchor quarter turns must contain values from 0 to 3')

    def validate(self, anchor, moving):
        if anchor.pose.rotation not in ROTATIONS:
            raise ValueError('Relative placement requires an upright anchor with a quarter-turn rotation')
        if self.top_region is not None:
            if not any(top_stud(c) for c in anchor.info.connectors):
                raise ValueError('Anchor has no known top studs')
            if anchor.shape.bounds is None or moving.shape.bounds is None:
                raise ValueError('Missing bounds for anchor-relative placement')

    def evaluate(self, pose, anchor_inverse, anchor_bounds, moving_bounds):
        """Return match metadata, or None when a hard condition fails."""
        local = anchor_inverse.compose(pose)
        turn = ROTATIONS.index(local.rotation) if local.rotation in ROTATIONS else None
        if self.quarter_turns is not None and turn not in self.quarter_turns:
            return None
        details = {'position_anchor_ldu': local.translation, 'quarter_turns_anchor': turn}
        if self.top_region is None:
            return details

        if turn is None:
            return None
        bounds = placed_box(local, moving_bounds)
        anchor_lo, anchor_hi = anchor_bounds
        moving_lo, moving_hi = bounds
        tol = ALIGNMENT_TOLERANCE_LDU
        if any(moving_lo[i] < anchor_lo[i] - tol or moving_hi[i] > anchor_hi[i] + tol for i in (0, 2)):
            return None
        offsets = tuple(
            ((moving_lo[i] + moving_hi[i]) - (anchor_lo[i] + anchor_hi[i])) / 2 for i in (0, 2)
        )
        edges = REGION_EDGES[self.top_region]
        if edges:
            if any(not isclose(bounds[end][axis], anchor_bounds[end][axis], rel_tol=0, abs_tol=tol)
                   for end, axis in edges):
                return None
        elif any(abs(offset) > tol for offset in offsets):
            return None
        return {**details, 'top_region': self.top_region, 'center_offset_xz_ldu': offsets,
                'center_distance_squared_ldu': sum(offset * offset for offset in offsets)}


def geometry(placed):
    """Report the same anchor frame and bounds used by relative placement."""
    return {
        'bounds_local_ldu': placed.shape.bounds,
        'bounds_model_ldu': placed_box(placed.pose, placed.shape.bounds),
        'top_studs_local_ldu': sorted({c.position for c in placed.info.connectors if top_stud(c)}),
        'anchor_top_regions_available': placed.pose.rotation in ROTATIONS
        and placed.shape.bounds is not None and any(top_stud(c) for c in placed.info.connectors),
    }
