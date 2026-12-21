"""Shared hard placement filters and final-contact rejection classification."""
from dataclasses import dataclass
from math import isclose, isfinite, sqrt

from app.connect import Pose

from .mechanics import ROTATIONS
from .model_frame import FrameFilter, ModelFrame
from .placement_intent import AnchorIntent
from .relative_constraints import RelativeConstraints


PositionLDU = tuple[float, float, float]
SearchPositionLDU = tuple[float | None, float | None, float | None]
RotationLDraw = tuple[float, float, float, float, float, float, float, float, float]


def validate_search_position(position):
    if position is not None and (len(position) != 3 or
            not any(v is not None for v in position) or
            any(v is not None and not isfinite(v) for v in position)):
        raise ValueError('Search position needs three axes, at least one finite coordinate')


@dataclass(frozen=True)
class PositionPreference:
    """Rank origins by distance on specified axes only; never filter."""
    raw: SearchPositionLDU | None = None
    semantic: SearchPositionLDU | None = None

    def __post_init__(self):
        if (self.raw is None) == (self.semantic is None):
            raise ValueError('Specify exactly one preferred position')
        validate_search_position(self.raw)
        validate_search_position(self.semantic)

    def validate_frame(self, frame):
        if self.semantic is not None and frame is None:
            raise ValueError('Set the model reference frame before using a preferred frame position')

    def distance(self, frame, pose):
        xyz, target = ((pose.translation, self.raw) if self.raw is not None else
                       (frame.coordinates(pose.translation), self.semantic))
        return sqrt(sum((v-t)**2 for v,t in zip(xyz,target) if t is not None))


@dataclass(frozen=True)
class PlacementFilter:
    position_ldu: SearchPositionLDU | None = None
    position_tolerance_ldu: float = 0.001
    bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None
    quarter_turns: list[int] | None = None
    rotation_ldraw: RotationLDraw | None = None

    def __post_init__(self):
        if not isfinite(self.position_tolerance_ldu) or self.position_tolerance_ldu < 0:
            raise ValueError('Position tolerance must be finite and non-negative')
        validate_search_position(self.position_ldu)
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
            target is not None and abs(value - target) > self.position_tolerance_ldu
            for value, target in zip(xyz, self.position_ldu)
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
class FilterMatch:
    failed: list[str]
    anchor_alignment: dict | None = None
    constraints: dict | None = None


@dataclass(frozen=True)
class PreparedPlacementFilters:
    """Hard filters prepared once for an exact pose or many proposals.

    The caller owns model/revision validation, locking, stock, search
    budgets, ranking and response formatting. Only the ordered hard
    predicates and mechanical contact requirements are shared here.
    """
    frame: ModelFrame | None
    placement_filter: PlacementFilter | None
    frame_filter: FrameFilter | None
    anchor_intent: AnchorIntent | None
    anchor_inverse: Pose | None
    anchor_bounds: tuple | None
    moving_bounds: tuple | None
    constraints: RelativeConstraints | None
    references: list | None
    top_anchor: str | None

    @classmethod
    def prepare(cls, frame, index, moving_info, anchor_id, *,
                side_studs_only=False, placement_filter=None, frame_filter=None,
                anchor_intent=None, constraints=None):
        # The caller validates anchor existence and frame-filter availability
        # at the same point in its request as before.
        inverse = anchor_bounds = moving_bounds = references = top_anchor = None
        if anchor_intent is not None:
            if anchor_id is None:
                raise ValueError('anchor_id is required for relative placement')
            if anchor_intent.top_region is not None and side_studs_only:
                raise ValueError('Anchor top region conflicts with side_studs_only')
            anchor = index.get(anchor_id)
            moving = moving_info()
            anchor_intent.validate(anchor, moving)
            inverse = anchor.pose.inverse()
            anchor_bounds, moving_bounds = anchor.shape.bounds, moving.shape.bounds
            if anchor_intent.top_region is not None:
                top_anchor = anchor_id
        if constraints is not None:
            moving_bounds = moving_info().shape.bounds
            references = constraints.prepare(frame, index, moving_bounds)
        return cls(frame, placement_filter, frame_filter, anchor_intent, inverse,
                   anchor_bounds, moving_bounds, constraints, references, top_anchor)

    def _conditions(self, pose):
        """Yield predicates lazily in the established filter order."""
        if self.placement_filter is not None:
            yield 'ldraw', self.placement_filter.matches(pose), None
        if self.frame_filter is not None:
            semantic = self.frame.pose_data(pose)
            yield 'frame', self.frame_filter.matches(
                semantic['position_frame_ldu'], semantic['quarter_turns_frame']), None
        if self.anchor_intent is not None:
            alignment = self.anchor_intent.evaluate(pose, self.anchor_inverse,
                                                    self.anchor_bounds, self.moving_bounds)
            yield 'anchor', alignment is not None, alignment
        if self.constraints is not None:
            details = self.constraints.evaluate(self.frame, pose, self.moving_bounds, self.references)
            yield 'constraints', details is not None, details

    def evaluate(self, pose, *, collect_all=False):
        failed = []
        metadata = {}
        for name, matched, details in self._conditions(pose):
            if not matched:
                failed.append(name)
                if not collect_all:
                    break
            else:
                metadata[name] = details
        return FilterMatch(failed, metadata.get('anchor'), metadata.get('constraints'))


def mechanical_rejection(contacts, collision, kinds, anchor_id, side_studs_only, *,
                         evidence=None, detailed=False):
    """Classify a final-pose result without changing mechanical verification.

    Search without evidence preserves historical collision counts. With
    evidence, a conservative slab rejection is not a verified solid
    collision. Exact diagnosis also distinguishes missing required anchors
    from generic lack of contact; searches retain their coarse counters.
    """
    if collision == 'rejected':
        return ('collision' if evidence is None or
                evidence.get('blocking_collision', {}).get('geometry_basis') == 'solid_overlap'
                else 'collision_unknown')
    if collision == 'unknown' or (not detailed and collision != 'verified'):
        return 'collision_unknown'
    if detailed and evidence is not None and evidence.get('contact_check') == 'required_anchor_contact_missing':
        return 'required_anchor_contact_missing'
    if not contacts or (side_studs_only and 'side_stud' not in kinds):
        return 'no_free_contact'
    if anchor_id is not None and anchor_id not in contacts:
        return 'required_anchor_contact_missing' if detailed else 'no_free_contact'
    return None
