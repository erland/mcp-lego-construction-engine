"""MCP tools: Finding parts and resolving inventory."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..engine import PositionLDU
from ..thumbnail import PreviewView
from ..part_preview import catalog_comparison
from ..inventory_csv import MAX_CSV_CHARS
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
        """Search supported parts by ID, description, category, size and connections.

        required_connections needs all named ones (e.g. top_stud,
        underside_stud_socket, side_stud, bar_socket). min/max_size_ldu are local
        [X,Y,Z] with studs, 20 LDU per stud; X/Z may swap unless
        allow_horizontal_rotation=false. With color_inventory there is one row per
        part and colour with quantity_remaining. Results are not placements.
        """
        rows = engine.list_parts(model_id, query, category, limit, offset,
                                 required_connections=required_connections,
                                 min_size_ldu=min_size_ldu, max_size_ldu=max_size_ldu,
                                 allow_horizontal_rotation=allow_horizontal_rotation,
                                 minimum_quantity=minimum_quantity, color=color, owner=owner())
        for row in rows:  # inspect_model(include_references=true) has the evidence.
            row.pop('mechanical_reference', None)
        return rows

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def resolve_inventory(rows: Annotated[list[InventoryReference],
                                         Field(min_length=1, max_length=MAX_IMPORT_ROWS)] | None = None,
                          allow_mold_references: bool = True,
                          set_number: str | None = None, include_spares: bool = False,
                          allow_partial_inventory: bool = True,
                          csv: Annotated[str, Field(min_length=1, max_length=MAX_CSV_CHARS)] | None = None,
                          include_rows: bool = True) -> dict[str, object]:
        """Turn a set number, a parts CSV or a list of part IDs into a color_inventory. Changes nothing.

        Give set_number; csv, the text of a Rebrickable parts list (Part,Color,Quantity
        with Rebrickable colour numbers, optional Is Spare; answers with csv_summary
        instead of rows); or rows (source, id, quantity, LDraw color; element IDs
        carry their own colour). include_spares defaults to false. Unknown or
        ambiguous rows are reported, never guessed. Approximate references and partial
        inventory are allowed by default: when ready_to_create=true, pass
        color_inventory and allow_mold_references to create_model, even if
        complete=false, and report omitted_rows. Set both flags false for exact only.
        Approximate printed parts lose their decoration. include_rows=false leaves
        out the per-row evidence; omitted_rows and color_inventory remain.
        """
        owner()
        result = resolve_inventory_rows(engine, rows, set_number=set_number, csv=csv,
                                      include_spares=include_spares,
                                      allow_mold_references=allow_mold_references,
                                      allow_partial_inventory=allow_partial_inventory,
                                      database=catalog_refresh.database)
        if not include_rows:
            result.pop('rows', None)
        return result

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
