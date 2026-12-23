"""MCP tools for local stdio or authenticated Streamable HTTP."""
import argparse
import json
import struct
from os import environ
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.utilities.types import Image
from mcp.types import ImageContent, TextContent, ToolAnnotations
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .auth import CALLBACK, SCOPE, START, Config, GoogleOAuth, OAuthRequestPolicy
from .engine import Engine, PlacementFilter, PositionLDU, RotationLDraw
from .placement_validation import SearchPositionLDU, PositionPreference
from .connector_requirements import ConnectorRequirements
from .ldraw_install import install
from .mechanics import Mechanics
from .inventory import ColorInventoryEntry
from .placement_intent import AnchorIntent, TopRegion
from .postgres import PostgresModels
from .oauth_store import PostgresOAuthStore
from .web import Portal
from .web_build import ManualBuilder
from .rebrickable_catalog import CatalogRefresh
from .coverage_portal import CoverageJobs, MAX_INPUT_ROWS, PAGE_SIZE
from .coverage_mcp import start_analysis, get_analysis
from .thumbnail import PreviewView, ThumbnailCache, comparison_sheet
from .visual_feedback import VisualSelection, select_scene, render_scene, reference_preview_notice
from .preview import mesh_bounds, PreviewUnavailable
from .diagnostic_preview import render_diagnosis
from .part_preview import part_comparison, catalog_comparison
from .part_identity import InventoryReference, MAX_IMPORT_ROWS, resolve_inventory as resolve_inventory_rows
from .model_frame import Axis, FrameFilter, ModelFrame
from .relative_constraints import PlacementPreferences, RelativeConstraints
from .part_transform import PartReplacement, PartTransform, SubmodelTransform, MAX_CHANGES
from .build_steps import BuildStepPart, MAX_STEP_PARTS
from .construction_options import PartSelection, PlacementSelection, ConstructionSearchBudget
from .construction_space import ConstructionSpace, VolumeName
from .step_search import StepPart, StepSearchBudget, MAX_SEARCH_STEP_PARTS


ModelView = Literal['isometric','opposite','top','bottom','positive_x','negative_x','positive_z','negative_z',
                    'front','back','right','left','above','below']
InventoryQuantity = Annotated[int, Field(strict=True, ge=0)]


def preview_response(info, images=()) -> list[TextContent | ImageContent]:
    """Emit standard MCP content blocks, with an explicit server-side image count."""
    blocks = [Image(data=data, format='png').to_image_content() for data in images]
    metadata = {**info, 'image_count':len(blocks),
                'image_mime_type':'image/png' if blocks else None}
    return [TextContent(type='text', text=json.dumps(metadata)), *blocks]


