"""Sevadar model — a Sangat person who performs seva."""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

import sqlalchemy as sa

from pydantic import ConfigDict
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class SevadarStatus(str, Enum):
    ACTIVE = "Active"
    CANCELLED = "Cancelled"
    ON_BREAK = "On Break"
    PIPELINE = "Pipeline"
    CLOSED = "Closed"
    BLOCKED = "Blocked"


class SevadarProfileKind(str, Enum):
    PERMANENT = "PERMANENT"
    HOSTED_GUEST = "HOSTED_GUEST"


class CertificateReviewStatus(str, Enum):
    NOT_SIGHTED = "NOT_SIGHTED"
    SIGHTED = "SIGHTED"


def normalise_certificate_review_status(value: object) -> str:
    if isinstance(value, CertificateReviewStatus):
        return value.value
    try:
        return CertificateReviewStatus(value).value
    except (TypeError, ValueError):
        return CertificateReviewStatus.NOT_SIGHTED.value


class Sevadar(AuditBase, table=True):
    __tablename__ = "sevadar"

    email: Optional[str] = Field(default=None, max_length=255, nullable=True)
    sangat_id: str = Field(
        foreign_key="sangat.id", max_length=36, unique=True, nullable=False, index=True
    )
    photo_file_id: Optional[str] = Field(
        default=None, foreign_key="file.id", max_length=36, nullable=True, index=True
    )
    # The numeric sevadar id from the legacy Django system, backed out of the
    # migrated card token — kept as its own column so it survives QR changes.
    legacy_sevadar_id: Optional[int] = Field(default=None, nullable=True, index=True)
    profile_kind: str = Field(
        default=SevadarProfileKind.PERMANENT.value, max_length=16, nullable=False
    )
    status: SevadarStatus = Field(
        default=SevadarStatus.PIPELINE,
        sa_column=sa.Column(
            sa.Enum(
                SevadarStatus,
                name="sevadarstatus",
                values_callable=lambda enum: [item.value for item in enum],
                create_constraint=True,
            ),
            nullable=False,
            server_default=SevadarStatus.PIPELINE.value,
        ),
    )
    birth_year: Optional[int] = Field(default=None, nullable=True)
    year_initiated: Optional[int] = Field(default=None, nullable=True)
    is_initiated: bool = Field(default=False, nullable=False)
    current_occupation: Optional[str] = Field(default=None, max_length=100)
    previous_occupation: Optional[str] = Field(default=None, max_length=100)
    relevant_experience_yrs: Optional[Decimal] = Field(default=None, nullable=True)
    induction_completed: bool = Field(default=False, nullable=False)
    induction_completed_at: Optional[date] = Field(default=None, nullable=True)
    general_comments: Optional[str] = Field(default=None, nullable=True)
    seva_continuous_start_date: Optional[date] = Field(default=None, nullable=True)
    # Live verification is retained only on certificate records.
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    # Relationships
    sangat: Optional["Sangat"] = Relationship(back_populates="sevadar")  # noqa: F821
    seva_assignments: list["Seva"] = Relationship(back_populates="sevadar")  # noqa: F821


# ---------------------------------------------------------------------------
# Language models (clean catalog + multi-select; replaces the legacy free-text)
# ---------------------------------------------------------------------------


class Language(AuditBase, table=True):
    __tablename__ = "language"

    code: str = Field(max_length=20, unique=True, index=True, nullable=False)
    name: str = Field(max_length=100, nullable=False)
    is_active: bool = Field(default=True, nullable=False)


class SevadarLanguage(AuditBase, table=True):
    __tablename__ = "sevadar_language"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    language_id: str = Field(foreign_key="language.id", max_length=36, nullable=False, index=True)


# ---------------------------------------------------------------------------
# Certificate models
# ---------------------------------------------------------------------------


class CertificateType(AuditBase, table=True):
    __tablename__ = "certificate_type"
    __table_args__ = (
        UniqueConstraint("centre_id", "code", name="uq_certificate_type_centre_code"),
    )

    # Each centre manages its own catalog — same name can exist per centre.
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    # Stable machine code (e.g. WWCC). Spec 14: match on code, never display name.
    code: Optional[str] = Field(default=None, max_length=32, nullable=True, index=True)
    requires_id_number: bool = Field(default=False, nullable=False)
    requires_expiry: bool = Field(default=False, nullable=False)
    show_on_report: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, nullable=False)


