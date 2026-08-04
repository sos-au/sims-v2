"""Sevadar model — a Sangat person who performs seva."""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from sqlmodel import Field, Relationship, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class SevdarStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    BLOCKED = "BLOCKED"
    PENDING = "PENDING"


class Weekday(str, Enum):
    MON = "MON"
    TUE = "TUE"
    WED = "WED"
    THU = "THU"
    FRI = "FRI"
    SAT = "SAT"
    SUN = "SUN"


class Sevadar(AuditBase, table=True):
    __tablename__ = "sevadar"

    sangat_id: str = Field(
        foreign_key="sangat.id", max_length=36, unique=True, nullable=False, index=True
    )
    # The numeric sevadar id from the legacy Django system, backed out of the
    # migrated qr_code (which encoded "{legacy_id}:{timestamp}") — kept as its
    # own column so it survives QR regeneration and is directly searchable.
    legacy_sevadar_id: Optional[int] = Field(default=None, nullable=True, index=True)
    status: SevdarStatus = Field(default=SevdarStatus.PENDING, nullable=False)
    birth_year: Optional[int] = Field(default=None, nullable=True)
    year_initiated: Optional[int] = Field(default=None, nullable=True)
    is_initiated: bool = Field(default=False, nullable=False)
    current_occupation: Optional[str] = Field(default=None, max_length=100)
    previous_occupation: Optional[str] = Field(default=None, max_length=100)
    relevant_experience_yrs: Optional[Decimal] = Field(default=None, nullable=True)
    induction_completed: bool = Field(default=False, nullable=False)
    induction_completed_at: Optional[date] = Field(default=None, nullable=True)
    qr_code: Optional[str] = Field(default=None, max_length=64, unique=True, nullable=True)
    # The token qr_code held before the most recent regenerate — lets a mistaken
    # regenerate be reverted without needing a full history table.
    previous_qr_code: Optional[str] = Field(default=None, max_length=64, nullable=True)
    general_comments: Optional[str] = Field(default=None, nullable=True)
    seva_continuous_start_date: Optional[date] = Field(default=None, nullable=True)
    verified: bool = Field(default=False, nullable=False)
    last_verified_at: Optional[date] = Field(default=None, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    # Relationships
    sangat: Optional["Sangat"] = Relationship(back_populates="sevadar")  # noqa: F821
    seva_assignments: list["Seva"] = Relationship(back_populates="sevadar")  # noqa: F821
    availability: list["SevadarAvailability"] = Relationship(back_populates="sevadar")


class SevadarAvailability(AuditBase, table=True):
    """Weekday availability rows — operationally retired (Decision 028 / Plan 24).

    Table retained until forward cleanup migration after ``RETIREMENT_ACTIVE``.
    No API, fixture or migrate path may write new rows.
    """

    __tablename__ = "sevadar_availability"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    weekday: Weekday = Field(nullable=False)

    sevadar: Optional["Sevadar"] = Relationship(back_populates="availability")


# ---------------------------------------------------------------------------
# Skill models
# ---------------------------------------------------------------------------


class Skill(AuditBase, table=True):
    __tablename__ = "skill"

    code: str = Field(max_length=20, unique=True, index=True, nullable=False)
    name: str = Field(max_length=100, nullable=False)
    category: Optional[str] = Field(default=None, max_length=50, nullable=True)
    is_active: bool = Field(default=True, nullable=False)


class SevadarSkill(AuditBase, table=True):
    __tablename__ = "sevadar_skill"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    skill_id: str = Field(foreign_key="skill.id", max_length=36, nullable=False, index=True)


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

    # Each centre manages its own catalog — same name can exist per centre.
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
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
    document_url: Optional[str] = Field(default=None, max_length=500, nullable=True)


# ---------------------------------------------------------------------------
# Certificate type API schemas (admin catalog management)
# ---------------------------------------------------------------------------


class CertificateTypeCreate(SQLModel):
    centre_id: str
    name: str
    requires_id_number: bool = False
    requires_expiry: bool = False
    show_on_report: bool = False


class CertificateTypeUpdate(SQLModel):
    name: Optional[str] = None
    requires_id_number: Optional[bool] = None
    requires_expiry: Optional[bool] = None
    show_on_report: Optional[bool] = None
    is_active: Optional[bool] = None


class CertificateTypeRead(SQLModel):
    id: str
    centre_id: str
    name: str
    requires_id_number: bool
    requires_expiry: bool
    show_on_report: bool
    is_active: bool


# ---------------------------------------------------------------------------
# Emergency contacts (unified — replaces legacy parent_1/2 + emergency fields;
# parents are simply contacts with relationship=PARENT)
# ---------------------------------------------------------------------------


class EmergencyContactRelationship(str, Enum):
    PARENT = "PARENT"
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
    sangat_id: str
    status: SevdarStatus = SevdarStatus.PENDING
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
    sangat_id: str
    legacy_sevadar_id: Optional[int] = None
    status: SevdarStatus
    birth_year: Optional[int]
    year_initiated: Optional[int]
    is_initiated: bool
    current_occupation: Optional[str]
    previous_occupation: Optional[str]
    relevant_experience_yrs: Optional[Decimal]
    induction_completed: bool
    induction_completed_at: Optional[date] = None
    qr_code: Optional[str]
    general_comments: Optional[str]
    seva_continuous_start_date: Optional[date]
    verified: bool
    last_verified_at: Optional[date]