def server_for(engine: Engine, oauth: GoogleOAuth | None = None, catalog_refresh=None) -> FastMCP:
    thumbnails = ThumbnailCache()
    catalog_refresh = catalog_refresh if catalog_refresh is not None else CatalogRefresh()
    coverage_jobs = CoverageJobs(engine.mechanics.root, catalog_refresh.database)
    settings = {}
    tool_meta = None
    if oauth is not None:
        settings = {
            'auth': oauth.config.settings(),
            'auth_server_provider': oauth,
            'stateless_http': True,
            'json_response': True,
            'transport_security': TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[urlsplit(oauth.config.origin).netloc],
                allowed_origins=[oauth.config.origin, *sorted({
                    f'{uri.scheme}://{uri.netloc}' for uri in map(urlsplit, oauth.config.redirects)
                })],
            ),
        }
        tool_meta = {'securitySchemes': [{'type': 'oauth2', 'scopes': [SCOPE]}]}

    server = FastMCP('LEGO Construction Engine', instructions=(
        'Build with create_model, list_parts, seed_part, find_placements and add_part. Use find_construction_options when the part is not known; it searches available part/color and checked placement together. Use find_build_steps for up to eight mixed exact and searched parts with earlier anchor_ref, then preview_build_steps and commit the selected exact parts using build_step. Use build_step for up to 16 known exact poses in order, first dry_run=true, then dry_run=false to commit all in one revision. '
        'For a known physical inventory use color_inventory rows with part_id, explicit LDraw color and quantity; list_parts can filter color. For a known set call resolve_inventory(set_number=...). Both approximation and partial inventory are enabled by default. When ready_to_create=true, use the returned color_inventory directly even if complete=false; report omitted_rows and approximate references and continue building with finite stock. Never silently change to unlimited inventory. Set both flags false for strict all-exact resolution. Keep returned rebrickable: IDs for placement and stock; create_model defaults to accepting validated approximations for finite color_inventory. Printed approximations omit the original decoration in preview and export. Use preview_catalog_parts for a numbered visual catalog page. '
        'Use the most recent revision for every placement and undo. Use list_model_revisions and explicit historical_revision for read-only inspection, preview and export of saved states; copy_model_revision branches safely and restore_model_revision creates a new revision. list_models(include_roles=true) distinguishes drafts and mounted sources. Use inspect_mounted_submodel and preview_model(submodel_id=...) show the actual mounted group in its parent revision, not the source draft. Create separate drafts with create_submodel, build them with normal part tools, search rigid placements with find_submodel_placements and mount with add_submodel. Use transform_submodel to move or rotate a mounted group about its combined geometry centre; on failed pure rotation replay suggested_transform or compare suggested_alternatives via preview_submodel_transform. Explicit snap allows one bounded translation of the entire group, never individual parts. Use detach_submodel to remove a group safely. '
        'Define semantic directions once with set_model_frame; use set_construction_space for model-wide envelope, reserved volumes, and named construction_region targets.  prefer position_frame_ldu [right, up, forward] and semantic preview views. position_ldu is raw LDraw, not frame coordinates. '
        'Do not guess mounting height from part bounds or studs: use null for uncertain coordinate axes (e.g. position_ldu=[0,null,-80]); use preferred_position_ldu or preferred_position_frame_ldu for estimated coordinates. Both also work in placement for find_construction_options and find_build_steps. If an exact search returns suggestions, retry a suggested pose before mounting. Use preferences for soft orientation/centering/region and constraints only for requirements. If complete=false, narrow the search rather than concluding that no placement exists; anchor_id is a mounted instance_id. '
        'For mirrored parts use find_symmetric_placements and add_placement_pair. Use preview_model(selection=...) for highlighted instances, hidden visual geometry and focus; preview_transforms validates corrections before rendering. Use diagnose_placement to explain an exact pose including rejected positions; nearby suggestions must be searched again before mounting. Use preview_placement_diagnosis for visual evidence of rejected exact poses and nearby verified alternatives. '
        'All preview tools return a JSON metadata text item followed by actual PNG image items, not structuredContent. Inspect the returned image items by type=image (standard MCP content; a client wrapper may expose them as content_items). image_count is the number emitted by the server, not proof the client saw them. If image_count is positive but you see no image, inspect the client image items and retry one view before reporting visual inspection unavailable. Do not claim visual verification from metadata alone. '
        'Use preview_part to understand a part’s orientation, preview_placements to compare plausible candidates before mounting, then preview_model to visually check the assembly. '
        'Use transform_parts to correct parts: rotations default to the local geometry bounding-box centre (not LDraw origin); do not add a compensating shift just because the origin moves. A failed pure rotation can suggest nearby exact transforms on all three frame axes; replay suggested_transform or compare suggested_alternatives via preview_transforms, without guessing. Explicit snap={axes:[right,up,forward]} permits automatic bounded adjustment; use axes:[up] for height-only. Dry-run and preview_model to verify. '
        'Use replace_parts for atomic part or color replacements at unchanged poses, including parts supporting other parts. '
        'Use side_studs_only in find_placements to search for sideways stud connections. '
        'For catalog or set coverage, start_coverage_analysis and poll get_coverage_analysis; use view=gaps for prioritized missing/uncertain support and view=parts for all rows; likely support is not complete support. '
        'The engine also supports upright studs, straight axles, Technic pins, City wheels, clips, blind 3.2 mm bar sockets and click hinges.'
    ), **settings)
    if oauth is not None:
        server.custom_route(START, methods=['GET'])(oauth.start)
        portal = Portal(engine, oauth, thumbnails, catalog_refresh=catalog_refresh, coverage_jobs=coverage_jobs)
        server.custom_route(CALLBACK, methods=['GET'])(portal.callback)
        server.custom_route('/', methods=['GET'])(portal.home)
        server.custom_route('/login', methods=['GET'])(portal.login)
        server.custom_route('/logout', methods=['POST'])(portal.logout)
        server.custom_route('/coverage', methods=['GET'])(portal.coverage)
        server.custom_route('/coverage', methods=['POST'])(portal.start_coverage)
        server.custom_route('/coverage/{job_id}', methods=['GET'])(portal.coverage_result)
        server.custom_route('/coverage/{job_id}/{format}', methods=['GET'])(portal.coverage_export)
        server.custom_route('/catalog', methods=['GET'])(portal.catalog)
        server.custom_route('/catalog/refresh', methods=['POST'])(portal.refresh_catalog)
        server.custom_route('/models/{model_id}', methods=['GET'])(portal.detail)
        server.custom_route('/models/{model_id}/download', methods=['GET'])(portal.download)
        server.custom_route('/models/{model_id}/history', methods=['GET'])(portal.history)
        server.custom_route('/models/{model_id}/submodels/{group_id}', methods=['GET'])(portal.mounted_group)
        server.custom_route('/models/{model_id}/submodels/{group_id}/preview', methods=['GET'])(portal.mounted_group_preview)
        server.custom_route('/models/{model_id}/revisions/{revision}/submodels/{group_id}', methods=['GET'])(portal.mounted_group)
        server.custom_route('/models/{model_id}/revisions/{revision}/submodels/{group_id}/preview', methods=['GET'])(portal.mounted_group_preview)
        server.custom_route('/models/{model_id}/revisions/{revision}', methods=['GET'])(portal.detail)
        server.custom_route('/models/{model_id}/revisions/{revision}/preview', methods=['GET'])(portal.preview_mesh)
        server.custom_route('/models/{model_id}/revisions/{revision}/download', methods=['GET'])(portal.download)
        server.custom_route('/models/{model_id}/revisions/{revision}/restore', methods=['GET'])(portal.confirm_restore)
        server.custom_route('/models/{model_id}/revisions/{revision}/{revision_action}', methods=['POST'])(portal.change_revision)
        server.custom_route('/models/{model_id}/thumbnail', methods=['GET'])(portal.thumbnail)
        server.custom_route('/models/{model_id}/preview', methods=['GET'])(portal.preview_mesh)
        server.custom_route('/static/viewer.js', methods=['GET'])(portal.viewer_script)
        server.custom_route('/models/{model_id}/delete', methods=['GET'])(portal.confirm_delete)
        builder = ManualBuilder(portal)
        server.custom_route('/static/builder.js', methods=['GET'])(builder.script)
        server.custom_route('/models/{model_id}/build', methods=['GET'])(builder.builder)
        server.custom_route('/models/{model_id}/build/state', methods=['GET'])(builder.state)
        server.custom_route('/models/{model_id}/build/parts', methods=['GET'])(builder.parts)
        server.custom_route('/models/{model_id}/build/geometry', methods=['GET'])(builder.geometry)
        server.custom_route('/models/{model_id}/build/{operation}', methods=['POST'])(builder.change)
        server.custom_route('/models/{model_id}/{action}', methods=['POST'])(portal.change_model)

    def owner():
        if oauth is None:
            return None
        token = get_access_token()
        if token is None or token.resource != oauth.config.resource or not token.subject:
            raise ValueError('Authentication required')
        return token.subject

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
                                 quarter_turns_frame: list[int] | None = None) -> dict[str, object]:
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
        """
        placement_filter = PlacementFilter(position_ldu, position_tolerance_ldu,
                                            bounds_ldu, quarter_turns, rotation_ldraw)
        frame_filter = None
        if any(v is not None for v in (position_frame_ldu, bounds_frame_ldu, quarter_turns_frame)):
            frame_filter = FrameFilter(position_frame_ldu, bounds_frame_ldu, quarter_turns_frame, position_tolerance_ldu)
        return engine.find_submodel_placements(model_id, expected_revision, submodel_id,
            submodel_revision, anchor_id, source_anchor_id=source_anchor_id,
            placement_filter=placement_filter, frame_filter=frame_filter, limit=limit, owner=owner())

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

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def build_step(model_id: str, expected_revision: int,
                   parts: Annotated[list[BuildStepPart], Field(min_length=1, max_length=MAX_STEP_PARTS)],
                   dry_run: bool = True) -> dict[str, object]:
        """Validate an ordered group of exact poses, then optionally commit atomically.

        Each part has a unique ref, part_id, color and either raw position_ldu
        or semantic position_frame_ldu. Choose raw rotation_ldraw, raw
        quarter_turns or quarter_turns_frame; default raw identity. anchor_id
        refers to a mounted instance; anchor_ref refers to an earlier part in
        this same step. A first seed must be at raw origin and identity.
        Optional construction_region requires full bounds inside a named region.
        No searching or snapping occurs. All later parts require verified
        contact and collision checks, and aggregate inventory must suffice.
        dry_run=true (default) does not modify the model or create IDs usable
        for later placement. dry_run=false revalidates and commits only if the
        entire group passes. Returns local refs, poses, contacts and committed
        instance IDs, or the failing ref and reason. Undo removes the step.
        """
        return engine.build_step(model_id, expected_revision, parts, dry_run=dry_run, owner=owner())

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

    @server.tool(structured_output=True, meta=tool_meta)
    def seed_part(model_id: str, expected_revision: int, part_id: str, color: int = 16, include_change_summary: bool = False) -> dict[str, object]:
        """Place the first part at the model origin; include_change_summary returns actual IDs, poses and contacts."""
        return engine.seed_part(model_id, expected_revision, part_id, color, owner=owner(), include_change_summary=include_change_summary)

    @server.tool(structured_output=True, meta=tool_meta)
    def find_placements(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                        anchor_id: str | None = None, limit: int = 20,
                        side_studs_only: bool = False,
                        position_ldu: SearchPositionLDU | None = None,
                        position_tolerance_ldu: float = 0.001,
                        bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                        quarter_turns: list[int] | None = None,
                        rotation_ldraw: RotationLDraw | None = None,
                        anchor_top_region: TopRegion | None = None,
                        anchor_quarter_turns: list[int] | None = None,
                        position_frame_ldu: SearchPositionLDU | None = None,
                        bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                        quarter_turns_frame: list[int] | None = None,
                        constraints: RelativeConstraints | None = None,
                        preferences: PlacementPreferences | None = None,
                        construction_region: VolumeName | None = None,
                        preferred_position_ldu: SearchPositionLDU | None = None,
                        preferred_position_frame_ldu: SearchPositionLDU | None = None,
                        suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 24,
                        connector_requirements: ConnectorRequirements | None = None,
                        diagnostic_limit: Annotated[int, Field(strict=True, ge=0, le=6)] = 0) -> dict[str, object]:
        """Find checked placements; prefer model-frame coordinates after set_model_frame.

        anchor_id must be a mounted instance_id (not a catalog part_id) and requires
        contact with it. Filter the new part origin by raw LDraw position_ldu (tolerance per axis) or inclusive bounds_ldu
        [min_xyz, max_xyz]. Limit orientation by quarter_turns about Y (0–3)
        or the nine rotation_ldraw values returned for a placement. All filters
        combine. Upright stud contacts work in both build orders: a moving underside
        can meet an existing top stud, or a moving top stud can meet an existing
        underside. Ordinary proposals rank before underside insertion when otherwise
        unconstrained; use position or preferred position to target a lower part.
        side_studs_only requires a horizontal stud contact.
        connector_requirements: 1–16 explicitly versioned mounted target connectors,
        optionally each paired with an explicitly versioned source connector. ALL
        must be verified by the final-pose validator, not merely geometrically near.
        Read addresses via inspect_model(include_connectors=true) and preview_part(show_connectors=true).
        Without anchor_id, proposals are generated at the required target instances.
        The returned placement_id binds the requirements; add_part rechecks them.
        With anchor_id, anchor_top_region selects a flush edge, corner, or
        center in the upright anchor's local X/Z frame. Edge results prefer
        centered alignment along the edge. anchor_quarter_turns limits the
        orientation relative to the anchor. inspect_model can show local bounds.
        With set_model_frame, position_frame_ldu and bounds_frame_ldu constrain the
        origin in [right, up, forward] LDU; quarter_turns_frame uses rotations
        relative to the frame-aligned LDraw orientation. They combine with all other filters.
        constraints adds hard geometric conditions in that frame: orientation longitudinal
        (longer along forward) or transverse (longer along right), and up to eight
        relations to existing reference_id instances (not necessarily contact anchors).
        On axis right/up/forward, moving_feature minus reference_feature must equal
        offset_ldu within tolerance_ldu; features are origin/min/max/center of the
        transformed full LDraw bounds. E.g. moving min minus reference max = 80
        gives four studs of projected clearance in the positive axis direction.

        preferences is optional soft ranking in the defined model frame: orientation
        (longitudinal/transverse), centered (near right=0), then region
        (front/back/left/right, toward that direction). Uses transformed full bounds
        centers and extents; smaller preference_rank is better. These never exclude
        a geometrically valid pose. The best ranked eligible proposals are checked
        first, up to 256 mechanical checks and 16384 enumerated proposals with
        preferences. All hard filters and mechanical checks remain mandatory.
        Global construction space is enforced automatically. construction_region
        optionally requires the entire part bounds inside a named target.
        Null axes in position_ldu or position_frame_ldu are unconstrained: let
        the engine find mounting height, e.g. [0,null,-80]. Specify at least
        one axis. preferred_position_ldu or preferred_position_frame_ldu ranks
        by distance on supplied axes without excluding valid poses. Use these
        for estimated coordinates rather than hard filters.
        A completed empty exact-origin search may return advisory suggestions
        within suggestion_radius_ldu (default 24, 0 disables). Only the origin
        filter is relaxed; all other hard constraints remain. Suggestions lack
        placement IDs; search the suggested exact pose again before mounting.
        diagnostic_limit (0–6, default 0) adds bounded rejected-pose examples,
        filter deviations, profile status and next actions, without changing
        candidates, counters or normal search budgets. Examples have no placement ID.
        Search reports checked, filtered_by and truncation_reasons. complete=false
        means a budget or result limit was reached; zero results in an incomplete
        search do not prove that no valid pose exists. Narrow the region or anchor.
        """
        placement_filter = None
        if any(value is not None for value in (position_ldu, bounds_ldu, quarter_turns, rotation_ldraw)):
            placement_filter = PlacementFilter(position_ldu, position_tolerance_ldu, bounds_ldu,
                                               quarter_turns, rotation_ldraw)
        anchor_intent = None
        if anchor_top_region is not None or anchor_quarter_turns is not None:
            turns = tuple(anchor_quarter_turns) if anchor_quarter_turns is not None else None
            anchor_intent = AnchorIntent(anchor_top_region, turns)
        frame_filter = None
        if any(value is not None for value in (position_frame_ldu, bounds_frame_ldu, quarter_turns_frame)):
            frame_filter = FrameFilter(position_frame_ldu, bounds_frame_ldu, quarter_turns_frame, position_tolerance_ldu)
        target = None
        if preferred_position_ldu is not None or preferred_position_frame_ldu is not None:
            target = PositionPreference(preferred_position_ldu, preferred_position_frame_ldu)
        return engine.find_placements(model_id, expected_revision, part_id, color, anchor_id, limit,
                                      side_studs_only=side_studs_only, placement_filter=placement_filter,
                                      anchor_intent=anchor_intent, frame_filter=frame_filter, constraints=constraints,
                                      preferences=preferences, construction_region=construction_region, owner=owner(),
                                      position_preference=target, suggestion_radius_ldu=suggestion_radius_ldu,
                                      connector_requirements=connector_requirements, diagnostic_limit=diagnostic_limit)

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False))
    def find_construction_options(model_id: str, expected_revision: int, part: PartSelection,
                                  placement: PlacementSelection | None = None,
                                  limit: Annotated[int, Field(strict=True, ge=1, le=16)] = 8,
                                  budget: ConstructionSearchBudget | None = None) -> dict[str, object]:
        """Find a suitable available part AND a verified mounting pose in one call.

        part filters: exact part_id or query; category, physical LDraw color,
        required_connections, local min/max LDU size, minimum_quantity.
        Finite color stock yields its actual part/color rows. Otherwise specify
        color or use inherited color 16. Unlimited catalog requires a narrowed
        part_id/query/category. placement accepts the same hard anchor, raw
        and frame filters, constraints and soft preferences as find_placements,
        including null position axes and preferred_position_ldu/preferred_position_frame_ldu.
        A shared bounded budget covers catalog rows, part/color rows, yielded
        proposals and mechanical checks, not a full budget per part.
        complete=false means search/result limits; no candidates then does not
        prove no valid placement. Narrow filters or increase the bounded budget.
        All returned placement_ids work with add_part and preview_placements
        at the specified revision. Nothing is mounted or consumed by search.
        """
        return engine.find_construction_options(model_id, expected_revision, part, placement,
                                                limit=limit, budget=budget, owner=owner())

    def diagnosis_options(position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
                          bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame,
                          anchor_top_region, anchor_quarter_turns, constraints, suggestion_radius_ldu,
                          construction_region, connector_requirements, diagnostic_blocker_budget):
        raw_filter = PlacementFilter(bounds_ldu=bounds_ldu,quarter_turns=quarter_turns) if (
            bounds_ldu is not None or quarter_turns is not None) else None
        frame_filter = FrameFilter(bounds=bounds_frame_ldu,turns=quarter_turns_frame) if (
            bounds_frame_ldu is not None or quarter_turns_frame is not None) else None
        anchor_intent = AnchorIntent(anchor_top_region,tuple(anchor_quarter_turns) if anchor_quarter_turns is not None else None) if (
            anchor_top_region is not None or anchor_quarter_turns is not None) else None
        return dict(position_ldu=position_ldu, position_frame_ldu=position_frame_ldu,
                    rotation_ldraw=rotation_ldraw, anchor_id=anchor_id, side_studs_only=side_studs_only,
                    placement_filter=raw_filter, frame_filter=frame_filter, anchor_intent=anchor_intent,
                    constraints=constraints, suggestion_radius_ldu=suggestion_radius_ldu,
                    construction_region=construction_region, connector_requirements=connector_requirements,
                    diagnostic_blocker_budget=diagnostic_blocker_budget)

    @server.tool(structured_output=True, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def diagnose_placement(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                           position_ldu: PositionLDU | None = None,
                           position_frame_ldu: PositionLDU | None = None,
                           rotation_ldraw: RotationLDraw = (1,0,0,0,1,0,0,0,1),
                           anchor_id: str | None = None, side_studs_only: bool = False,
                           bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           quarter_turns: list[int] | None = None,
                           quarter_turns_frame: list[int] | None = None,
                           anchor_top_region: TopRegion | None = None,
                           anchor_quarter_turns: list[int] | None = None,
                           constraints: RelativeConstraints | None = None,
                           suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 0,
                           construction_region: VolumeName | None = None,
                           connector_requirements: ConnectorRequirements | None = None,
                           diagnostic_blocker_budget: Annotated[int, Field(strict=True, ge=0, le=32)] = 0
                           ) -> dict[str, object]:
        """Explain a specific pose using the same validator as placement/commit.

        Provide exactly one raw LDraw position [x,y,z] or model-frame position
        [right,up,forward]. rotation_ldraw is an explicit proper rigid matrix
        in LDraw coordinates, not relative to the frame. Optional bounds, turns,
        anchor intent, constraints and connector_requirements are hard conditions (as in find_placements).
        Checks report matched instance/connector pairs, raw collision evidence
        and any accepted refinement, unknown geometry or no free contact.
        Collision scanning stops at the first blocker by default. Set
        diagnostic_blocker_budget (0–32) to inspect that many additional nearby
        instances after the first blocker, and include filter deviations and
        exact correction vectors. Evidence lists remain capped.
        An optional radius (0–80 LDU) searches nearby verified poses under
        the same hard filters and bounded search budget; at most 3 suggestions,
        no placement IDs. Search the suggested pose again before mounting.
        This call does not mutate parts, revision, inventory or candidate IDs.
        """
        return engine.diagnose_placement(model_id, expected_revision, part_id, color, owner=owner(),
                                         **diagnosis_options(
            position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
            bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame, anchor_top_region,
            anchor_quarter_turns, constraints, suggestion_radius_ldu, construction_region,
            connector_requirements, diagnostic_blocker_budget))

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_placement_diagnosis(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                           position_ldu: PositionLDU | None = None,
                           position_frame_ldu: PositionLDU | None = None,
                           rotation_ldraw: RotationLDraw = (1,0,0,0,1,0,0,0,1),
                           anchor_id: str | None = None, side_studs_only: bool = False,
                           bounds_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           bounds_frame_ldu: tuple[PositionLDU, PositionLDU] | None = None,
                           quarter_turns: list[int] | None = None,
                           quarter_turns_frame: list[int] | None = None,
                           anchor_top_region: TopRegion | None = None,
                           anchor_quarter_turns: list[int] | None = None,
                           constraints: RelativeConstraints | None = None,
                           suggestion_radius_ldu: Annotated[float, Field(ge=0, le=80, allow_inf_nan=False)] = 24,
                           construction_region: VolumeName | None = None,
                           connector_requirements: ConnectorRequirements | None = None,
                           diagnostic_blocker_budget: Annotated[int, Field(strict=True, ge=0, le=32)] = 8,
                           views: Annotated[list[ModelView], Field(min_length=1, max_length=2)] | None = None,
                           max_alternatives: Annotated[int, Field(strict=True, ge=0, le=3)] = 2
                           ) -> list[TextContent | ImageContent]:
        """Visualize an exact requested pose (including rejection) and nearby verified suggestions.

        Same pose and hard filters as diagnose_placement. Default: 24 LDU nearby
        search, 8 extra collision checks, up to 2 suggestions. Up to two views,
        each a numbered contact sheet with shared camera and scale. The blue
        translucent x-ray candidate is not mounted. Red marks solid-overlap blockers;
        amber means approximate or unknown geometry, not exact solid collision.
        Numbered connector callouts link to evidence (occupancy is observational).
        Nothing changes on the model or in its candidate registry.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper.
        If rendering is unavailable, diagnosis remains and preview_error explains why.
        Suggestions must be searched again before mounting.
        """
        diagnosis, base, ldraw_id = engine.placement_diagnosis_snapshot(
            model_id, expected_revision, part_id, color, owner=owner(), **diagnosis_options(
            position_ldu, position_frame_ldu, rotation_ldraw, anchor_id, side_studs_only,
            bounds_ldu, bounds_frame_ldu, quarter_turns, quarter_turns_frame, anchor_top_region,
            anchor_quarter_turns, constraints, suggestion_radius_ldu, construction_region,
            connector_requirements, diagnostic_blocker_budget))
        requested = views or ['isometric']
        frame_data = base.get('reference_frame')
        resolved = [resolve_view(v, frame_data) for v in requested]
        if len(set(resolved)) != len(resolved):
            raise ValueError('Provide distinct resolved views')
        info = {'model_id':model_id, 'revision':expected_revision, 'diagnosis':diagnosis,
                'reference_frame':frame_data, 'visual_preview_only':True,
                **({'direction_legend':DIRECTION_LEGEND} if frame_data else {})}
        try:
            with thumbnails.lock:
                visual, images = render_diagnosis(engine, base, diagnosis, ldraw_id, resolved,
                                                  max_alternatives=max_alternatives)
        except PreviewUnavailable as exc:
            return preview_response({**info, 'preview_available':False, 'preview_error':str(exc), 'images':[]})
        return preview_response({**info, **visual, 'preview_available':True,
                                 'images':[{'view':v, 'ldraw_view':r, 'image_number':i+1,
                                            'width':struct.unpack_from('>I',images[r],16)[0],
                                            'height':struct.unpack_from('>I',images[r],20)[0]}
                                           for i,(v,r) in enumerate(zip(requested,resolved))]}, images.values())

    @server.tool(structured_output=True, meta=tool_meta)
    def find_symmetric_placements(model_id: str, expected_revision: int, part_id: str, anchor_id: str,
                                  mirror_axis: Literal['x', 'z'] | None = None,
                                  anchor_end: Literal['min', 'max'] | None = None,
                                  negative_quarter_turns: list[int] | None = None,
                                  color: int = 16, limit: int = 8,
                                  positive_anchor_id: str | None = None,
                                  mirror_plane_frame: Literal['right', 'forward'] | None = None,
                                  negative_constraints: RelativeConstraints | None = None) -> dict[str, object]:
        """Find a same-part pair mirrored across an explicit plane.

        By default mirror_axis x (or z) selects the anchor-local X=0 or Z=0
        plane and both parts connect to anchor_id. Alternatively set
        mirror_plane_frame to right (right=0) or forward (forward=0), using
        set_model_frame first. anchor_id is the negative-side contact anchor;
        positive_anchor_id is the positive-side anchor (defaults to anchor_id).
        Do not combine mirror_axis with mirror_plane_frame. anchor_end ranks
        toward min/max along the other horizontal axis (semantic axis in frame
        mode). negative_quarter_turns limits the negative-side rotation relative
        to the anchor or frame-aligned LDraw orientation, respectively.
        negative_constraints (frame mode only) applies the same hard geometric
        relations as find_placements to the negative-side candidate before
        reflection. Both seats are checked together; search is read-only.
        """
        return engine.find_symmetric_placements(
            model_id, expected_revision, part_id, anchor_id, mirror_axis=mirror_axis,
            anchor_end=anchor_end, negative_quarter_turns=negative_quarter_turns,
            color=color, limit=limit, positive_anchor_id=positive_anchor_id,
            mirror_plane_frame=mirror_plane_frame, negative_constraints=negative_constraints, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def add_placement_pair(model_id: str, expected_revision: int, pair_id: str, include_change_summary: bool = False) -> dict[str, object]:
        """Apply both placements from a symmetric pair at the expected revision; include_change_summary returns actual IDs, poses and contacts."""
        return engine.add_placement_pair(model_id, expected_revision, pair_id, owner=owner(), include_change_summary=include_change_summary)

    @server.tool(structured_output=True, meta=tool_meta)
    def add_part(model_id: str, expected_revision: int, placement_id: str, include_change_summary: bool = False) -> dict[str, object]:
        """Apply one returned placement ID at the expected revision, rechecking bound connector requirements. include_change_summary returns actual IDs, poses and contacts."""
        return engine.add_part(model_id, expected_revision, placement_id, owner=owner(), include_change_summary=include_change_summary)

    @server.tool(structured_output=True, meta=tool_meta)
    def set_joint_angle(model_id: str, expected_revision: int, instance_id: str,
                        angle_deg: Annotated[float, Field(ge=-360, le=360)],
                        fixed_side: Literal['auto', 'first', 'second'] = 'auto',
                        dry_run: bool = False) -> dict[str, object]:
        """Turn a jointed two-part assembly, such as hinge plate 73983 or a turntable.

        Only joints with an upright (LDraw Y) axis are supported: swivel hinges
        and turntables, not tilting hinges (for separate hinge, clip and bar or
        turntable parts use swing_parts). Other joints on the same axis turn
        along with it, so a wall on several hinges moves as one. angle_deg is the absolute angle of
        the second half from the part's source pose (0 = as first placed),
        positive about LDraw +Y. Parts mounted on the moving half are carried
        with it. fixed_side keeps one half still; auto keeps the half holding
        the earliest built neighbour. A blocked angle, a part bridging both
        halves, or any resulting collision rejects the whole change. Use
        dry_run first; undo reverts it. Attach further parts with
        find_placements and anchor_id as usual: studs follow the joint angle.
        On a turned half leave quarter_turns unset, since it is world aligned.
        """
        return engine.set_joint_angle(model_id, expected_revision, instance_id, angle_deg,
                                      fixed_side=fixed_side, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def swing_parts(model_id: str, expected_revision: int, instance_id: str,
                    on_instance_id: str,
                    rotate_deg: Annotated[float, Field(ge=-360, le=360)],
                    dry_run: bool = False,
                    axis_ldraw: Annotated[list[float], Field(min_length=3, max_length=3)] | None = None
                    ) -> dict[str, object]:
        """Turn parts about the joint between two touching parts.

        Works for bars in clips, click hinges, swivel and tilt hinges,
        turntables, ball joints and a part held by one stud. A ball joint turns
        about any line, so give axis_ldraw (a direction through the ball) for
        it; omit it for every other joint. instance_id is the part at the
        joint that moves; on_instance_id is the part it touches that stays.
        Everything mounted on the moving part follows, including further hinges
        and one-piece joints on the same axis. rotate_deg is relative to the current pose, positive
        about the returned axis_ldraw through pivot_ldu. Click hinges accept
        only their tooth angles (usually steps of 22.5). joint_locked means the
        two parts do not turn on one line, joint_bridged that something else
        holds the sides together, and any collision rejects the whole change.
        The movement path itself is not checked. Use dry_run first; undo
        reverts it. For a one-piece hinge such as 73983 use set_joint_angle.
        """
        return engine.swing_parts(model_id, expected_revision, instance_id, on_instance_id,
                                  rotate_deg, axis_ldraw=axis_ldraw, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def transform_parts(model_id: str, expected_revision: int,
                        changes: Annotated[list[PartTransform], Field(min_length=1, max_length=MAX_CHANGES)],
                        dry_run: bool = False) -> dict[str, object]:
        """Correct selected existing instances together without changing part IDs or stock.

        Set the model frame first. Each change can rotate by signed quarter turns
        about one axis: rotate_x_deg (frame right), rotate_y_deg (frame down),
        rotate_z_deg (frame back). Default pivot is the centre of local geometry
        bounds (so an off-centre LDraw origin may move while the part stays centred); supply
        pivot_local_ldu [x,y,z] in the part's original LDraw-local coordinates,
        e.g. a connector centre from preview_part(show_connectors=true), or
        [0,0,0] for the old origin-based rotation.
        The pivot is fixed during rotation; returned changes report previous
        and final pivot_position_ldu separately from the LDraw origin.
        Then translate_frame_ldu [right, up,
        forward] or translate_studs
        {right, left, forward, backward} (20 LDU per horizontal stud).
        Exact by default; set snap={"axes":["up"]} on a change for connector-aware
        rotation with height adjustment. Other axes (right, forward) require
        explicit permission. max_distance_ldu defaults to 20 (maximum 80).
        Snap can shift the pivot by the permitted correction but never changes orientation.
        Exact requests never silently move;
        a failed pure rotation searches all three frame axes within 20 LDU
        and may return suggested_transform or suggested_alternatives (exact
        replayable changes including resolved pivot); suggestion_search reports
        search completeness. Compare alternatives using preview_transforms.
        Snap returns resolved_changes; equally ranked alternatives require a
        new explicit exact request. Search limits never commit partial results.
        All final poses must pass the existing validator in original build order;
        other parts never move automatically. dry_run validates without committing.
        Invalid final geometry returns valid=false with a diagnostic; success
        commits one revision, invalidates candidates and can be undone as a unit.
        """
        return engine.transform_parts(model_id, expected_revision, changes, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def transform_submodel(model_id: str, expected_revision: int, submodel_id: str,
                           transform: SubmodelTransform, dry_run: bool = False) -> dict[str, object]:
        """Move/rotate every member (including descendants) of a mounted group rigidly.

        Use the mounted submodel_id from add_submodel/inspect_model, not the
        draft model ID. Set the parent model frame first. Quarter-turn
        rotations use frame axes; translate_frame_ldu [right,up,forward]
        or translate_studs uses the same conventions as transform_parts.
        Default pivot is the combined local geometry bounds centre, including
        nested members. Set pivot_instance_id to explicitly use a member's
        origin; pivot_local_ldu selects a point in that member's coordinates
        (first member if not specified). The pivot positions before/after are
        returned for rotations.
        Failed pure rotations suggest exact whole-group corrections within
        20 LDU on all frame axes (suggested_transform or suggested_alternatives;
        suggestion_search reports completeness). Preview each exact suggestion
        using preview_submodel_transform. Set snap={"axes":["right","up","forward"]}
        to allow automatic nearest validated group translation (default axes
        [up], max_distance_ldu=20, max 80). Snap never changes orientation;
        resolved_transform is an exact replay at the same revision. Tied
        alternatives or incomplete search never commit. All internal contacts,
        collisions and dependent later pieces must validate. No other part moves.
        dry_run leaves revision unchanged. Undo reverses the whole correction.
        """
        return engine.transform_submodel(model_id, expected_revision, submodel_id, transform,
                                         dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def detach_submodel(model_id: str, expected_revision: int, submodel_id: str,
                        dry_run: bool = False) -> dict[str, object]:
        """Remove a mounted group and its descendants atomically, releasing physical stock.

        Reject if any remaining piece or submodel loses its required contact.
        Does not detach/move dependent parts automatically or modify the
        original draft. No new draft is created. dry_run validates without
        modification; undo restores the entire removed group in place.
        """
        return engine.detach_submodel(model_id, expected_revision, submodel_id,
                                      dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def replace_parts(model_id: str, expected_revision: int,
                      changes: Annotated[list[PartReplacement], Field(min_length=1, max_length=MAX_CHANGES)],
                      dry_run: bool = False) -> dict[str, object]:
        """Replace one or more mounted parts or colors without dismantling.

        Each change selects an instance_id and supplies part_id, color or both.
        Omitted values remain unchanged. Preserve all instance IDs, exact poses
        and build order; no frame is required. Validate final stock, allowed
        parts and mechanical connections (including later mounted parts).
        An invalid batch never commits. dry_run validates without modification;
        a successful changed batch commits one revision and can be undone.
        A different part requiring a different pose is not automatically moved.
        """
        return engine.replace_parts(model_id, expected_revision, changes, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def undo(model_id: str, expected_revision: int) -> dict[str, object]:
        """Undo the latest transform, replacement or submodel edit as a unit; otherwise remove the last mounted part or group."""
        return engine.undo(model_id, expected_revision, owner=owner())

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
        with at most 16 instances per page.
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

    def require_view_revision(expected_revision, historical_revision):
        if (expected_revision is None) == (historical_revision is None):
            raise ValueError('Provide exactly one of expected_revision or historical_revision')
        return historical_revision if historical_revision is not None else expected_revision

    DIRECTION_LEGEND = {'R':'right (red)', 'U':'up (green)', 'F':'forward (blue)'}

    def resolve_view(view, frame):
        if view in ('front','back','left','right','above','below'):
            if frame is None:
                raise ValueError('Set the model reference frame before using semantic views')
            return ModelFrame(**frame).view(view)
        return view

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_model(model_id: str, expected_revision: int | None = None,
                      view: ModelView = 'isometric',
                      views: Annotated[list[ModelView], Field(min_length=1,max_length=2)] | None = None,
                      selection: VisualSelection | None = None,
                      historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None,
                      submodel_id: str | None = None) -> list[TextContent | ImageContent]:
        """Return a real PNG image of the specified model revision for visual inspection.

        The image is a lightweight preview of actual LDraw geometry, not a physical
        validation or high-quality render. Choose isometric, opposite, top, bottom,
        or an axis view (positive_x, negative_x, positive_z, negative_z) according
        to LDraw coordinates, or front/back/right/left/above/below with a reference
        frame. A defined frame adds a projected R/U/F direction legend. The image is normally 640x400, or smaller for complex
        geometry. Hidden parts may require another view or inspect_model. Does not
        mutate the model or use a paid rendering service. Supply views for up to
        two images. selection can highlight up to 16 selected/recent instances with
        numbered x-ray labels, hide up to 64 instances visually, select whole parts
        intersecting focus_bounds_ldu, and show numbered, versioned connector addresses on highlighted parts.
        Provide exactly one of expected_revision (current) or historical_revision
        (saved snapshot). submodel_id isolates a mounted group including nested
        groups from that parent revision, not the independent source model.
        Connector observations still use the full parent assembly.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        revision = require_view_revision(expected_revision, historical_revision)
        subject = owner()
        snapshot = engine.inspect_model(model_id, owner=subject, expected_revision=expected_revision,
                                        historical_revision=historical_revision)
        frame_data = snapshot.get('reference_frame')
        scope_ids = None
        scope_meta = {'historical_revision':historical_revision} if historical_revision is not None else {}
        if submodel_id is not None:
            group = next((g for g in snapshot.get('submodels',[]) if g['submodel_id']==submodel_id), None)
            if group is None:
                raise ValueError('Unknown mounted submodel')
            scope_ids = set(group['instance_ids'])
            scope_meta['mounted_submodel'] = group
        if views is not None or selection is not None or scope_meta:
            requested = views or [view]
            resolved_views = [resolve_view(v,frame_data) for v in requested]
            if len(set(resolved_views)) != len(resolved_views):
                raise ValueError('Provide distinct resolved views')
            with thumbnails.lock:
                scene = select_scene(engine,snapshot,scope_ids=scope_ids,**(selection or VisualSelection()).options())
                images = render_scene(scene,resolved_views,frame_data)
            info = {'model_id':model_id,'revision':revision,'visual_preview_only':True,
                    'reference_frame':frame_data,**scene[1],**scope_meta,
                    **({'direction_legend':DIRECTION_LEGEND} if frame_data else {}),
                    'images':[{'view':v,'ldraw_view':r,'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved_views))]}
            return preview_response(info, images.values())
        resolved = resolve_view(view, frame_data)
        data = thumbnails.get(engine, model_id, expected_revision, subject, resolved, detailed=True, model_directions=True)
        width, height = struct.unpack_from('>2I', data, 16)
        info = {'model_id': model_id, 'revision': expected_revision, 'view': view,
                'width': width, 'height': height, 'visual_preview_only': True,
                'reference_frame':frame_data, 'ldraw_view':resolved,
                **reference_preview_notice(snapshot['pieces']),
                **({'direction_legend':DIRECTION_LEGEND} if frame_data else {})}
        return preview_response(info, [data])

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_placements(model_id: str, expected_revision: int,
                           placement_ids: Annotated[list[str], Field(min_length=1, max_length=4)],
                           views: Annotated[list[ModelView], Field(min_length=1, max_length=2)] | None = None,
                           highlight_new_parts: bool = True,
                           dim_existing_parts: bool = True,
                           selection: VisualSelection | None = None) -> list[TextContent | ImageContent]:
        """Compare up to four previously validated single, pair or submodel placement IDs before mounting.

        Each ID is a separate alternative applied to the same current model revision.
        Return one numbered PNG contact sheet per requested view (default isometric,
        at most two). Tiles share camera, scale and crop; their numbers match metadata.
        New geometry is highlighted pink and existing geometry muted gray by default;
        disable either option to see original colours. Use add_part or add_placement_pair
        or add_submodel with the selected ID after inspection. No model or revision is changed.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        base, alternatives = engine.placement_preview_snapshot(
            model_id, expected_revision, placement_ids, owner=owner())
        requested = views or ['isometric']
        frame_data = base.get('reference_frame')
        resolved = [resolve_view(view, frame_data) for view in requested]
        if selection is None:
            images, frame = thumbnails.compare(engine, base, alternatives, resolved,
                                               highlight_new_parts=highlight_new_parts,
                                               dim_existing_parts=dim_existing_parts)
        else:
            if len(set(resolved)) != len(resolved):
                raise ValueError('Provide distinct resolved views')
            with thumbnails.lock:
                scenes = [select_scene(engine,base,**selection.options(),dim=dim_existing_parts,
                        new_pieces=[{**p,'_highlight':highlight_new_parts} for p in a['pieces']]) for a in alternatives]
                frame = mesh_bounds([scene[0] for scene in scenes])
                rendered = [render_scene(scene,resolved,frame_data,shared=frame,comparison=True) for scene in scenes]
                images = {v:comparison_sheet([r[v] for r in rendered]) for v in resolved}
            for a,scene in zip(alternatives,scenes):
                a['visual_selection'] = scene[1]
        columns = min(2, len(alternatives))
        info = {'model_id': model_id, 'revision': expected_revision,
                'highlight_new_parts': highlight_new_parts, 'dim_existing_parts': dim_existing_parts,
                'visual_preview_only': True, 'shared_frame_scene_bounds': list(frame),
                'reference_frame':frame_data, **({'direction_legend':DIRECTION_LEGEND} if frame_data else {}),
                'candidates': [{'number': i+1, 'row': i//columns+1, 'column': i%columns+1,
                                **candidate} for i, candidate in enumerate(alternatives)],
                'images': [{'view': requested[i], 'ldraw_view':view, 'image_number': i+1,
                            'width': struct.unpack_from('>I', data, 16)[0],
                            'height': struct.unpack_from('>I', data, 20)[0]}
                           for i, (view, data) in enumerate(images.items())]}
        return preview_response(info, images.values())

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_transforms(model_id: str, expected_revision: int,
                           alternatives: Annotated[list[Annotated[list[PartTransform],Field(min_length=1,max_length=MAX_CHANGES)]],
                                                   Field(min_length=1,max_length=4)],
                           views: Annotated[list[ModelView],Field(min_length=1,max_length=2)] | None = None
                           ) -> list[TextContent | ImageContent]:
        """Compare up to four independent dry-run transform requests. Only validated
        final poses are rendered; invalid/ambiguous alternatives retain diagnostics.
        Images share framing and labels use the original alternative number. Changed
        instances are highlighted; no revision, inventory or candidate is changed.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        base, results = engine.transform_preview_snapshot(model_id,expected_revision,alternatives,owner=owner())
        reference = base['reference_frame']
        requested = views or ['isometric']
        resolved = [resolve_view(v,reference) for v in requested]
        if len(set(resolved)) != len(resolved):
            raise ValueError('Provide distinct resolved views')
        valid = [(i+1,result,snapshot) for i,(result,snapshot) in enumerate(results) if snapshot is not None]
        info = {'model_id':model_id,'revision':expected_revision,'visual_preview_only':True,
                'alternatives':[{'number':i+1,**result,'rendered':snapshot is not None}
                                for i,(result,snapshot) in enumerate(results)],'images':[]}
        images = {}
        if valid:
            with thumbnails.lock:
                scenes = [select_scene(engine,snapshot,highlight_ids=[r['instance_id'] for r in result['changes']])
                          for _,result,snapshot in valid]
                frame = mesh_bounds([s[0] for s in scenes])
                rendered = [render_scene(s,resolved,reference,shared=frame,comparison=True) for s in scenes]
                images = {v:comparison_sheet([r[v] for r in rendered],labels=[n for n,_,_ in valid]) for v in resolved}
            for (n,_,_),scene in zip(valid,scenes):
                info['alternatives'][n-1]['visual_selection'] = scene[1]
            info['images'] = [{'view':v,'ldraw_view':r,'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved))]
        return preview_response(info, images.values())

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_submodel_transform(model_id: str, expected_revision: int, submodel_id: str,
                                   transform: SubmodelTransform,
                                   views: Annotated[list[ModelView], Field(min_length=1,max_length=2)] | None = None
                                   ) -> list[TextContent | ImageContent]:
        """Preview a validated rigid group correction with the whole group highlighted.

        Invalid transforms return diagnostics without an image; no changes
        are committed. For rejected rotations inspect result.suggested_transform
        or result.suggested_alternatives and preview a selected exact request.
        For successful snap replay result.resolved_transform or submit the
        same transform at the same revision.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        result,snapshot = engine.submodel_transform_preview_snapshot(
            model_id,expected_revision,submodel_id,transform,owner=owner())
        info = {'model_id':model_id,'revision':expected_revision,'visual_preview_only':True,
                'result':result,'images':[]}
        images = {}
        if snapshot is not None:
            reference = snapshot['reference_frame']
            requested = views or ['isometric']
            resolved = [resolve_view(v,reference) for v in requested]
            if len(set(resolved)) != len(resolved):
                raise ValueError('Provide distinct resolved views')
            group = set(result['instance_ids'])
            base = {**snapshot,'pieces':[p for p in snapshot['pieces'] if p['instance_id'] not in group]}
            members = [p for p in snapshot['pieces'] if p['instance_id'] in group]
            with thumbnails.lock:
                scene = select_scene(engine,base,new_pieces=members,dim=True)
                images = render_scene(scene,resolved,reference)
            info['images'] = [{'view':v,'ldraw_view':r,'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved))]
        return preview_response(info, images.values())

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_part(part_id: str, color: int = 16,
                     quarter_turns: Annotated[list[Annotated[int, Field(strict=True, ge=0, le=3)]],
                                              Field(min_length=1, max_length=4)] | None = None,
                     views: Annotated[list[PreviewView], Field(min_length=1, max_length=2)] | None = None,
                     show_connectors: bool = False,
                     rotations_ldraw: Annotated[list[RotationLDraw],Field(min_length=1,max_length=4)] | None = None,
                     model_id: str | None = None
                     ) -> list[TextContent | ImageContent]:
        """Inspect one catalog part at its origin, without changing any model.

        Compare up to four Y-axis rotations (default 0, 1, 2, 3), labelled by
        actual quarter_turns used by find_placements. Alternatively provide up to four
        rotations_ldraw matrices (numbered 1–4), including horizontal rotations. Each sheet shows one view
        with shared scale, real LDraw colours and a rotated local +X/+Y/+Z triad
        (red/green/blue). Optional numbered cyan markers show known versioned connector addresses as
        an x-ray overlay, not visible-only geometry. No model or inventory needed
        for exact catalog IDs. Supply model_id for a model-scoped approximate
        Rebrickable part; the image and connectors describe its reference.
        Missing connector metadata is reported, not inferred; this does not prove
        physical fit. Use preview_placements to inspect a specific candidate.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
        subject = owner()
        geometry_id, evidence = part_id, {}
        if model_id is not None:
            with engine.lock:
                model = engine._model(model_id, owner=subject)
                geometry_id = engine._geometry_id(model, part_id)
                evidence = engine._reference_fields(model, part_id)
        if rotations_ldraw is not None and quarter_turns is not None:
            raise ValueError('Choose quarter_turns or rotations_ldraw, not both')
        with thumbnails.lock:
            info, images = part_comparison(engine, geometry_id, color,
                                           quarter_turns or [0,1,2,3], views or ['isometric'],
                                           show_connectors=show_connectors, rotations=rotations_ldraw)
        if evidence:
            info.update(evidence, part_id=part_id, description=evidence['mechanical_reference']['source_name'])
        info['images'] = [{'view':view, 'image_number':i+1, 'width':struct.unpack_from('>I',data,16)[0],
                           'height':struct.unpack_from('>I',data,20)[0]}
                          for i,(view,data) in enumerate(images.items())]
        return preview_response(info, images.values())

    @server.tool(structured_output=True, meta=tool_meta)
    def export_model(model_id: str, expected_revision: int | None = None,
                     historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None
                     ) -> dict[str, object]:
        """Return MPD contents, build steps, BOM and hash.
        Provide exactly one of expected_revision (current) or historical_revision
        (saved snapshot). Historical export uses the installed LDraw catalog.
        """
        revision = require_view_revision(expected_revision, historical_revision)
        result = engine.export_model(model_id, revision, owner=owner(), historical=historical_revision is not None)
        if historical_revision is not None:
            result.update(filename=f'model-rev-{revision}.mpd', historical_revision=revision)
        return result

    return server


def http_app(engine: Engine, oauth: GoogleOAuth, catalog_refresh=None):
    app = server_for(engine, oauth, catalog_refresh).streamable_http_app()

    app.add_middleware(OAuthRequestPolicy, resource=oauth.config.resource)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(oauth.config.origin).hostname])
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ldraw', required=True, type=Path)
    parser.add_argument('--install-ldraw', action='store_true',
                        help='Install the pinned LDraw library under --ldraw if needed')
    parser.add_argument('--cache', type=Path, default=Path('.cache/construction-engine'))
    parser.add_argument('--transport', choices=('stdio', 'http'), default='stdio')
    parser.add_argument('--require-postgres', action='store_true',
                        help='Refuse to start without configured PostgreSQL')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    try:
        storage = PostgresModels.from_env()
        if args.require_postgres and storage is None:
            raise ValueError('PostgreSQL configuration is required')
        oauth = (GoogleOAuth(Config.from_env(), args.cache / 'oauth',
                             postgres=PostgresOAuthStore(storage) if storage is not None else None)
                 if args.transport == 'http' else None)
    except ValueError as error:
        parser.error(str(error))
    ldraw = args.ldraw
    if args.install_ldraw:
        archive = environ.get('LEGO_LDRAW_ARCHIVE')
        try:
            ldraw = install(ldraw, Path(archive) if archive else None)
        except (OSError, ValueError) as error:
            parser.exit(1, f'LDraw installation failed: {error}\n')
    engine = Engine(Mechanics(ldraw, args.cache), storage=storage)
    if oauth is None:
        server_for(engine).run(transport='stdio')
    else:
        import uvicorn

        catalog_refresh = CatalogRefresh()
        if environ.get('REBRICKABLE_AUTO_INIT', '').casefold() == 'true':
            catalog_refresh.start(only_if_missing=True)
        uvicorn.run(http_app(engine, oauth, catalog_refresh), host=args.host, port=args.port,
                    access_log=False, proxy_headers=False)


if __name__ == '__main__':
    main()

