"""MCP tools: Reading model and submodel state."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import PositionLDU
from .common import require_view_revision


PIECE_FIELDS = ('instance_id', 'part_id', 'color', 'position_ldu', 'position_frame_ldu', 'quarter_turns',
                'quarter_turns_frame', 'submodel_id', 'joint_angle_deg', 'compression_ldu', 'bend_deg', 'meshes_with', 'loose', 'geometry_approximate', 'connectors',
                'connector_profile_version', 'connector_metadata')


def compact_piece(row):
    """A mounted piece without contacts, checks and, where turns say it, the matrix."""
    kept = {k: row[k] for k in PIECE_FIELDS if row.get(k) is not None}
    if row.get('quarter_turns') is None:
        kept['rotation_ldraw'] = row['rotation_ldraw']
    return kept


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def inspect_model(model_id: str, include_geometry: bool = False, expected_revision: int | None = None,
                      instance_ids: Annotated[list[str], Field(min_length=1,max_length=64)] | None = None,
                      bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                      limit: Annotated[int,Field(ge=1,le=128)] | None = None,
                      offset: Annotated[int,Field(ge=0)] = 0,
                      include_connectors: bool = False,
                      historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None,
                      submodel_id: str | None = None,
                      compact: bool = False, include_references: bool = False
                      ) -> dict[str, object]:
        """Read the model: pieces, inventory and, when asked, geometry and connectors.

        Filter by instance_ids or bounds_ldu and page with limit/offset.
        compact=true keeps each piece's ID, part, colour and pose. Approximate parts
        are flagged geometry_approximate; include_references=true adds the evidence.
        include_connectors gives versioned connector addresses, hole_number and what
        occupies them. historical_revision reads a saved state.
        meshes_with on a gear, worm, rack or differential case lists the parts its
        teeth engage; an empty list means it drives nothing.

        submodel_id instead returns one mounted group with its nested groups: parent
        instance IDs, poses, BOM and source. It takes exactly one of
        expected_revision or historical_revision and no other filter.
        """
        if submodel_id is not None:
            if include_geometry or include_connectors or instance_ids or bounds_ldu or limit or offset:
                raise ValueError('submodel_id takes no other filter')
            require_view_revision(expected_revision, historical_revision)
            result = engine.mounted_submodel_view(model_id, submodel_id, owner=owner(),
                                                  expected_revision=expected_revision,
                                                  historical_revision=historical_revision)
            if historical_revision is not None:
                result['historical_revision'] = historical_revision
            return result
        result = engine.inspect_model(model_id, include_geometry=include_geometry, owner=owner(),
                                      expected_revision=expected_revision,instance_ids=instance_ids,
                                      bounds_ldu=bounds_ldu,limit=limit,offset=offset,include_connectors=include_connectors,
                                      historical_revision=historical_revision)
        if historical_revision is not None:
            result['historical_revision'] = historical_revision
        if not include_references:
            for row in (*result.get('pieces', ()), *result.get('inventory', ())):
                row.pop('mechanical_reference', None)
        if compact:
            result['pieces'] = [compact_piece(row) for row in result['pieces']]
        return result

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def compare_model_revisions(model_id: str,
                                from_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)],
                                to_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)]
                                ) -> dict[str, object]:
        """What changed between two saved revisions, without reading the whole model.

        Use after the user has edited in the web portal: from_revision is the last
        one you saw, to_revision the current one. Returns added and removed pieces,
        and for changed pieces the old and new part, color, position, rotation,
        joint angle or submodel plus contacts gained or lost. A contact is listed on
        the later-mounted of its two parts. Lists hold at most 128
        rows and counts gives the totals. Read only; requires PostgreSQL.
        """
        return engine.compare_model_revisions(model_id, from_revision, to_revision, owner=owner())
