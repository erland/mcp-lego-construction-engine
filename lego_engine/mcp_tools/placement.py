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
        """Search checked placements for one part; add_part mounts a returned placement_id.

        To put a part on a known stud, build_step with on is simpler. Hard filters
        combine: anchor_id (a mounted instance_id), position_ldu or bounds_ldu (raw
        LDraw, part origin), position_frame_ldu or bounds_frame_ldu [right,up,forward]
        (needs set_model_frame), quarter_turns, quarter_turns_frame, rotation_ldraw,
        side_studs_only, construction_region. null in a position axis leaves it free.
        preferred_position_ldu/_frame_ldu and preferences only rank.
        anchor_top_region and anchor_quarter_turns place relative to the anchor.
        constraints: geometric relations to reference_id parts, moving_feature minus
        reference_feature = offset_ldu along an axis.
        connector_requirements: exact connectors that must all be used, with addresses
        from inspect_model(include_connectors=true) and preview_part(show_connectors=true).
        An empty exact-origin search may return suggestions to search again.
        diagnostic_limit adds examples of rejected poses. complete=false means a limit
        was reached, not that no placement exists. compact=true shortens candidates.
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
        """Find an available part and a verified pose for it in one call.

        part: part_id, query, category, color, required_connections, size or
        minimum_quantity; an unlimited model needs part_id, query or category.
        placement: the same filters and preferences as find_placements. complete=false
        means a budget was reached. Mount a returned placement_id with add_part.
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
        """Explain why an exact pose is or is not valid, without changing anything.

        Give position_ldu or position_frame_ldu (frame [right,up,forward]) and
        optionally rotation_ldraw and the hard conditions of find_placements. Reports
        matched connectors, collisions and, with radius (0-80 LDU), nearby valid poses
        to search again. diagnostic_blocker_budget looks past the first blocker.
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
        """Picture a rejected or valid exact pose with its blockers and nearby suggestions.

        Same input as diagnose_placement. The candidate is blue, blockers red, unknown
        geometry amber. Nothing is mounted; search a suggestion again before using it.
        Returns JSON metadata (image_count), then PNG items (content/content_items).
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
        """Find two equal parts mirrored about a plane; mount with add_placement_pair.

        Either mirror_axis x or z (the anchor's local plane) or mirror_plane_frame
        right or forward (the model's). anchor_id takes the negative side and
        positive_anchor_id the other (default the same). negative_quarter_turns and
        negative_constraints limit the negative side.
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
