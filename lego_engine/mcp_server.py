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
        'Normal work: create_model (with color_inventory from resolve_inventory(set_number=...) for a known set), set_model_frame, then build with build_step. '
        'build_step places parts by on={ref or instance_id, stud:[column,row]} (under=true to hang below) with facing, so no coordinates are needed; check with the default dry_run, then dry_run=false. steps takes several layers at once, repeat={count:4} writes one side of a symmetric model. '
        'Before adding detail use list_free_studs (direction=down for undersides); after each section use measure_model_profile against the intended widths and preview_model. '
        'Choose parts with list_parts, preview_part or preview_catalog_parts; preview_part(images=false) gives the cells and side studs of a part. preview_changes(parts=...) pictures a step before committing it. '
        'Sideways studs, clips, bars and pins: on={ref, connector}. Only when on cannot express a position: find_placements or find_construction_options, then add_part. diagnose_placement explains a refused pose. '
        'Fixing: transform_parts, replace_parts, undo. Joints: swing_parts, set_joint_angle; set_mechanism first marks what stands still and what slides. Groups: create_submodel, then build_step(submodel=...) with on; or find_submodel_placements, add_part, transform_parts, detach_submodel. History: list_model_revisions, historical_revision, copy_model_revision, restore_model_revision. Coverage: start_coverage_analysis, get_coverage_analysis. '
        'Always pass the latest revision. With a finite inventory never switch to unlimited; report omitted and approximate parts. complete=false means a search limit, not that nothing fits. position_ldu is raw LDraw; position_frame_ldu is [right,up,forward]. '
        'Preview tools return JSON metadata followed by PNG image items (type=image); claim visual verification only after seeing them.'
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

