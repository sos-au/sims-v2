"""Centre-scoped check-in rules and safe gate-preview response models."""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import model_validator
from sqlmodel import Field, SQLModel

from app.models.base import AuditBase


class CheckInRuleType(str, Enum):
    REQUIRED_CERTIFICATE = "REQUIRED_CERTIFICATE"
    REQUIRED_TOUR_ASSIGNMENT = "REQUIRED_TOUR_ASSIGNMENT"
    REQUIRED_ACTIVE_SEVA = "REQUIRED_ACTIVE_SEVA"


class CheckInRule(AuditBase, table=True):
    __tablename__ = "check_in_rule"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    rule_type: CheckInRuleType = Field(max_length=40, nullable=False, index=True)
    certificate_type_id: Optional[str] = Field(
        default=None, foreign_key="certificate_type.id", max_length=36, nullable=True
    )
    is_active: bool = Field(default=True, nullable=False)
    effective_from: Optional[date] = Field(default=None, nullable=True)
    effective_to: Optional[date] = Field(default=None, nullable=True)


class CheckInRuleUpsert(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    rule_type: CheckInRuleType
    certificate_type_id: Optional[str] = Field(default=None, max_length=36)
    is_active: bool = True
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None

    @model_validator(mode="after")
    def validate_rule(self) -> "CheckInRuleUpsert":
        if self.rule_type == CheckInRuleType.REQUIRED_CERTIFICATE and not self.certificate_type_id:
            raise ValueError("certificate_type_id is required for certificate rules")
        if self.rule_type == CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT and self.certificate_type_id:
            raise ValueError("certificate_type_id is not valid for Tour assignment rules")
        if self.rule_type == CheckInRuleType.REQUIRED_ACTIVE_SEVA and self.certificate_type_id:
            raise ValueError("certificate_type_id is not valid for active seva rules")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class CheckInRuleRead(SQLModel):
    id: str
    centre_id: str
    rule_type: CheckInRuleType
    certificate_type_id: Optional[str] = None
    certificate_type_name: Optional[str] = None
    is_active: bool
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None


class CheckInGateStatus(str, Enum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    PENDING = "PENDING"
    WAIVED = "WAIVED"
    INFO = "INFO"


class CheckInGateRead(SQLModel):
    code: str
    label: str
    status: CheckInGateStatus
    detail: str
    blocks_check_in: bool = False


class CheckInPersonRead(SQLModel):
    display_name: str
    human_ref: Optional[str] = None
    simsv1_sevadar_id: Optional[int] = None
    card_id: Optional[str] = None
    photo_url: Optional[str] = None


class QrCheckInPreviewResponse(SQLModel):
    person: CheckInPersonRead
    centre_id: str
    credential_kind: str
    credential_expires_at: Optional[datetime] = None
    attendance_status: str
    attendance_started_at: Optional[datetime] = None
    person_status: str
    blocked_reason: Optional[str] = None
    gates: list[CheckInGateRead]
    can_check_in: bool
    pool_seva: Optional[str] = None
    centre_timezone: str
