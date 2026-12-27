"""Bounded joint part/color and placement search for one construction intent."""
from collections import Counter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .inventory_alternatives import substitute
from . import placement_search
from .placement_search import SearchOptions
from .model_frame import FrameFilter
from . import construction_space
from .placement_intent import AnchorIntent, TopRegion
from .placement_validation import PlacementFilter, PositionLDU, SearchPositionLDU, PositionPreference, RotationLDraw
from .relative_constraints import RelativeConstraints, PlacementPreferences

Text = Annotated[str, Field(min_length=1, max_length=128)]
Turn = Literal[0, 1, 2, 3]


class PartSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    part_id: Text | None = None
    query: Annotated[str, Field(max_length=128)] = ''
    category: Text | None = None
    color: Annotated[int, Field(strict=True, ge=0)] | None = None
    required_connections: Annotated[list[Text], Field(max_length=16)] = Field(default_factory=list)
    min_size_ldu: PositionLDU | None = None
    max_size_ldu: PositionLDU | None = None
    allow_horizontal_rotation: bool = True
    minimum_quantity: Annotated[int, Field(strict=True, ge=1, le=10000)] = 1

    @model_validator(mode='after')
    def one_part_query(self):
        if self.part_id is not None and self.query.strip():
            raise ValueError('Choose exact part_id or query, not both')
        return self


class PlacementSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    anchor_id: Text | None = None
    construction_region: construction_space.VolumeName | None = None
    side_studs_only: bool = False
    position_ldu: SearchPositionLDU | None = None
    position_tolerance_ldu: Annotated[float, Field(ge=0, allow_inf_nan=False)] = .001
    bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None
    quarter_turns: Annotated[list[Turn], Field(min_length=1, max_length=4)] | None = None
    rotation_ldraw: RotationLDraw | None = None
    anchor_top_region: TopRegion | None = None
    anchor_quarter_turns: Annotated[list[Turn], Field(min_length=1, max_length=4)] | None = None
    position_frame_ldu: SearchPositionLDU | None = None
    bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None
    quarter_turns_frame: Annotated[list[Turn], Field(min_length=1, max_length=4)] | None = None
    constraints: RelativeConstraints | None = None
    preferences: PlacementPreferences | None = None
    preferred_position_ldu: SearchPositionLDU | None = None
    preferred_position_frame_ldu: SearchPositionLDU | None = None

    def filters(self, model):
        construction_space.prepare(model,self.construction_region)
        if self.anchor_id is not None and model.index.get(self.anchor_id) is None:
            raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
        raw = None
        if any(v is not None for v in (self.position_ldu, self.bounds_ldu, self.quarter_turns, self.rotation_ldraw)):
            raw = PlacementFilter(self.position_ldu, self.position_tolerance_ldu,
                                  self.bounds_ldu, self.quarter_turns, self.rotation_ldraw)
        anchor = None
        if self.anchor_top_region is not None or self.anchor_quarter_turns is not None:
            if self.anchor_id is None:
                raise ValueError('anchor_id is required for relative placement')
            if self.side_studs_only and self.anchor_top_region is not None:
                raise ValueError('Anchor top region conflicts with side_studs_only')
            anchor = AnchorIntent(self.anchor_top_region,
                                  tuple(self.anchor_quarter_turns) if self.anchor_quarter_turns is not None else None)
        frame = None
        if any(v is not None for v in (self.position_frame_ldu, self.bounds_frame_ldu, self.quarter_turns_frame)):
            frame = FrameFilter(self.position_frame_ldu, self.bounds_frame_ldu,
                                self.quarter_turns_frame, self.position_tolerance_ldu)
        if any(v is not None for v in (frame, self.constraints, self.preferences)) and model.reference_frame is None:
            raise ValueError('Set the model reference frame before using frame filters, constraints or preferences')
        if self.constraints is not None and any(model.index.get(r.reference_id) is None for r in self.constraints.relations):
            raise ValueError('Unknown constraint reference instance')
        target = None
        if self.preferred_position_ldu is not None or self.preferred_position_frame_ldu is not None:
            target = PositionPreference(self.preferred_position_ldu, self.preferred_position_frame_ldu)
            target.validate_frame(model.reference_frame)
        return {'position_preference':target, 'anchor_id':self.anchor_id, 'side_studs_only':self.side_studs_only,
                'placement_filter':raw, 'anchor_intent':anchor, 'frame_filter':frame,
                'constraints':self.constraints, 'preferences':self.preferences, 'construction_region':self.construction_region}


class ConstructionSearchBudget(BaseModel):
    model_config = ConfigDict(extra='forbid')
    max_parts: Annotated[int, Field(strict=True, ge=1, le=24)] = 12
    max_catalog_rows: Annotated[int, Field(strict=True, ge=1, le=4096)] = 1024
    max_proposals: Annotated[int, Field(strict=True, ge=1, le=16384)] = 8192
    max_checks: Annotated[int, Field(strict=True, ge=1, le=256)] = 256


