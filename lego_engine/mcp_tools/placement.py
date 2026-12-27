"""MCP tools: Searching, diagnosing and adding single parts."""
import struct
from typing import Annotated, Literal

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..engine import PlacementFilter, PositionLDU, RotationLDraw
from ..placement_validation import SearchPositionLDU, PositionPreference
from ..connector_requirements import ConnectorRequirements
from ..placement_intent import AnchorIntent, TopRegion
from ..preview import PreviewUnavailable
from ..diagnostic_preview import render_diagnosis
from ..model_frame import FrameFilter
from ..relative_constraints import PlacementPreferences, RelativeConstraints
from ..construction_options import PartSelection, PlacementSelection, ConstructionSearchBudget
from ..construction_space import VolumeName
from .common import ModelView, compact_part, preview_response, DIRECTION_LEGEND, resolve_view


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    thumbnails = context.thumbnails

    @server.tool(structured_output=True, meta=tool_meta)
    def seed_part(model_id: str, expected_revision: int, part_id: str, color: int = 16, include_change_summary: bool = False) -> dict[str, object]:
        """Place the first part at the model origin; include_change_summary returns actual IDs, poses and contacts."""
        return engine.seed_part(model_id, expected_revision, part_id, color, owner=owner(), include_change_summary=include_change_summary)

    @server.tool(structured_output=True, meta=tool_meta)
    def find_placements(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                        anchor_id: str | None = None, limit: int = 20,
                        side_studs_only: bool = False,
                        position_ldu: SearchPositionLDU | None = None,
                        position_tolerance_ldu: float = 0.001,
                        bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                        quarter_turns: list[int] | None = None,
                        rotation_ldraw: RotationLDraw | None = None,
                        anchor_top_region: TopRegion | None = None,
                        anchor_quarter_turns: list[int] | None = None,
                        position_frame_ldu: SearchPositionLDU | None = None,
                        bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                        quarter_turns_frame: list[int] | None = None,
                        constraints: RelativeConstraints | None = None,
                        preferences: PlacementPreferences | None = None,
                        construction_region: VolumeName | None = None,
                        preferred_position_ldu: SearchPositionLDU | None = None,
                        preferred_position_frame_ldu: SearchPositionLDU | None = None,
                        suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 24,
                        connector_requirements: ConnectorRequirements | None = None,
                        diagnostic_limit: Annotated[int, Field(strict=True, ge=0, le=6)] = 0,
                        compact: bool = False) -> dict[str, object]:
        """Find checked placements; prefer model-frame coordinates after set_model_frame.

        anchor_id must be a mounted instance_id (not a catalog part_id) and requires
        contact with it. Filter the new part origin by raw LDraw position_ldu (tolerance per axis) or inclusive bounds_ldu
        [min_xyz, max_xyz]. Limit orientation by quarter_turns about Y (0–3)
        or the nine rotation_ldraw values returned for a placement. All filters
        combine. Upright stud contacts work in both build orders: a moving underside
        can meet an existing top stud, or a moving top stud can meet an existing
        underside. Ordinary proposals rank before underside insertion when otherwise
        unconstrained; use position or preferred position to target a lower part.
        side_studs_only requires a horizontal stud contact.
        connector_requirements: 1–16 explicitly versioned mounted target connectors,
        optionally each paired with an explicitly versioned source connector. ALL
        must be verified by the final-pose validator, not merely geometrically near.
        Read addresses via inspect_model(include_connectors=true) and preview_part(show_connectors=true).
        Without anchor_id, proposals are generated at the required target instances.
        The returned placement_id binds the requirements; add_part rechecks them.
        With anchor_id, anchor_top_region selects a flush edge, corner, or
        center in the upright anchor's local X/Z frame. Edge results prefer
        centered alignment along the edge. anchor_quarter_turns limits the
        orientation relative to the anchor. inspect_model can show local bounds.
        With set_model_frame, position_frame_ldu and bounds_frame_ldu constrain the
        origin in [right, up, forward] LDU; quarter_turns_frame uses rotations
        relative to the frame-aligned LDraw orientation. They combine with all other filters.
        constraints adds hard geometric conditions in that frame: orientation longitudinal
        (longer along forward) or transverse (longer along right), and up to eight
        relations to existing reference_id instances (not necessarily contact anchors).
        On axis right/up/forward, moving_feature minus reference_feature must equal
        offset_ldu within tolerance_ldu; features are origin/min/max/center of the
        transformed full LDraw bounds. E.g. moving min minus reference max = 80
        gives four studs of projected clearance in the positive axis direction.

        preferences is optional soft ranking in the defined model frame: orientation
        (longitudinal/transverse), centered (near right=0), then region
        (front/back/left/right, toward that direction). Uses transformed full bounds
        centers and extents; smaller preference_rank is better. These never exclude
        a geometrically valid pose. The best ranked eligible proposals are checked
        first, up to 256 mechanical checks and 16384 enumerated proposals with
        preferences. All hard filters and mechanical checks remain mandatory.
        Global construction space is enforced automatically. construction_region
        optionally requires the entire part bounds inside a named target.
        Null axes in position_ldu or position_frame_ldu are unconstrained: let
        the engine find mounting height, e.g. [0,null,-80]. Specify at least
        one axis. preferred_position_ldu or preferred_position_frame_ldu ranks
        by distance on supplied axes without excluding valid poses. Use these
        for estimated coordinates rather than hard filters.
        A completed empty exact-origin search may return advisory suggestions
        within suggestion_radius_ldu (default 24, 0 disables). Only the origin
        filter is relaxed; all other hard constraints remain. Suggestions lack
        placement IDs; search the suggested exact pose again before mounting.
        diagnostic_limit (0–6, default 0) adds bounded rejected-pose examples,
        filter deviations, profile status and next actions, without changing
        candidates, counters or normal search budgets. Examples have no placement ID.
        Search reports checked, filtered_by and truncation_reasons. complete=false
        means a budget or result limit was reached; zero results in an incomplete
        search do not prove that no valid pose exists. Narrow the region or anchor.
        compact=true returns each candidate as placement_id, position and
        turns only, a fraction of the size.
        """
        placement_filter = None
        if any(value is not None for value in (position_ldu, bounds_ldu, quarter_turns, rotation_ldraw)):
            placement_filter = PlacementFilter(position_ldu, position_tolerance_ldu, bounds_ldu,
                                               quarter_turns, rotation_ldraw)
        anchor_intent = None
        if anchor_top_region is not None or anchor_quarter_turns is not None:
            turns = tuple(anchor_quarter_turns) if anchor_quarter_turns is not None else None
            anchor_intent = AnchorIntent(anchor_top_region, turns)
        frame_filter = None
        if any(value is not None for value in (position_frame_ldu, bounds_frame_ldu, quarter_turns_frame)):
            frame_filter = FrameFilter(position_frame_ldu, bounds_frame_ldu, quarter_turns_frame, position_tolerance_ldu)
        target = None
        if preferred_position_ldu is not None or preferred_position_frame_ldu is not None:
            target = PositionPreference(preferred_position_ldu, preferred_position_frame_ldu)
        result = engine.find_placements(model_id, expected_revision, part_id, color, anchor_id, limit,
                                      side_studs_only=side_studs_only, placement_filter=placement_filter,
                                      anchor_intent=anchor_intent, frame_filter=frame_filter, constraints=constraints,
                                      preferences=preferences, construction_region=construction_region, owner=owner(),
                                      position_preference=target, suggestion_radius_ldu=suggestion_radius_ldu,
                                      connector_requirements=connector_requirements, diagnostic_limit=diagnostic_limit)
        if compact:
            result['candidates'] = [compact_part(row) for row in result['candidates']]
        return result

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def find_construction_options(model_id: str, expected_revision: int, part: PartSelection,
                                  placement: PlacementSelection | None = None,
                                  limit: Annotated[int, Field(strict=True, ge=1, le=16)] = 8,
                                  budget: ConstructionSearchBudget | None = None) -> dict[str, object]:
        """Find a suitable available part AND a verified mounting pose in one call.

        part filters: exact part_id or query; category, physical LDraw color,
        required_connections, local min/max LDU size, minimum_quantity.
        Finite color stock yields its actual part/color rows. Otherwise specify
        color or use inherited color 16. Unlimited catalog requires a narrowed
        part_id/query/category. placement accepts the same hard anchor, raw
        and frame filters, constraints and soft preferences as find_placements,
        including null position axes and preferred_position_ldu/preferred_position_frame_ldu.
        A shared bounded budget covers catalog rows, part/color rows, yielded
        proposals and mechanical checks, not a full budget per part.
        complete=false means search/result limits; no candidates then does not
        prove no valid placement. Narrow filters or increase the bounded budget.
        All returned placement_ids work with add_part and preview_placements
        at the specified revision. Nothing is mounted or consumed by search.
        """
        return engine.find_construction_options(model_id, expected_revision, part, placement,
                                                limit=limit, budget=budget, owner=owner())

    def diagnosis_options(position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
                          bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame,
                          anchor_top_region, anchor_quarter_turns, constraints, suggestion_radius_ldu,
                          construction_region, connector_requirements, diagnostic_blocker_budget):
        raw_filter = PlacementFilter(bounds_ldu=bounds_ldu,quarter_turns=quarter_turns) if (
            bounds_ldu is not None or quarter_turns is not None) else None
        frame_filter = FrameFilter(bounds=bounds_frame_ldu,turns=quarter_turns_frame) if (
            bounds_frame_ldu is not None or quarter_turns_frame is not None) else None
        anchor_intent = AnchorIntent(anchor_top_region,tuple(anchor_quarter_turns) if anchor_quarter_turns is not None else None) if (
            anchor_top_region is not None or anchor_quarter_turns is not None) else None
        return dict(position_ldu=position_ldu, position_frame_ldu=position_frame_ldu,
                    rotation_ldraw=rotation_ldraw, anchor_id=anchor_id, side_studs_only=side_studs_only,
                    placement_filter=raw_filter, frame_filter=frame_filter, anchor_intent=anchor_intent,
                    constraints=constraints, suggestion_radius_ldu=suggestion_radius_ldu,
                    construction_region=construction_region, connector_requirements=connector_requirements,
                    diagnostic_blocker_budget=diagnostic_blocker_budget)

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def diagnose_placement(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                           position_ldu: PositionLDU | None = None,
                           position_frame_ldu: PositionLDU | None = None,
                           rotation_ldraw: RotationLDraw = (1,0,0,0,1,0,0,0,1),
                           anchor_id: str | None = None, side_studs_only: bool = False,
                           bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           quarter_turns: list[int] | None = None,
                           quarter_turns_frame: list[int] | None = None,
                           anchor_top_region: TopRegion | None = None,
                           anchor_quarter_turns: list[int] | None = None,
                           constraints: RelativeConstraints | None = None,
                           suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 0,
                           construction_region: VolumeName | None = None,
                           connector_requirements: ConnectorRequirements | None = None,
                           diagnostic_blocker_budget: Annotated[int, Field(strict=True, ge=0, le=32)] = 0
                           ) -> dict[str, object]:
        """Explain a specific pose using the same validator as placement/commit.

        Provide exactly one raw LDraw position [x,y,z] or model-frame position
        [right,up,forward]. rotation_ldraw is an explicit proper rigid matrix
        in LDraw coordinates, not relative to the frame. Optional bounds, turns,
        anchor intent, constraints and connector_requirements are hard conditions (as in find_placements).
        Checks report matched instance/connector pairs, raw collision evidence
        and any accepted refinement, unknown geometry or no free contact.
        Collision scanning stops at the first blocker by default. Set
        diagnostic_blocker_budget (0–32) to inspect that many additional nearby
        instances after the first blocker, and include filter deviations and
        exact correction vectors. Evidence lists remain capped.
        An optional radius (0–80 LDU) searches nearby verified poses under
        the same hard filters and bounded search budget; at most 3 suggestions,
        no placement IDs. Search the suggested pose again before mounting.
        This call does not mutate parts, revision, inventory or candidate IDs.
        """
        return engine.diagnose_placement(model_id, expected_revision, part_id, color, owner=owner(),
                                         **diagnosis_options(
            position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
            bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame, anchor_top_region,
            anchor_quarter_turns, constraints, suggestion_radius_ldu, construction_region,
            connector_requirements, diagnostic_blocker_budget))

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_placement_diagnosis(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                           position_ldu: PositionLDU | None = None,
                           position_frame_ldu: PositionLDU | None = None,
                           rotation_ldraw: RotationLDraw = (1,0,0,0,1,0,0,0,1),
                           anchor_id: str | None = None, side_studs_only: bool = False,
                           bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           quarter_turns: list[int] | None = None,
                           quarter_turns_frame: list[int] | None = None,
                           anchor_top_region: TopRegion | None = None,
                           anchor_quarter_turns: list[int] | None = None,
                           constraints: RelativeConstraints | None = None,
                           suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 24,
                           construction_region: VolumeName | None = None,
                           connector_requirements: ConnectorRequirements | None = None,
                           diagnostic_blocker_budget: Annotated[int, Field(strict=True, ge=0, le=32)] = 8,
                           views: Annotated[list[ModelView], Field(min_length=1, max_length=2)] | None = None,
                           max_alternatives: Annotated[int, Field(strict=True, ge=0, le=3)] = 2
                           ) -> list[TextContent | ImageContent]:
        """Visualize an exact requested pose (including rejection) and nearby verified suggestions.

        Same pose and hard filters as diagnose_placement. Default: 24 LDU nearby
        search, 8 extra collision checks, up to 2 suggestions. Up to two views,
        each a numbered contact sheet with shared camera and scale. The blue
        translucent x-ray candidate is not mounted. Red marks solid-overlap blockers;
        amber means approximate or unknown geometry, not exact solid collision.
        Numbered connector callouts link to evidence (occupancy is observational).
        Nothing changes on the model or in its candidate registry.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper.
        If rendering is unavailable, diagnosis remains and preview_error explains why.
        Suggestions must be searched again before mounting.
        """
        diagnosis, base, ldraw_id = engine.placement_diagnosis_snapshot(
            model_id, expected_revision, part_id, color, owner=owner(), **diagnosis_options(
            position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
            bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame, anchor_top_region,
            anchor_quarter_turns, constraints, suggestion_radius_ldu, construction_region,
            connector_requirements, diagnostic_blocker_budget))
        requested = views or ['isometric']
        frame_data = base.get('reference_frame')
        resolved = [resolve_view(v, frame_data) for v in requested]
        if len(set(resolved)) != len(resolved):
            raise ValueError('Provide distinct resolved views')
        info = {'model_id':model_id, 'revision':expected_revision, 'diagnosis':diagnosis,
                'reference_frame':frame_data, 'visual_preview_only':True,
                **({'direction_legend':DIRECTION_LEGEND} if frame_data else {})}
        try:
            with thumbnails.lock:
                visual, images = render_diagnosis(engine, base, diagnosis, ldraw_id, resolved,
                                                  max_alternatives=max_alternatives)
        except PreviewUnavailable as exc:
            return preview_response({**info, 'preview_available':False, 'preview_error':str(exc), 'images':[]})
        return preview_response({**info, **visual, 'preview_available':True,
                                 'images':[{'view':v, 'ldraw_view':r, 'image_number':i+1,
                                            'width':struct.unpack_from('>I',images[r],16)[0],
                                            'height':struct.unpack_from('>I',images[r],20)[0]}
                                           for i,(v,r) in enumerate(zip(requested,resolved))]}, images.values())

    @server.tool(structured_output=True, meta=tool_meta)
    def find_symmetric_placements(model_id: str, expected_revision: int, part_id: str, anchor_id: str,
                                  mirror_axis: Literal['x', 'z'] | None = None,
                                  anchor_end: Literal['min', 'max'] | None = None,
                                  negative_quarter_turns: list[int] | None = None,
                                  color: int = 16, limit: int = 8,
                                  positive_anchor_id: str | None = None,
                                  mirror_plane_frame: Literal['right', 'forward'] | None = None,
                                  negative_constraints: RelativeConstraints | None = None) -> dict[str, object]:
        """Find a same-part pair mirrored across an explicit plane.

        By default mirror_axis x (or z) selects the anchor-local X=0 or Z=0
        plane and both parts connect to anchor_id. Alternatively set
        mirror_plane_frame to right (right=0) or forward (forward=0), using
        set_model_frame first. anchor_id is the negative-side contact anchor;
        positive_anchor_id is the positive-side anchor (defaults to anchor_id).
        Do not combine mirror_axis with mirror_plane_frame. anchor_end ranks
        toward min/max along the other horizontal axis (semantic axis in frame
        mode). negative_quarter_turns limits the negative-side rotation relative
        to the anchor or frame-aligned LDraw orientation, respectively.
        negative_constraints (frame mode only) applies the same hard geometric
        relations as find_placements to the negative-side candidate before
        reflection. Both seats are checked together; search is read-only.
        """
        return engine.find_symmetric_placements(
            model_id, expected_revision, part_id, anchor_id, mirror_axis=mirror_axis,
            anchor_end=anchor_end, negative_quarter_turns=negative_quarter_turns,
            color=color, limit=limit, positive_anchor_id=positive_anchor_id,
            mirror_plane_frame=mirror_plane_frame, negative_constraints=negative_constraints, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def add_placement_pair(model_id: str, expected_revision: int, pair_id: str, include_change_summary: bool = False) -> dict[str, object]:
        """Apply both placements from a symmetric pair at the expected revision; include_change_summary returns actual IDs, poses and contacts."""
        return engine.add_placement_pair(model_id, expected_revision, pair_id, owner=owner(), include_change_summary=include_change_summary)

    @server.tool(structured_output=True, meta=tool_meta)
    def add_part(model_id: str, expected_revision: int, placement_id: str, include_change_summary: bool = False) -> dict[str, object]:
        """Apply one returned placement ID at the expected revision, rechecking bound connector requirements. include_change_summary returns actual IDs, poses and contacts."""
        return engine.add_part(model_id, expected_revision, placement_id, owner=owner(), include_change_summary=include_change_summary)
