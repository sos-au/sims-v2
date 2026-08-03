"""Bounded request models for allocation report filters."""

from typing import Optional

from pydantic import Field
from sqlmodel import SQLModel


class AllocationReportFilters(SQLModel):
    centre_id: Optional[str] = Field(default=None, max_length=36)
    event_id: Optional[str] = Field(default=None, max_length=36)
    category_id: Optional[str] = Field(default=None, max_length=36)
    area_id: Optional[str] = Field(default=None, max_length=36)
    sub_area_id: Optional[str] = Field(default=None, max_length=36)
    limit: int = Field(default=1000, ge=1, le=5000)
