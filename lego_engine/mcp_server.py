"""Local MCP transport. The process owns the in-memory models."""
import argparse
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .engine import Engine
from .mechanics import Mechanics


def server_for(engine: Engine) -> FastMCP:
    server = FastMCP('LEGO Construction Engine', instructions=(
        'Build with create_model, list_parts, seed_part, find_placements and add_part. '
        'Use the most recent revision for every placement, undo and export. '
        'The pilot supports upright stud placement and reports scoped digital checks.'
    ))

    @server.tool(structured_output=True)
    def create_model(allowed_parts: list[str] | None = None) -> dict[str, object]:
        """Create a model. Omit the list to use every supported part."""
        return engine.create_model(allowed_parts)

    @server.tool(structured_output=True)
    def list_parts(model_id: str, query: str = '') -> list[dict[str, object]]:
        """List the allowed parts, optionally filtered by ID or description."""
        return engine.list_parts(model_id, query)

    @server.tool(structured_output=True)
    def seed_part(model_id: str, expected_revision: int, part_id: str, color: int = 16) -> dict[str, object]:
        """Place the first part at the model origin."""
        return engine.seed_part(model_id, expected_revision, part_id, color)

    @server.tool(structured_output=True)
    def find_placements(model_id: str, expected_revision: int, part_id: str, color: int = 16,
                        anchor_id: str | None = None, limit: int = 20) -> dict[str, object]:
        """Find checked placements for a part, optionally on a specific existing instance."""
        return engine.find_placements(model_id, expected_revision, part_id, color, anchor_id, limit)

    @server.tool(structured_output=True)
    def add_part(model_id: str, expected_revision: int, placement_id: str) -> dict[str, object]:
        """Apply one of the returned placement IDs at the expected revision."""
        return engine.add_part(model_id, expected_revision, placement_id)

    @server.tool(structured_output=True)
    def undo(model_id: str, expected_revision: int) -> dict[str, object]:
        """Remove the most recently placed part and invalidate older placement IDs."""
        return engine.undo(model_id, expected_revision)

    @server.tool(structured_output=True)
    def inspect_model(model_id: str) -> dict[str, object]:
        """Inspect the current assembly, contacts and scoped checks."""
        return engine.inspect_model(model_id)

    @server.tool(structured_output=True)
    def export_model(model_id: str, expected_revision: int) -> dict[str, object]:
        """Return the MPD contents, build steps, BOM and hash for this revision."""
        return engine.export_model(model_id, expected_revision)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ldraw', required=True, type=Path)
    parser.add_argument('--cache', type=Path, default=Path('.cache/construction-engine'))
    args = parser.parse_args()
    server_for(Engine(Mechanics(args.ldraw, args.cache))).run(transport='stdio')


if __name__ == '__main__':
    main()
