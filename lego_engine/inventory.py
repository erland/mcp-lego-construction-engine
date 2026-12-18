"""Explicit physical part/color inventory rows; separate from legacy part stock."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class ColorInventoryEntry(BaseModel):
    model_config = ConfigDict(extra='forbid')
    part_id: str
    color: Annotated[int, Field(strict=True, ge=0)]
    quantity: Annotated[int, Field(strict=True, ge=0)]
