"""The MCP tools, one module per area. Clients list them in this order."""
from . import (coverage, models, catalog, submodels, build_steps,
               placement, editing, inspection, overview, previews, export)
from .common import ToolContext

AREAS = (coverage, models, catalog, submodels, build_steps,
         placement, editing, inspection, overview, previews, export)


def register(context: ToolContext):
    for area in AREAS:
        area.register(context)
    # Generated titles only repeat the field names, in every schema.
    for tool in context.server._tool_manager.list_tools():
        _drop_titles(tool.parameters)


def _drop_titles(node):
    if isinstance(node, dict):
        if isinstance(node.get('title'), str):
            del node['title']
        for value in node.values():
            _drop_titles(value)
    elif isinstance(node, list):
        for value in node:
            _drop_titles(value)