def rank(row):
    # Same geometric tie-breakers as the single-part search, then exact identity.
    return (row.get('position_distance_ldu', 0), tuple(row.get('preference_rank', ())),
            row.get('anchor_alignment', {}).get('center_distance_squared_ldu', 0),
            -len(row['contacts']), sum(v*v for v in row['position_ldu']),
            tuple(row['position_ldu']), tuple(row['rotation_ldraw']), row['part_id'], row['color'])


def search(engine, model_id, model, part, placement, limit, budget, owner):
    part = PartSelection.model_validate(part)
    placement = PlacementSelection.model_validate(placement) if placement is not None else PlacementSelection()
    budget = ConstructionSearchBudget.model_validate(budget) if budget is not None else ConstructionSearchBudget()
    if not model.pieces:
        raise ValueError('Seed the model before searching')
    if type(limit) is not int or not 1 <= limit <= 16:
        raise ValueError('Limit must be between 1 and 16')
    if model.allowed is None and engine._stock(model) is None and not (
        part.part_id or part.query.strip() or part.category and part.category.strip()):
        raise ValueError('Unlimited catalog search requires part_id, query or category')
    options = placement.filters(model)
    replaced, stock = None, engine._inventory_rules.stock(model)
    if part.part_id and stock is not None:
        colors = [part.color] if part.color is not None else sorted({key[1] for key in stock})
        for colour in colors:
            used_part, replaced = substitute(engine, model, part.part_id, colour)
            if replaced:
                part = part.model_copy(update={'part_id': used_part})
                break
    scan = {'rows_seen':0, 'budget_reached':False}
    rows = engine._inventory_rules.list_parts(
        model, query=part.part_id or part.query, category=part.category, limit=budget.max_parts+1,
        required_connections=part.required_connections, min_size_ldu=part.min_size_ldu,
        max_size_ldu=part.max_size_ldu, allow_horizontal_rotation=part.allow_horizontal_rotation,
        minimum_quantity=part.minimum_quantity, color=part.color,
        _scan_budget=budget.max_catalog_rows, _scan_stats=scan, _exact_part_id=part.part_id)
    truncation = set()
    if scan['budget_reached']:
        truncation.add('catalog_budget')
    if len(rows) > budget.max_parts:
        truncation.add('part_budget')
    rows = rows[:budget.max_parts]
    candidates, sink, rejected, filtered = [], {}, Counter(), Counter()
    anchor_id = options.pop('anchor_id')
    requirements = SearchOptions(**options)
    seen = checks = attempted = verified = 0
    for i, row in enumerate(rows):
        if seen >= budget.max_proposals or checks >= budget.max_checks:
            if seen >= budget.max_proposals:
                truncation.add('proposal_budget')
            if checks >= budget.max_checks:
                truncation.add('pose_budget')
            break
        # Reserve a fair share for later part/color rows. Unused allowance
        # carries forward; caps reached per row remain explicitly incomplete.
        remaining_rows = len(rows)-i
        pose_allowance = max(1, (budget.max_checks-checks)//remaining_rows)
        proposal_allowance = max(1, (budget.max_proposals-seen)//remaining_rows)
        color = row.get('color', part.color if part.color is not None else 16)
        attempted += 1
        result = placement_search.search(engine, model_id, model, row['part_id'], color, anchor_id, limit,
                                         requirements, pose_budget=pose_allowance,
                                         proposal_budget=proposal_allowance, candidate_sink=sink)
        if 'search' not in result:
            rejected[result.get('diagnostic','part_unavailable')] += 1
            continue
        stats = result['search']
        seen += stats['proposals_seen']
        checks += stats['checked']
        verified += stats['verified']
        rejected.update(result['rejected'])
        filtered.update(stats['filtered_by'])
        truncation.update(stats['truncation_reasons'])
        candidates.extend({**row, **candidate, 'color':color} for candidate in result['candidates'])
    candidates.sort(key=rank)
    if len(candidates) > limit:
        truncation.add('result_limit')
    candidates = candidates[:limit]
    # Only returned candidates become usable by add_part/preview_changes.
    # No revision, model state or stock changes, and no losing alternatives retained.
    model.candidates.update({r['placement_id']:sink[r['placement_id']] for r in candidates})
    reasons = [reason for reason in ('catalog_budget','part_budget','proposal_budget','pose_budget','result_limit')
               if reason in truncation]
    result = {**engine._geometry_notice(model), **({'substituted_part':replaced} if replaced else {}),
              'revision':model.revision, 'candidates':candidates,
              'complete':not reasons, 'truncated_by':reasons[0] if reasons else None,
              'rejected':dict(rejected), 'filtered_out':sum(filtered.values()),
              'search':{'catalog_rows_seen':scan['rows_seen'], 'part_color_rows_selected':len(rows),
                        'part_color_rows_attempted':attempted, 'proposals_seen':seen, 'checked':checks,
                        'verified':verified, 'filtered_by':dict(filtered),
                        'budget':budget.model_dump(), 'truncation_reasons':reasons}}
    if not candidates:
        result['diagnostic'] = ('search_incomplete' if reasons else 'no_matching_parts' if not rows
                                else 'no_verified_placement')
    return result
