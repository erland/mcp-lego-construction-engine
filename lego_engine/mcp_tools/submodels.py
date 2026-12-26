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
        """Search rigid placements of an entire built draft (1–32 parts).

        model_id and anchor_id identify the parent model and mounted part;
        submodel_id and submodel_revision identify the independent draft.
        Optional source_anchor_id restricts contact to a specific draft part.
        Position/rotation filters apply to the draft's local origin transformed
        into parent LDraw coordinates, not to an individual piece. Semantic
        frame filters use the parent model reference frame. All rigid
        poses are checked for parent collision, internal/external contacts and
        remaining inventory, including nested groups. Incomplete searches do
        not prove there is no placement. Preview with preview_placements.

        connector_requirements chooses exactly which connections must be made:
        source_instance_id is a draft part, target_instance_id a parent part,
        and the connector IDs and profile versions come from
        inspect_model(include_connectors=true) on each of the two models.
        source_connector_id (with source_profile_version) is optional. All
        requirements must hold in the same pose, and contact with anchor_id is
        still required. Approximate parts can be named; their connectors come
        from the reference geometry and the result says it is approximate.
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
