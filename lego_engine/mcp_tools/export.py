"""MCP tools: MPD export."""
from typing import Annotated

from pydantic import Field

from .common import require_view_revision


def download_url(origin, model_id, revision, *, historical=False):
    """The portal address of exactly this revision's MPD file."""
    path = (f'/models/{model_id}/revisions/{revision}/download' if historical
            else f'/models/{model_id}/download?revision={revision}')
    return origin + path


def model_url(origin, model_id, revision, *, historical=False):
    """The portal page of the model, or of the saved revision that was asked for."""
    return f'{origin}/models/{model_id}' + (f'/revisions/{revision}' if historical else '')


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta)
    def export_model(model_id: str, expected_revision: int | None = None,
                     historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None,
                     include_mpd: bool = True) -> dict[str, object]:
        """Return MPD contents, build steps, BOM and hash.
        Provide exactly one of expected_revision (current) or historical_revision
        (saved snapshot). Historical export uses the installed LDraw catalog.
        download_url, when the web portal is on, is where the signed-in user
        downloads this exact file; give it to them instead of retyping mpd, and
        set include_mpd=false to leave the file text out. model_url is the model's
        page there, with its 3D view: give it to the user too.
        """
        revision = require_view_revision(expected_revision, historical_revision)
        result = engine.export_model(model_id, revision, owner=owner(), historical=historical_revision is not None)
        if historical_revision is not None:
            result.update(filename=f'model-rev-{revision}.mpd', historical_revision=revision)
        if context.public_origin is not None:
            result['download_url'] = download_url(context.public_origin, model_id, revision,
                                                  historical=historical_revision is not None)
            result['model_url'] = model_url(context.public_origin, model_id, revision,
                                            historical=historical_revision is not None)
        if not include_mpd:
            del result['mpd']
        return result
