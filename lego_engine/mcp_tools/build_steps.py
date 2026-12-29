"""MCP tools: Building several parts in one step."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..build_steps import BuildStepPart, Repeat, MAX_STEP_PARTS, MAX_STEPS
from .common import compact_part
from ..submodel_mount import Mount


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def build_step(model_id: str, expected_revision: int,
                   parts: Annotated[list[BuildStepPart] | None,
                                    Field(min_length=1, max_length=MAX_STEP_PARTS)] = None,
                   dry_run: bool = True, repeat: Repeat | None = None, compact: bool = True,
                   steps: Annotated[list[Annotated[list[BuildStepPart],
                        Field(min_length=1, max_length=MAX_STEP_PARTS)]] | None,
                        Field(min_length=1, max_length=MAX_STEPS)] = None,
                   submodel: Mount | None = None) -> dict[str, object]:
        """Add parts. The normal way to build: check, then commit with dry_run=false.

        Give parts (one step) or steps (up to 8 steps of 16 parts, each its own
        revision; accepted steps are kept and failed_step says where it
        stopped). Every part has ref, part_id, color and where it goes:
        on: {"ref":"core" or "instance_id":..., "stud":[column,row]} seats it on
        that stud, counted to the right and forward from the rear-left stud.
        "under":true hangs it below, counted over the underside sockets.
        "own_stud" picks which of the new part's own seats goes there.
        facing: forward|back|left|right turns its front (a slope's low side).
        Side studs, clips, bars, pins and holes: on={"ref":..., "connector":"c3"}
        with ids from inspect_model(include_connectors=true) or
        preview_part(show_connectors=true); angle_deg turns about it (0 is
        upright; omitted tries the quarter turns), own_connector picks the new
        part's own, offset_ldu slides along it. seat reports what was used.
        Otherwise position_frame_ldu [right,up,forward] or raw position_ldu,
        with quarter_turns_frame, quarter_turns or rotation_ldraw. anchor_id or
        anchor_ref requires contact with that part. The first part of an empty
        model needs no position.

        repeat={"count":4} (or 2) also adds copies turned about the vertical
        axis, named ref~2 and so on; refs limits which rows. For a symmetric
        model write one side only:
        repeat={"count":4,"refs":["slope"]}.

        submodel instead mounts a whole draft from create_submodel:
        {"submodel_id":..., "submodel_revision":n, "on":{"instance_id":...,
        "own_instance_id": the draft part that goes there, then connector (with
        angle_deg) or stud (with own_stud, under, facing)}}.

        A refused step lists up to eight failing rows with what blocks them and
        a free pose nearby; free_if_raised says how many plates up a colliding part
        is free (connected=false means it would hang in the air). compact=false adds contacts and rotations.
        loose=true puts a part at an explicit position without having to touch
        anything, such as a rack in its channel; collisions are still refused and
        it may later be moved or slid free of contact. Use it only on purpose: it
        is not checked to be supported. slides={axis_ldraw,min_ldu,max_ldu} also
        declares the part as a slider (see set_mechanism).
        bend_deg=[x,y] mounts a universal joint (61903, 3712c01, 575c01) bent, at
        most 45 degrees between its shafts: x about the cross arm the first
        fork holds, then y about the other. find_placements then offers the
        output axle at that angle.
        compression_ldu mounts a shock absorber already pushed together, when
        what holds its eyes is closer than its full length.
        A gear, worm or rack row has meshes_with: the parts its teeth engage, as
        ref or instance_id. An empty list means it drives nothing.
        A part the stock lacks is replaced by the same part under another number
        or mould, reported as substituted_part: tell the user.
        """
        result = engine.build_step(model_id, expected_revision, parts, dry_run=dry_run, repeat=repeat,
                                   steps=steps, submodel=submodel, owner=owner())
        if compact:
            for step in (result, *result.get('steps', ())):
                if step.get('parts'):
                    step['parts'] = [compact_part(row) for row in step['parts']]
        return result
