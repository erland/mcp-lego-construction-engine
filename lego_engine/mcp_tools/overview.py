"""MCP tools: Where to build next and how big the model is."""
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import model_overview

Plates = Annotated[int, Field(strict=True, ge=0, le=1024)]
Studs = Annotated[float, Field(ge=0, le=512, allow_inf_nan=False)]


class TargetLevels(BaseModel):
    """Wanted size over a range of heights, in plates from the model's lowest point."""
    model_config = ConfigDict(extra='forbid')
    from_plate: Plates
    to_plate: Plates
    width: Studs | None = None
    depth: Studs | None = None

    @model_validator(mode='after')
    def validate_request(self):
        if self.to_plate <= self.from_plate:
            raise ValueError('to_plate is above from_plate')
        if self.width is None and self.depth is None:
            raise ValueError('Give width, depth or both')
        return self


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                idempotentHint=True, openWorldHint=False)

    @server.tool(structured_output=True, meta=tool_meta, annotations=read_only)
    def list_free_studs(model_id: str, expected_revision: int,
                        instance_ids: Annotated[list[str], Field(min_length=1, max_length=64)] | None = None
                        ) -> dict[str, object]:
        """Upward studs that still take a part, grouped by height, with a text grid.

        Each level lists instance_id and [column, row] pairs that can be used
        directly as build_step on={"instance_id":...,"stud":[column,row]}.
        A stud is free when a 1x1 plate fits on it. Undersides are not listed.
        Directions follow the reference frame (without one: right=+X,
        forward=-Z). Read only.
        """
        return model_overview.free_studs(engine, model_id, expected_revision,
                                         instance_ids=instance_ids, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta, annotations=read_only)
    def measure_model_profile(model_id: str, expected_revision: int,
                              target: Annotated[list[TargetLevels], Field(min_length=1, max_length=64)] | None = None
                              ) -> dict[str, object]:
        """Width and depth in studs per plate of height, optionally against a target shape.

        Without target, one row per plate from the lowest point. With target,
        one row per range with width_difference and depth_difference (positive
        means too wide). Uses part bounding boxes, so slopes and curved parts
        count with their whole footprint; check the look with preview_model.
        Read only.
        """
        rows = None if target is None else [row.model_dump() for row in target]
        return model_overview.size_profile(engine, model_id, expected_revision, target=rows, owner=owner())
