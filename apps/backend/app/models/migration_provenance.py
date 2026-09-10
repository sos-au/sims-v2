"""Immutable provenance for a completed legacy migration projection."""

from datetime import datetime

from sqlalchemy import Column, DateTime, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditBase


class MigrationProvenance(AuditBase, table=True):
    """Non-PII evidence that identifies one sealed migration candidate."""

    __tablename__ = "migration_provenance"
    __table_args__ = (UniqueConstraint("run_id", name="uq_migration_provenance_run_id"),)

    run_id: str = Field(max_length=64, nullable=False, index=True)
    source_identity_digest: str = Field(max_length=64, nullable=False)
    source_schema_digest: str = Field(max_length=64, nullable=False)
    source_media_digest: str = Field(max_length=64, nullable=False)
    mapping_version: str = Field(max_length=32, nullable=False)
    application_revision: str = Field(max_length=128, nullable=False)
    completed_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    reconciliation_digest: str = Field(max_length=64, nullable=False)
