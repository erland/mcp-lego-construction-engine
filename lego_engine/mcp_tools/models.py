"""MCP tools: Creating models, their frame and space, and their revisions."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import PositionLDU
from ..inventory import ColorInventoryEntry
from ..model_frame import Axis, ModelFrame
from ..construction_space import ConstructionSpace
from .common import InventoryQuantity


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    catalog_refresh = context.catalog_refresh

    @server.tool(structured_output=True, meta=tool_meta)
    def create_model(allowed_parts: list[str] | None = None,
                     inventory: dict[str, InventoryQuantity] | None = None,
                     name: str | None = None,
                     color_inventory: list[ColorInventoryEntry] | None = None,
                     allow_mold_references: bool | None = None) -> dict[str, object]:
        """Create a model with an optional allowlist and finite inventory.

        inventory maps exact supported part IDs to available quantities across
        all colors. When supplied, absent IDs have zero stock. allowed_parts
        can further restrict these IDs. Alternatively color_inventory is a list of
        {part_id, color, quantity} rows, using explicit physical LDraw color codes
        (not 16/24). Quantities are per canonical part/color; duplicate canonical
        entries (including aliases) are rejected. Missing combinations have zero
        stock. Do not mix the two inventory formats. Omit both for unlimited counts.
        Set name to identify the model in the web portal. Approximate references
        default to enabled for finite color_inventory (set false to require exact
        native IDs). Without color_inventory the default is unchanged. With allow_mold_references=true,
        missing rebrickable:<id> rows in color_inventory may use a unique server-
        validated direct mould, same-part design-family, corroborated legacy variant,
        colour-specific rigid assembly or undecorated direct print-parent geometry;
        physical ID and stock stay separate. Printed reference geometry
        omits the original decoration in preview and export.
        This is approximate geometry, not verified interchangeability.
        """
        return engine.create_model(allowed_parts, inventory=inventory, color_inventory=color_inventory,
                                   name=name, owner=owner(), allow_mold_references=allow_mold_references,
                                   catalog_database=catalog_refresh.database)

    @server.tool(structured_output=True, meta=tool_meta)
    def set_model_frame(model_id: str, expected_revision: int, forward: Axis, up: Axis,
                        right: Axis, origin_ldu: PositionLDU = (0,0,0)) -> dict[str, object]:
        """Define forward/up/right as signed LDraw axes, with right cross up = forward.

        Origin is an absolute LDraw position. The semantic coordinates are [right, up, forward]
        in LDU; the longitudinal vertical symmetry plane is right=0.
        Changing the frame never moves parts but increments revision and clears candidate IDs.
        An identical frame is a no-op. Clear construction space before changing
        the frame. No frame is assumed unless explicitly set.
        """
        return engine.set_model_frame(model_id, expected_revision, ModelFrame(forward, up, right, origin_ldu),
                                      owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def set_construction_space(model_id: str, expected_revision: int,
                               space: ConstructionSpace | None) -> dict[str, object]:
        """Replace the model's construction envelope, reserved volumes and named regions.

        Set the model frame first. All boxes use [min,max] in [right,up,forward]
        LDU. envelope keeps complete part bounds inside; reserved volumes keep
        all part bounds outside, including future edits and submodel mounts.
        Named regions are optional per-placement construction_region targets.
        Boundary contact is permitted; conservative AABB overlap is rejected,
        not an exact solid or motion-path test. Replacing the complete policy
        is atomic; if existing parts violate it, returns violations and changes
        nothing. Pass space=null to clear. Inspect_model returns active policy.
        A change increments revision and clears stale candidate IDs and edit undo.
        """
        return engine.set_construction_space(model_id,expected_revision,space,owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def list_models(limit: int = 32, offset: int = 0, include_roles: bool = False) -> list[dict[str, object]]:
        """List your models, including IDs, names (when set), revision and piece count.
        Opt in to include_roles for draft_origin (parent model and revision at draft
        creation) and mounted_source (referenced by any of your current mounted groups).
        A source is an independent model, not the current contents of a mounted group.
        """
        listing = engine.list_portal_models if include_roles else engine.list_models
        return listing(limit, offset, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def list_model_revisions(model_id: str, limit: Annotated[int, Field(strict=True,ge=1,le=64)] = 20,
                             before_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None
                             ) -> list[dict[str, object]]:
        """List saved revisions newest first (PostgreSQL required).
        Rows include revision, name, piece count, saved_at, current and backfilled.
        Pass the last returned revision as before_revision for the next page.
        Older states overwritten before history was enabled are not available.
        """
        return engine.list_model_revisions(model_id, limit=limit, before_revision=before_revision, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def copy_model_revision(model_id: str, source_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)]
                            ) -> dict[str, object]:
        """Create an independent model at revision 0 from a saved revision.
        All instance/group/build-step IDs are remapped; inventory and poses are copied.
        The source and its history are unchanged. PostgreSQL required.
        """
        return engine.copy_revision(model_id, source_revision, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                             idempotentHint=False, openWorldHint=False))
    def restore_model_revision(model_id: str, expected_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)],
                               source_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)]
                               ) -> dict[str, object]:
        """Restore an earlier saved state as the next revision of the same model.
        This replaces the current assembly, name, inventory, frame and constraints;
        all saved revisions including the replaced revision remain accessible.
        Preserves restored instance IDs but clears temporary candidates and undo.
        Not a new mechanical validation. Requires explicit current expected_revision,
        an earlier source_revision and PostgreSQL. Inspect before restoring.
        """
        return engine.restore_revision(model_id, expected_revision, source_revision, owner=owner())
