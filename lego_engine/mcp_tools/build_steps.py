"""MCP tools: Building several parts in one step."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..build_steps import BuildStepPart, Repeat, MAX_STEP_PARTS, MAX_STEPS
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
                   parts: Annotated[list[BuildStepPart] | None,
                                    Field(min_length=1, max_length=MAX_STEP_PARTS)] = None,
                   dry_run: bool = True, repeat: Repeat | None = None, compact: bool = True,
                   steps: Annotated[list[Annotated[list[BuildStepPart],
                        Field(min_length=1, max_length=MAX_STEP_PARTS)]] | None,
                        Field(min_length=1, max_length=MAX_STEPS)] = None) -> dict[str, object]:
        """Add parts. The normal way to build: check, then commit with dry_run=false.

        Give parts (one step) or steps (up to 8 steps of 16 parts, each its own
        revision; accepted steps are kept and failed_step says where it
        stopped). Every part has ref, part_id, color and where it goes:
        on: {"ref":"core" or "instance_id":..., "stud":[column,row]} seats it on
        that stud, counted to the right and forward from the rear-left stud.
        "under":true hangs it below, counted over the underside sockets.
        "own_stud" picks which of the new part's own seats goes there.
        facing: forward|back|left|right turns its front (a slope's low side).
        Otherwise position_frame_ldu [right,up,forward] or raw position_ldu,
        with quarter_turns_frame, quarter_turns or rotation_ldraw. anchor_id or
        anchor_ref requires contact with that part. The first part of an empty
        model needs no position.

        repeat={"count":4} (or 2) also adds copies turned about the vertical
        axis, named ref~2 and so on; refs limits which rows. For a symmetric
        model write one side only:
        repeat={"count":4,"refs":["slope"]}.

        A refused step lists up to eight failing rows with what blocks them and
        a free pose nearby. compact=false adds contacts and rotations.
        """
        result = engine.build_step(model_id, expected_revision, parts, dry_run=dry_run, repeat=repeat,
                                   steps=steps, owner=owner())
        if compact:
            for step in (result, *result.get('steps', ())):
                if step.get('parts'):
                    step['parts'] = [compact_part(row) for row in step['parts']]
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
