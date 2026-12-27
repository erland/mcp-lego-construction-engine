"""MCP tools: Building several parts in one step."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..build_steps import BuildStepPart, Repeat, MAX_STEP_PARTS
from ..step_search import StepPart, StepSearchBudget, MAX_SEARCH_STEP_PARTS
from .common import ModelView, compact_part, preview_response, resolve_view


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    thumbnails = context.thumbnails

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def build_step(model_id: str, expected_revision: int,
                   parts: Annotated[list[BuildStepPart], Field(min_length=1, max_length=MAX_STEP_PARTS)],
                   dry_run: bool = True, repeat: Repeat | None = None,
                   compact: bool = False) -> dict[str, object]:
        """Validate an ordered group of exact poses, then optionally commit atomically.

        Each part has a unique ref, part_id, color and one of on, raw
        position_ldu or semantic position_frame_ldu. Prefer on, which needs no
        coordinates: {"ref":"core","stud":[1,0]} (or instance_id) seats the part
        on that upward stud, counted [column, row] to the right of and in front
        of the rear-left stud, in the model frame (without one: right=+X,
        forward=-Z). on.own_stud picks which of the new part's own underside studs
        goes there, counted the same way as turned; default [0,0], its rear-left.
        facing=forward|back|left|right turns its front (the low side of a
        slope) that way. Otherwise choose raw rotation_ldraw, raw quarter_turns
        or quarter_turns_frame; default raw identity. anchor_id
        refers to a mounted instance; anchor_ref refers to an earlier part in
        this same step. A first seed must be at raw origin and identity.
        Optional construction_region requires full bounds inside a named region.
        No searching or snapping occurs. All later parts require verified
        contact and collision checks, and aggregate inventory must suffice.
        repeat={"count":4} (or 2) adds copies turned about the vertical axis
        through center_frame_ldu [right, forward] (default the frame origin) of
        all rows, or of refs; copies are named ref~2, ref~3, ref~4.
        dry_run=true (default) does not modify the model or create IDs usable
        for later placement. dry_run=false revalidates and commits only if the
        entire group passes. Returns local refs, poses, contacts and committed
        instance IDs. A refused step lists up to eight failing refs in
        diagnostics (diagnostic is the first), with blocked_by for a collision
        and, when one is found, a free nearby pose with the same orientation.
        Undo removes the step. compact=true returns only ref, instance_id and
        pose for each part.
        """
        result = engine.build_step(model_id, expected_revision, parts, dry_run=dry_run, repeat=repeat,
                                   owner=owner())
        if compact and result['valid']:
            result['parts'] = [compact_part(row) for row in result['parts']]
        return result

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def find_build_steps(model_id: str, expected_revision: int,
                         parts: Annotated[list[StepPart], Field(min_length=1,max_length=MAX_SEARCH_STEP_PARTS)],
                         limit: Annotated[int, Field(strict=True,ge=1,le=4)] = 2,
                         budget: StepSearchBudget | None = None) -> dict[str, object]:
        """Search a small ordered step with exact parts and bounded part/pose alternatives.

        Each row is either the exact build_step part, or ref plus part selection
        (part_id or catalog filters), optional placement filters (including null axes and preferred positions) and anchor_ref
        to an earlier step row. For relative constraints, reference_id='ref:NAME'
        refers to an earlier row; normal instance IDs refer to mounted pieces.
        A new empty model must start with an exact seed. Search checks remaining
        inventory and contacts against private branches, backtracking if later
        requirements fail. All budgets are shared; incomplete is not impossible.
        Return up to four exact parts arrays, ready for preview_build_steps and
        build_step(dry_run=false) at the same revision. No mounting or reservation.
        """
        return engine.find_build_steps(model_id,expected_revision,parts,limit=limit,budget=budget,owner=owner())

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_build_steps(model_id: str, expected_revision: int,
                            alternatives: Annotated[list[Annotated[list[BuildStepPart],
                                Field(min_length=1,max_length=MAX_STEP_PARTS)]],Field(min_length=1,max_length=4)],
                            views: Annotated[list[ModelView], Field(min_length=1,max_length=2)] | None = None,
                            highlight_new_parts: bool = True,
                            dim_existing_parts: bool = True) -> list[TextContent | ImageContent]:
        """Revalidate and compare complete exact step alternatives, without mounting.

        Pass alternatives as arrays of exact parts, e.g. each find_build_steps
        alternative's parts array. Returns common-scale PNG contact sheets.
        Commit the chosen parts array with build_step at the same revision.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        base, rows = engine.build_step_preview_snapshot(model_id,expected_revision,alternatives,owner=owner())
        requested = views or ['isometric']
        resolved = [resolve_view(view,base.get('reference_frame')) for view in requested]
        images, frame = thumbnails.compare(engine,base,rows,resolved,highlight_new_parts=highlight_new_parts,
                                           dim_existing_parts=dim_existing_parts)
        info = {'revision':expected_revision,'visual_preview_only':True,'shared_frame_scene_bounds':list(frame),
                'candidates':[{'number':i+1,**row} for i,row in enumerate(rows)],
                'images':[{'view':requested[i],'image_number':i+1,
                           'width':struct.unpack_from('>I',data,16)[0],
                           'height':struct.unpack_from('>I',data,20)[0]}
                          for i,data in enumerate(images.values())]}
        return preview_response(info, images.values())
