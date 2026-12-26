"""MCP tools: Reading model and submodel state."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import PositionLDU
from .common import require_view_revision


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta)
    def inspect_model(model_id: str, include_geometry: bool = False, expected_revision: int | None = None,
                      instance_ids: Annotated[list[str], Field(min_length=1,max_length=64)] | None = None,
                      bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                      limit: Annotated[int,Field(ge=1,le=128)] | None = None,
                      offset: Annotated[int,Field(ge=0)] = 0,
                      include_connectors: bool = False,
                      historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None
                      ) -> dict[str, object]:
        """Inspect assembly/inventory. Optional instance or world bounds filter and bounded pagination.
        Bounds select whole instances intersecting the LDraw region; selection reports match count,
        unknown bounds and whether more rows remain. include_connectors returns versioned
        connector addresses and observed model mating (not placement validation), paginated
        with at most 16 instances per page. Holes also carry hole_number, counted
        along the part's holes, and occupied_by when something sits in them;
        see them in a picture with preview_model(selection={"number_holes_of": id}).
        historical_revision explicitly reads a saved, read-only snapshot instead of
        the current model (mutually exclusive with expected_revision).
        Unfiltered legacy response is unchanged.
        """
        result = engine.inspect_model(model_id, include_geometry=include_geometry, owner=owner(),
                                      expected_revision=expected_revision,instance_ids=instance_ids,
                                      bounds_ldu=bounds_ldu,limit=limit,offset=offset,include_connectors=include_connectors,
                                      historical_revision=historical_revision)
        if historical_revision is not None:
            result['historical_revision'] = historical_revision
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

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def inspect_mounted_submodel(model_id: str, submodel_id: str,
                                 expected_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None,
                                 historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None
                                 ) -> dict[str, object]:
        """Inspect a mounted group (including nested groups) in its parent model.
        Returns actual parent instance IDs, world poses, group BOM, nested groups
        and source provenance. The source draft is independent and may be deleted.
        Use the parent model ID and current parent revision to edit these pieces.
        Historical snapshots are read-only; pass exactly one revision parameter.
        """
        require_view_revision(expected_revision, historical_revision)
        result = engine.mounted_submodel_view(model_id, submodel_id, owner=owner(),
                                              expected_revision=expected_revision,
                                              historical_revision=historical_revision)
        if historical_revision is not None:
            result['historical_revision'] = historical_revision
        return result
