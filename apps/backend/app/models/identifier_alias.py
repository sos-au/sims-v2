"""Centre-scoped human references and preserved external identifiers."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import field_validator
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase, new_uuid


class IdentifierType(str, Enum):
    HUMAN_REF = "human_ref"
    LEGACY = "legacy"
    CARD_CODE = "card_code"
    CARD_NUMBER = "card_number"
    CARD_CODE_DIGEST = "card_code_digest"
    HOME_SEVADAR = "home_sevadar"


class ExternalIdentifierAlias(AuditBase, table=True):
    """Immutable display/migration alias; never an authentication credential."""

    __tablename__ = "external_identifier_alias"
    __table_args__ = (UniqueConstraint("active_key", name="uq_external_identifier_active_key"),)

    id: str = Field(default_factory=new_uuid, primary_key=True, max_length=36)
    source_system: str = Field(max_length=50, nullable=False, index=True)
    namespace: str = Field(max_length=100, nullable=False, index=True)
    identifier_type: IdentifierType = Field(max_length=30, nullable=False, index=True)
    entity_type: str = Field(max_length=30, nullable=False, index=True)
    external_id: str = Field(max_length=255, nullable=False, index=True)
    site_scope: Optional[str] = Field(
        default=None,
        foreign_key="centre.id",
        max_length=36,
        nullable=True,
        index=True,
    )
    entity_uuid: str = Field(max_length=36, nullable=False, index=True)
    valid_from: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    valid_to: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    source_row: Optional[str] = Field(default=None, max_length=255, nullable=True)
    migration_run: Optional[str] = Field(default=None, max_length=100, nullable=True)
    confidence: Optional[str] = Field(default=None, max_length=30, nullable=True)
    provenance: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    # NULL permits historical aliases to repeat while active aliases remain unique.
    active_key: Optional[str] = Field(default=None, max_length=600, nullable=True, index=True)


class IdentifierNamespace(AuditBase, table=True):
    """Per-centre/entity sequence with a fencing lease for writers."""

    __tablename__ = "identifier_namespace"
    __table_args__ = (
        UniqueConstraint("centre_id", "entity_type", name="uq_identifier_namespace_scope"),
    )

    id: str = Field(default_factory=new_uuid, primary_key=True, max_length=36)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    entity_type: str = Field(max_length=30, nullable=False)
    prefix: str = Field(max_length=30, nullable=False)
    next_sequence: int = Field(default=1, nullable=False)
    writer_epoch: int = Field(default=0, nullable=False)
    writer_id: Optional[str] = Field(default=None, max_length=100, nullable=True)
    lease_id: Optional[str] = Field(default=None, max_length=36, nullable=True)
    lease_expires_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class IdentifierResolveRequest(SQLModel):
    external_id: str = Field(min_length=1, max_length=255)
    entity_type: str = Field(min_length=1, max_length=30)
    centre_id: str = Field(min_length=1, max_length=36)
    namespace: Optional[str] = Field(default=None, max_length=100)
    identifier_type: Optional[IdentifierType] = None


class IdentifierSearchRequest(SQLModel):
    term: str = Field(min_length=2, max_length=100)
    centre_id: str = Field(min_length=1, max_length=36)
    entity_type: Optional[Literal["sangat", "family", "sevadar"]] = None
    limit: int = Field(default=25, ge=1, le=100)

    @field_validator("term", mode="before")
    @classmethod
    def normalise_term(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Search term must be text")
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Search term must contain at least two characters")
        return cleaned


class IdentifierSearchResult(SQLModel):
    entity_type: str
    entity_uuid: Optional[str]
    centre_id: str
    display_name: Optional[str]
    human_ref: Optional[str] = None
    matched_identifier: Optional[str]
    identifier_type: Optional[IdentifierType]
    source_system: Optional[str] = None
    namespace: Optional[str] = None
    match_kind: str
    collision: bool = False


class IdentifierSearchResponse(SQLModel):
    items: list[IdentifierSearchResult]
    truncated: bool = False


class IdentifierErrorResponse(SQLModel):
    detail: str


class IdentifierAliasRead(SQLModel):
    id: str
    source_system: str
    namespace: str
    identifier_type: IdentifierType
    entity_type: str
    external_id: str
    site_scope: Optional[str]
    entity_uuid: str
    valid_from: datetime
    valid_to: Optional[datetime]
    provenance: dict[str, Any]
