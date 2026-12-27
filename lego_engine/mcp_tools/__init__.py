"""The MCP tools, one module per area. Clients list them in this order."""
from . import (coverage, models, catalog, submodels, build_steps,
               placement, editing, inspection, overview, previews, export)
from .common import ToolContext

AREAS = (coverage, models, catalog, submodels, build_steps,
         placement, editing, inspection, overview, previews, export)


def register(context: ToolContext):
    for area in AREAS:
        area.register(context)
