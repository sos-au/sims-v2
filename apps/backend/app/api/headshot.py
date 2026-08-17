"""Shared crop validation for Sevadar profile headshots."""

from __future__ import annotations

from typing import Annotated

from fastapi import Form, HTTPException
from pydantic import model_validator
from sqlmodel import Field, SQLModel


class HeadshotCrop(SQLModel):
    x: float = Field(default=0, ge=0, le=1)
    y: float = Field(default=0, ge=0, le=1)
    width: float = Field(default=1, gt=0, le=1)
    height: float = Field(default=1, gt=0, le=1)

    @model_validator(mode="after")
    def validate_bounds(self) -> "HeadshotCrop":
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("Crop rectangle is outside image bounds.")
        return self


def headshot_crop_from_form(
    x: Annotated[float, Form(ge=0, le=1)] = 0,
    y: Annotated[float, Form(ge=0, le=1)] = 0,
    width: Annotated[float, Form(gt=0, le=1)] = 1,
    height: Annotated[float, Form(gt=0, le=1)] = 1,
) -> HeadshotCrop:
    if x + width > 1 or y + height > 1:
        raise HTTPException(status_code=422, detail="Crop rectangle is outside image bounds.")
    return HeadshotCrop(x=x, y=y, width=width, height=height)