class SevadarCertificate(AuditBase, table=True):
    __tablename__ = "sevadar_certificate"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    certificate_type_id: str = Field(
        foreign_key="certificate_type.id", max_length=36, nullable=False, index=True
    )
    id_number: Optional[str] = Field(default=None, max_length=100, nullable=True)
    expiry_date: Optional[date] = Field(default=None, nullable=True)
    review_status: CertificateReviewStatus = Field(
        default=CertificateReviewStatus.NOT_SIGHTED, max_length=16, nullable=False
    )
    waived_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    waiver_note: Optional[str] = Field(default=None, max_length=255, nullable=True)
    # Protected scan via File store (Plan 09b) — replaces legacy document_url.
    file_id: Optional[str] = Field(
        default=None, foreign_key="file.id", max_length=36, nullable=True, index=True
    )
    # Manual verification is independent of the review status and centre rules.
    manually_verified: bool = Field(default=False, nullable=False)
    manually_verified_at: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True
    )
    manually_verified_by: Optional[str] = Field(
        default=None, foreign_key="user.id", max_length=36, nullable=True
    )


# ---------------------------------------------------------------------------
# Certificate type API schemas (admin catalog management)
# ---------------------------------------------------------------------------


class CertificateTypeCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=100)
    code: Optional[str] = Field(default=None, min_length=1, max_length=32)
    requires_id_number: bool = False
    requires_expiry: bool = False
    show_on_report: bool = False


class CertificateTypeUpdate(SQLModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    code: Optional[str] = Field(default=None, min_length=1, max_length=32)
    requires_id_number: Optional[bool] = None
    requires_expiry: Optional[bool] = None
    show_on_report: Optional[bool] = None
    is_active: Optional[bool] = None


class CertificateTypeRead(SQLModel):
    id: str
    centre_id: str
    name: str
    code: Optional[str] = None
    requires_id_number: bool
    requires_expiry: bool
    show_on_report: bool
    is_active: bool


class CertificateWaiverCreate(SQLModel):
    waiver_note: str = Field(min_length=1, max_length=255)


class CertificateWaiverRead(SQLModel):
    certificate_id: str
    waived_at: datetime
    waiver_note: str


class CertificateVerificationRead(SQLModel):
    certificate_id: str
    manually_verified: bool
    manually_verified_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Emergency contacts (unified — replaces legacy parent_1/2 + emergency fields;
# parents are simply contacts with relationship=PARENT)
# ---------------------------------------------------------------------------


class EmergencyContactRelationship(str, Enum):
    PARENT = "PARENT"
    GUARDIAN = "GUARDIAN"
    SPOUSE = "SPOUSE"
    SIBLING = "SIBLING"
    CHILD = "CHILD"
    FAMILY = "FAMILY"
    FRIEND = "FRIEND"
    OTHER = "OTHER"


class EmergencyContact(AuditBase, table=True):
    __tablename__ = "emergency_contact"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    phone: Optional[str] = Field(default=None, max_length=20, nullable=True)
    relationship: Optional[EmergencyContactRelationship] = Field(default=None, nullable=True)
    is_primary: bool = Field(default=False, nullable=False)
    notes: Optional[str] = Field(default=None, max_length=255, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SevdarCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    email: Optional[str] = None
    sangat_id: str
    status: SevadarStatus = SevadarStatus.PIPELINE
    birth_year: Optional[int] = None
    year_initiated: Optional[int] = None
    is_initiated: bool = False
    current_occupation: Optional[str] = None
    previous_occupation: Optional[str] = None
    relevant_experience_yrs: Optional[Decimal] = None
    induction_completed: bool = False
    general_comments: Optional[str] = None
    seva_continuous_start_date: Optional[date] = None

class SevdarRead(SQLModel):
    id: str
    human_ref: Optional[str] = None
    sangat_id: str
    sangat_human_ref: Optional[str] = None
    legacy_sevadar_id: Optional[int] = None
    email: Optional[str] = None
    profile_kind: str = SevadarProfileKind.PERMANENT.value
    status: SevadarStatus
    birth_year: Optional[int]
    year_initiated: Optional[int]
    is_initiated: bool
    current_occupation: Optional[str]
    previous_occupation: Optional[str]
    relevant_experience_yrs: Optional[Decimal]
    induction_completed: bool
    induction_completed_at: Optional[date] = None
    # Returned only when a credential is issued. GET responses never expose a
    # previously stored token because the database stores digest only.
    qr_code: Optional[str] = None
    qr_credential_id: Optional[str] = None
    general_comments: Optional[str]
    seva_continuous_start_date: Optional[date]
