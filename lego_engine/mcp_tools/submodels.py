"""MCP tools: Creating and mounting submodels."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..connector_requirements import SubmodelConnectorRequirements
from ..engine import PlacementFilter, PositionLDU, RotationLDraw
from ..model_frame import FrameFilter


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta)
    def create_submodel(model_id: str, expected_revision: int, name: str | None = None) -> dict[str, object]:
        """Create a separate draft with the parent model's remaining stock.

        Build it with ordinary seed_part/find_placements/add_part calls using
        the returned model ID and its own revision. Stock is a snapshot, not
        reserved: the parent inventory is checked again when mounting.
        This does not change the parent revision. Drafts remain independent.
        """
        return engine.create_submodel(model_id, expected_revision, name, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def find_submodel_placements(model_id: str, expected_revision: int, submodel_id: str,
                                 submodel_revision: int, anchor_id: str,
                                 source_anchor_id: str | None = None,
                                 limit: Annotated[int, Field(ge=1,le=16)] = 8,
                                 position_ldu: PositionLDU | None = None,
                                 position_tolerance_ldu: float = 0.001,
                                 bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                                 quarter_turns: list[int] | None = None,
                                 rotation_ldraw: RotationLDraw | None = None,
                                 position_frame_ldu: PositionLDU | None = None,
                                 bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                                 quarter_turns_frame: list[int] | None = None,
                                 connector_requirements: SubmodelConnectorRequirements | None = None
                                 ) -> dict[str, object]:
        """Search where a whole built draft (1-32 parts) can be mounted on a parent part.

        anchor_id is a parent instance, source_anchor_id optionally the draft part
        that must touch it. Position and rotation filters apply to the draft's origin.
        connector_requirements name draft and parent connectors that must be used.
        Mount with add_submodel; compare with preview_placements. An incomplete search
        does not show that none exists.
        """
        placement_filter = PlacementFilter(position_ldu, position_tolerance_ldu,
                                            bounds_ldu, quarter_turns, rotation_ldraw)
        frame_filter = None
        if any(v is not None for v in (position_frame_ldu, bounds_frame_ldu, quarter_turns_frame)):
            frame_filter = FrameFilter(position_frame_ldu, bounds_frame_ldu, quarter_turns_frame, position_tolerance_ldu)
        return engine.find_submodel_placements(model_id, expected_revision, submodel_id,
            submodel_revision, anchor_id, source_anchor_id=source_anchor_id,
            placement_filter=placement_filter, frame_filter=frame_filter, limit=limit, owner=owner(),
            connector_requirements=connector_requirements)

    @server.tool(structured_output=True, meta=tool_meta)
    def add_submodel(model_id: str, expected_revision: int, placement_id: str) -> dict[str, object]:
        """Mount a rigid copy of the validated draft in one parent revision.

        Both revisions and inventory are rechecked. All parts retain individual
        instance IDs. Nested groups retain their hierarchy with new group IDs.
        inspect_model reports parent_submodel_id for nested groups; group
        instance_ids include all descendants. MPD preserves their build order.
        The source draft remains unchanged. Undo removes the entire attachment.
        """
        return engine.add_submodel(model_id, expected_revision, placement_id, owner=owner())
