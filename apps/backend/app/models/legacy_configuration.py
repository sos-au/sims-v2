"""Non-person configuration imported from the legacy Django reference database."""

from datetime import date
from typing import Optional

from sqlalchemy import Column, Text, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditBase


class LegacyConfigurationCode(AuditBase, table=True):
    __tablename__ = "legacy_configuration_code"
    __table_args__ = (
        UniqueConstraint(
            "field_name",
            "field_value",
            "sequence",
            name="uq_legacy_configuration_code_key",
        ),
    )

    field_name: str = Field(max_length=100, nullable=False, index=True)
    field_value: str = Field(max_length=100, nullable=False)
    sequence: int = Field(nullable=False)
    effective_date: Optional[date] = Field(default=None, nullable=True)
    effective_status: Optional[str] = Field(default=None, max_length=20, nullable=True)
    long_description: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    short_description: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
