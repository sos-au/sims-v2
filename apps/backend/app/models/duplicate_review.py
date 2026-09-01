"""Authoritative duplicate-review decisions."""

from typing import Any

from sqlalchemy import Column, JSON
from sqlmodel import Field

from app.models.base import AuditBase


class DuplicateReview(AuditBase, table=True):
    __tablename__ = "duplicate_review"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    candidate_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    candidate_scores: dict[str, int] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    score: int = Field(nullable=False)
    action: str = Field(max_length=40, nullable=False)
    field_decisions: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    result_sangat_id: str | None = Field(
        default=None, max_length=36, nullable=True, index=True
    )
    linked_sangat_id: str | None = Field(
        default=None, max_length=36, nullable=True, index=True
    )
