"""MCP tools: MPD export."""
from typing import Annotated

from pydantic import Field

from .common import require_view_revision


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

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
