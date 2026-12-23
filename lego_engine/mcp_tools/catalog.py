"""MCP tools: Finding parts and resolving inventory."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..engine import PositionLDU
from ..thumbnail import PreviewView
from ..part_preview import catalog_comparison
from ..part_identity import InventoryReference, MAX_IMPORT_ROWS, resolve_inventory as resolve_inventory_rows
from .common import preview_response


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    thumbnails = context.thumbnails
    catalog_refresh = context.catalog_refresh

    @server.tool(structured_output=True, meta=tool_meta)
    def list_parts(model_id: str, query: str = '', category: str | None = None,
                   limit: int = 32, offset: int = 0,
                   required_connections: list[str] | None = None,
                   min_size_ldu: PositionLDU | None = None, max_size_ldu: PositionLDU | None = None,
                   allow_horizontal_rotation: bool = True,
                   minimum_quantity: Annotated[int, Field(strict=True, ge=1)] | None = None,
                   color: Annotated[int, Field(strict=True, ge=0)] | None = None) -> list[dict[str, object]]:
        """Search supported parts by ID, description, LDraw category and physical size.

        All filters combine before pagination. required_connections requires all
        named capabilities (e.g. top_stud, underside_stud_socket, side_stud or
        wheel_pin_bore, bar_socket). min/max_size_ldu constrain the full geometry extents
        [X, Y, Z], including studs (20 LDU per stud pitch); X/Z may swap unless
        allow_horizontal_rotation is false. Returned size_ldu is always local
        LDraw orientation. minimum_quantity excludes insufficient remaining
        inventory (omitted means include exhausted parts; unlimited stock passes).
        Color inventory returns one row per canonical part/color combination, with
        color, canonical_part_id, and quantity_remaining; color filters those
        rows. Minimum quantity applies per color, not across colors. Legacy
        inventory and unlimited models have no color availability information.
        Use category/query to narrow broad geometry searches. Results are not
        validated placements; use find_placements for that. Exact BrickLink/
        Rebrickable IDs resolve only when unique; ldraw_id is the export reference.
        """
        return engine.list_parts(model_id, query, category, limit, offset,
                                 required_connections=required_connections,
                                 min_size_ldu=min_size_ldu, max_size_ldu=max_size_ldu,
                                 allow_horizontal_rotation=allow_horizontal_rotation,
                                 minimum_quantity=minimum_quantity, color=color, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def resolve_inventory(rows: Annotated[list[InventoryReference],
                                         Field(min_length=1, max_length=MAX_IMPORT_ROWS)] | None = None,
                          allow_mold_references: bool = True,
                          set_number: str | None = None, include_spares: bool = False,
                          allow_partial_inventory: bool = True) -> dict[str, object]:
        """Resolve explicit LDraw, LEGO design/element, BrickLink or Rebrickable IDs.

        Provide either rows (source, id, quantity, optional LDraw color) or set_number.
        Set inventory uses the local catalog with exact quantities per color, including
        minifig parts and nested sets; include_spares defaults to false.
        Element IDs use the local Rebrickable CSV element/colour catalog, with
        the small curated mapping as fallback when no CSV row exists. Other
        sources require explicit LDraw color. Unmapped element colours are
        reported, never guessed. Unknown, ambiguous, unsupported,
        conflicting and duplicate combinations are reported individually. Do not
        guess a match. By default both allow_mold_references and allow_partial_inventory
        are true. Use ready_to_create (not complete) to decide whether color_inventory
        is usable. complete=false with partial_inventory=true means some parts are
        omitted; report omitted_rows and inventory_summary, then build with the
        finite accepted stock. Never switch to unlimited inventory. No usable
        stock or a changed catalog snapshot yields ready_to_create=false.
        For strict all-exact import set both flags false. With allow_mold_references=true, unknown Rebrickable IDs,
        CSV-backed element IDs and set rows can resolve as resolved_approximate
        through a direct CSV mould relation, a unique native geometry linked to the
        same Rebrickable part, a corroborated directly named native variant whose
        conflicting design hints are only old aliases/moves with explicit mould
        relations, uniquely supported obsolete colour-specific rigid assemblies, or
        a uniquely identified direct print parent. A plain lower-body assembly
        requires matching hip and leg colours; conflicts are reported as
        assembly_color_conflict. Printed
        approximations omit decoration in preview and export. Exact rows and
        unresolved conflicts not meeting these rules remain unchanged;
        use the returned allow_mold_references flag and color_inventory at creation.
        No model is created or modified.
        """
        owner()
        return resolve_inventory_rows(engine, rows, set_number=set_number, include_spares=include_spares,
                                      allow_mold_references=allow_mold_references,
                                      allow_partial_inventory=allow_partial_inventory,
                                      database=catalog_refresh.database)

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_catalog_parts(model_id: str, query: str = '', category: str | None = None,
                              color: Annotated[int, Field(strict=True, ge=0)] | None = None,
                              minimum_quantity: Annotated[int, Field(strict=True, ge=1)] | None = None,
                              limit: Annotated[int, Field(strict=True, ge=1, le=6)] = 6,
                              offset: Annotated[int, Field(strict=True, ge=0)] = 0,
                              view: PreviewView = 'isometric') -> list[TextContent | ImageContent]:
        """Return a numbered PNG catalog page with matching metadata from list_parts.

        Uses the model's allowed parts and inventory; color is the LDraw filter
        and preview color (neutral if omitted for legacy/unlimited inventory).
        Each tile has independent scale, not suitable for measuring relative size.
        At most six catalog results per page. No parts are mounted.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        rows = engine.list_parts(model_id, query, category, limit, offset,
                                 minimum_quantity=minimum_quantity, color=color, owner=owner())
        if not rows:
            return preview_response({'rows':[], 'offset':offset, 'view':view})
        with thumbnails.lock:
            entries, data = catalog_comparison(engine, rows, view=view, color=16 if color is None else color)
        info = {'rows':entries, 'offset':offset, 'view':view, 'independent_scale':True,
                'image_number':1, 'width':struct.unpack_from('>I',data,16)[0],
                'height':struct.unpack_from('>I',data,20)[0]}
        return preview_response(info, [data])
