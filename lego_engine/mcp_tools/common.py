"""The context tool modules register against, and what they share."""
import json
from dataclasses import dataclass
from typing import Annotated, Callable, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.utilities.types import Image
from mcp.types import ImageContent, TextContent
from app.connect import Pose
from pydantic import Field

from ..coverage_portal import CoverageJobs
from ..engine import Engine
from ..model_frame import ModelFrame
from ..placement_report import quarter_turns
from ..rebrickable_catalog import CatalogRefresh
from ..thumbnail import ThumbnailCache


ModelView = Literal['isometric','opposite','top','bottom','positive_x','negative_x','positive_z','negative_z',
                    'front','back','right','left','above','below']
InventoryQuantity = Annotated[int, Field(strict=True, ge=0)]


def preview_response(info, images=()) -> list[TextContent | ImageContent]:
    """Emit standard MCP content blocks, with an explicit server-side image count."""
    blocks = [Image(data=data, format='png').to_image_content() for data in images]
    metadata = {**info, 'image_count':len(blocks),
                'image_mime_type':'image/png' if blocks else None}
    return [TextContent(type='text', text=json.dumps(metadata)), *blocks]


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


@dataclass(frozen=True)
class ToolContext:
    server: FastMCP
    engine: Engine
    owner: Callable[[], str | None]   # the signed-in subject, None for local use
    tool_meta: dict | None
    thumbnails: ThumbnailCache
    catalog_refresh: CatalogRefresh
    coverage_jobs: CoverageJobs
    public_origin: str | None = None   # the web portal, when there is one


def compact_part(row):
    """One placed or proposed part without the rotation matrix, contacts and checks."""
    kept = {k: row[k] for k in ('ref', 'instance_id', 'placement_id', 'position_ldu', 'position_frame_ldu',
                                'quarter_turns', 'quarter_turns_frame', 'preference_rank',
                                'geometry_approximate', 'connector_requirements', 'meshes_with', 'loose', 'compression_ldu', 'bend_deg',
                                'substituted_part', 'seat') if row.get(k) is not None}
    # Keep the matrix where quarter turns cannot express the orientation.
    if row.get('quarter_turns') is None:
        turns = quarter_turns(Pose(rotation=tuple(row['rotation_ldraw'])))
        if turns is None:
            kept['rotation_ldraw'] = row['rotation_ldraw']
        else:
            kept['quarter_turns'] = turns
    return kept
