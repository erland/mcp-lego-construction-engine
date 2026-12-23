"""MCP tools: Catalog and set coverage analysis."""
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from ..coverage_portal import MAX_INPUT_ROWS, PAGE_SIZE
from ..coverage_mcp import start_analysis, get_analysis
from ..part_identity import InventoryReference


def register(context):
    server = context.server
    owner = context.owner
    tool_meta = context.tool_meta
    coverage_jobs = context.coverage_jobs

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def start_coverage_analysis(
        scope: Literal['set', 'inventory', 'catalog'],
        set_number: str | None = None,
        inventory: Annotated[list[InventoryReference], Field(min_length=1, max_length=MAX_INPUT_ROWS)] | None = None,
        include_spares: bool = False,
        expectations: dict[str, dict[str, str | list[str]]] | None = None,
    ) -> dict[str, object]:
        """Start a read-only background Coverage analysis without creating a model.

        Set scope uses the local Rebrickable CSV snapshot (no API calls).
        Inventory scope takes explicit source/id/quantity rows; catalog scope
        analyzes canonical LDraw parts. Expectations are optional independent
        evidence keyed by canonical LDraw ID: {connections: [...], source: "..."}.
        Poll get_coverage_analysis using analysis_id. Busy means another analysis
        is running; retry later. Limits are shared with the web portal.
        """
        return start_analysis(coverage_jobs, owner() or 'local', scope, set_number,
                              [row.model_dump() for row in inventory] if inventory is not None else None,
                              include_spares, expectations)

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def get_coverage_analysis(
        analysis_id: Annotated[str, Field(min_length=1, max_length=80)],
        view: Literal['summary', 'categories', 'parts', 'gaps'] = 'summary',
        status: Literal['connections_detected', 'approximate_mold', 'partial', 'no_supported_connections',
                        'unsupported_category', 'unresolved_geometry', 'missing_ldraw_reference',
                        'unknown_identity', 'ambiguous_identity'] | None = None,
        category: Annotated[str, Field(max_length=250)] | None = None,
        offset: Annotated[int, Field(strict=True, ge=0)] = 0,
        limit: Annotated[int, Field(strict=True, ge=1, le=PAGE_SIZE)] = 25,
        support: Literal['all', 'gaps', 'likely_supported', 'approximate', 'partial', 'unsupported', 'unknown'] | None = None,
    ) -> dict[str, object]:
        """Poll your own Coverage job or retrieve compact, paginated results.

        Summary gives preliminary support percentages, grouped part/physical counts,
        top gap categories and a small gap preview. Gaps returns only parts
        requiring investigation; parts returns all unless filtered by support.
        Categories returns LDraw and (for sets) Rebrickable category counts.
        Parts returns individual source inventory rows, exact IDs, canonical
        IDs if resolved, status and connection evidence. Filter parts or gaps by support group, raw status
        and exact prefixed category from categories view (e.g. LDraw: Plate).
        Advance using next_offset until null; page size may be reduced by the
        byte limit. Full evidence is available through portal JSON export or CLI.
        Not_found also covers expired reports or IDs belonging to another user.
        Detected connections are not proof of complete mechanical support.
        """
        return get_analysis(coverage_jobs, owner() or 'local', analysis_id, view,
                            status, category, offset, limit, support)
