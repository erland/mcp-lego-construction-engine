"""MCP tools for local stdio or authenticated Streamable HTTP."""
import argparse
from os import environ
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .auth import SCOPE, Config, GoogleOAuth, OAuthRequestPolicy
from .engine import Engine
from .ldraw_install import install
from .mechanics import Mechanics
from .postgres import PostgresModels
from .oauth_store import PostgresOAuthStore
from .web import Portal
from .rebrickable_catalog import CatalogRefresh
from .coverage_portal import CoverageJobs
from .thumbnail import ThumbnailCache
from . import mcp_tools, web_routes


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
        'Build with create_model, list_parts, seed_part, find_placements and add_part. Use find_construction_options when the part is not known; it searches available part/color and checked placement together. Use find_build_steps for up to eight mixed exact and searched parts with earlier anchor_ref, then preview_build_steps and commit the selected exact parts using build_step. Use build_step for up to 16 known parts in order, first dry_run=true, then dry_run=false to commit all in one revision. Prefer on={ref or instance_id, stud:[column,row]} with facing over coordinates, and repeat={count:4} for symmetric detail; list_free_studs shows where to build and measure_model_profile compares width and depth per height with a target shape. '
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
        portal = Portal(engine, oauth, thumbnails, catalog_refresh=catalog_refresh, coverage_jobs=coverage_jobs)
        web_routes.register(server, oauth, portal)

    def owner():
        if oauth is None:
            return None
        token = get_access_token()
        if token is None or token.resource != oauth.config.resource or not token.subject:
            raise ValueError('Authentication required')
        return token.subject

    mcp_tools.register(mcp_tools.ToolContext(
        server, engine, owner, tool_meta, thumbnails, catalog_refresh, coverage_jobs,
        None if oauth is None else oauth.config.origin))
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

