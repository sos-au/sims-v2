"""Comms Management audiences and their persistent exclusion/inclusion lists.

An audience holds the parameters for picking pool sevadars for one WhatsApp
community list. List entries are the manual overrides that outlive any single
export. Status, day-rule and ignored-area lists are stored as JSON text.
"""

import json
from datetime import datetime
from enum import Enum
from typing import Annotated, Optional

import sqlalchemy as sa
from annotated_types import Ge, Le, MaxLen, MinLen
from pydantic import AfterValidator, StringConstraints, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase
from app.models.sangat import SangatStatus
from app.models.sevadar import SevadarStatus


class MembershipMode(str, Enum):
    ANY_SELECTED = "ANY_SELECTED"
    ONLY_SELECTED = "ONLY_SELECTED"
    SELECTED_AND_OTHER = "SELECTED_AND_OTHER"
    ONLY_SELECTED_IN_CATEGORY = "ONLY_SELECTED_IN_CATEGORY"


class DayRuleMode(str, Enum):
    FULL_DAY = "FULL_DAY"
    FROM_TIME = "FROM_TIME"


class DayRuleScope(str, Enum):
    ALL = "ALL"
    OTHER_SEVA_HOLDERS = "OTHER_SEVA_HOLDERS"


class ListKind(str, Enum):
    EXCLUDE = "EXCLUDE"
    INCLUDE = "INCLUDE"


class TargetKind(str, Enum):
    NUMBER = "NUMBER"
    SEVADAR = "SEVADAR"


MAX_ATTENDANCE_THRESHOLD = 366
MAX_ATTENDANCE_WINDOW_MONTHS = 60
MAX_GROUP_SIZE = 1024
MAX_IGNORED_AREAS = 100
DAYS_IN_WEEK = 7

_HH_MM = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
_PURPOSE = r"^[A-Z][A-Z0-9_]{2,39}$"

AreaId = Annotated[str, StringConstraints(min_length=1, max_length=36)]


class DayRule(SQLModel):
    """Which check-ins on a weekday count towards the attendance threshold."""

    weekday: int = Field(ge=0, le=DAYS_IN_WEEK - 1)  # 0 Monday ... 6 Sunday
    mode: DayRuleMode
    from_time: Optional[Annotated[str, StringConstraints(pattern=_HH_MM)]] = None
    applies_to: DayRuleScope

    @model_validator(mode="after")
    def _time_matches_mode(self) -> "DayRule":
        if self.mode is DayRuleMode.FROM_TIME and self.from_time is None:
            raise ValueError("from_time is required when mode is FROM_TIME")
        if self.mode is DayRuleMode.FULL_DAY and self.from_time is not None:
            raise ValueError("from_time must be empty when mode is FULL_DAY")
        return self


DEFAULT_DAY_RULES: list[DayRule] = [
    DayRule(weekday=6, mode=DayRuleMode.FULL_DAY, applies_to=DayRuleScope.ALL),
    DayRule(
        weekday=2,
        mode=DayRuleMode.FROM_TIME,
        from_time="18:00",
        applies_to=DayRuleScope.OTHER_SEVA_HOLDERS,
    ),
]


DEFAULT_DAY_RULES_JSON = json.dumps(
    [rule.model_dump(mode="json") for rule in DEFAULT_DAY_RULES], separators=(",", ":")
)


class CommsAudience(AuditBase, table=True):
    # The JSON text columns have no server default: MySQL 8 rejects a literal
    # default on TEXT, so the application always supplies them.
    __tablename__ = "comms_audience"
    __table_args__ = (
        sa.UniqueConstraint("centre_id", "name", name="uq_comms_audience_centre_name"),
        sa.CheckConstraint(
            "membership_mode IN ('ANY_SELECTED', 'ONLY_SELECTED', 'SELECTED_AND_OTHER', "
            "'ONLY_SELECTED_IN_CATEGORY')",
            name="ck_comms_audience_membership_mode",
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=120, nullable=False)
    purpose: str = Field(max_length=40, nullable=False)
    category_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False)
    team_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False)
    # A MembershipMode value.
    membership_mode: str = Field(max_length=32, nullable=False)
    sevadar_statuses_json: str = Field(
        default='["Active"]', sa_column=sa.Column(sa.Text(), nullable=False)
    )
    member_statuses_json: str = Field(
        default='["ACTIVE"]', sa_column=sa.Column(sa.Text(), nullable=False)
    )
    attendance_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": sa.true()}
    )
    attendance_threshold: int = Field(
        default=1, nullable=False, sa_column_kwargs={"server_default": "1"}
    )
    attendance_window_months: int = Field(
        default=18, nullable=False, sa_column_kwargs={"server_default": "18"}
    )
    day_rules_json: str = Field(
        default=DEFAULT_DAY_RULES_JSON, sa_column=sa.Column(sa.Text(), nullable=False)
    )
    ignored_area_ids_json: str = Field(default="[]", sa_column=sa.Column(sa.Text(), nullable=False))
    group_size: int = Field(default=50, nullable=False, sa_column_kwargs={"server_default": "50"})
    revision: int = Field(default=1, nullable=False, sa_column_kwargs={"server_default": "1"})
    is_active: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": sa.true()}
    )


class CommsListEntry(AuditBase, table=True):
    __tablename__ = "comms_list_entry"
    __table_args__ = (
        sa.UniqueConstraint("active_key", name="uq_comms_list_entry_active_key"),
        sa.CheckConstraint(
            "list_kind IN ('EXCLUDE', 'INCLUDE')", name="ck_comms_list_entry_list_kind"
        ),
        sa.CheckConstraint(
            "(target_kind = 'NUMBER' AND phone_e164 IS NOT NULL AND sevadar_id IS NULL) "
            "OR (target_kind = 'SEVADAR' AND sevadar_id IS NOT NULL AND phone_e164 IS NULL)",
            name="ck_comms_list_entry_target",
        ),
    )

    audience_id: str = Field(
        foreign_key="comms_audience.id", max_length=36, nullable=False, index=True
    )
    # A ListKind value.
    list_kind: str = Field(max_length=16, nullable=False)
    # A TargetKind value.
    target_kind: str = Field(max_length=16, nullable=False)
    phone_e164: Optional[str] = Field(default=None, max_length=16, nullable=True)
    sevadar_id: Optional[str] = Field(
        default=None, foreign_key="sevadar.id", max_length=36, nullable=True
    )
    reason: str = Field(max_length=500, nullable=False)
    removed_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    removed_by: Optional[str] = Field(default=None, max_length=36, nullable=True)
    # "<audience_id>:<list_kind>:<phone_e164 or sevadar_id>" while the entry is
    # active, NULL once removed, so a removed target can be added again.
    active_key: Optional[str] = Field(default=None, max_length=200, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


def _one_rule_per_weekday(rules: list[DayRule]) -> list[DayRule]:
    weekdays = [rule.weekday for rule in rules]
    if len(set(weekdays)) != len(weekdays):
        raise ValueError("at most one day rule per weekday")
    return rules


# Create and update share these types, so a sent field is checked the same way.
AudienceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
AudiencePurpose = Annotated[str, StringConstraints(pattern=_PURPOSE)]
SevadarStatusList = Annotated[list[SevadarStatus], MinLen(1), MaxLen(len(SevadarStatus))]
MemberStatusList = Annotated[list[SangatStatus], MinLen(1), MaxLen(len(SangatStatus))]
AttendanceThreshold = Annotated[int, Ge(1), Le(MAX_ATTENDANCE_THRESHOLD)]
AttendanceWindowMonths = Annotated[int, Ge(1), Le(MAX_ATTENDANCE_WINDOW_MONTHS)]
DayRuleList = Annotated[list[DayRule], MaxLen(DAYS_IN_WEEK), AfterValidator(_one_rule_per_weekday)]
IgnoredAreaList = Annotated[list[AreaId], MaxLen(MAX_IGNORED_AREAS)]
GroupSize = Annotated[int, Ge(1), Le(MAX_GROUP_SIZE)]


class CommsAudienceFields(SQLModel):
    """Editable audience fields with their create defaults."""

    name: AudienceName
    purpose: AudiencePurpose
    category_area_id: AreaId
    team_area_id: AreaId
    membership_mode: MembershipMode = MembershipMode.ONLY_SELECTED_IN_CATEGORY
    sevadar_statuses: SevadarStatusList = Field(default_factory=lambda: [SevadarStatus.ACTIVE])
    member_statuses: MemberStatusList = Field(default_factory=lambda: [SangatStatus.ACTIVE])
    attendance_enabled: bool = True
    attendance_threshold: AttendanceThreshold = 1
    attendance_window_months: AttendanceWindowMonths = 18
    # None means DEFAULT_DAY_RULES.
    day_rules: Optional[DayRuleList] = None
    # None means the route resolves the centre's "Attendance Register" areas.
    ignored_area_ids: Optional[IgnoredAreaList] = None
    group_size: GroupSize = 50


class CommsAudienceCreate(CommsAudienceFields):
    centre_id: str = Field(min_length=1, max_length=36)


class CommsAudienceUpdate(SQLModel):
    """Sent fields replace the stored values; every omitted field keeps its stored value."""

    name: AudienceName | SkipJsonSchema[None] = None
    purpose: AudiencePurpose | SkipJsonSchema[None] = None
    category_area_id: AreaId | SkipJsonSchema[None] = None
    team_area_id: AreaId | SkipJsonSchema[None] = None
    membership_mode: MembershipMode | SkipJsonSchema[None] = None
    sevadar_statuses: SevadarStatusList | SkipJsonSchema[None] = None
    member_statuses: MemberStatusList | SkipJsonSchema[None] = None
    attendance_enabled: bool | SkipJsonSchema[None] = None
    attendance_threshold: AttendanceThreshold | SkipJsonSchema[None] = None
    attendance_window_months: AttendanceWindowMonths | SkipJsonSchema[None] = None
    # None keeps the stored value, the same as omitting the field.
    day_rules: Optional[DayRuleList] = None
    ignored_area_ids: Optional[IgnoredAreaList] = None
    group_size: GroupSize | SkipJsonSchema[None] = None
    expected_revision: int = Field(ge=1)

    @field_validator(
        "name",
        "purpose",
        "category_area_id",
        "team_area_id",
        "membership_mode",
        "sevadar_statuses",
        "member_statuses",
        "attendance_enabled",
        "attendance_threshold",
        "attendance_window_months",
        "group_size",
        mode="before",
    )
    @classmethod
    def _reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("omit the field to keep its value; null is not allowed")
        return value


class CommsAudienceRead(SQLModel):
    id: str
    centre_id: str
    name: str
    purpose: str
    category_area_id: str
    team_area_id: str
    membership_mode: MembershipMode
    sevadar_statuses: list[SevadarStatus]
    member_statuses: list[SangatStatus]
    attendance_enabled: bool
    attendance_threshold: int
    attendance_window_months: int
    day_rules: list[DayRule]
    ignored_area_ids: list[str]
    group_size: int
    revision: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_audience(cls, audience: CommsAudience) -> "CommsAudienceRead":
        return cls(
            id=audience.id,
            centre_id=audience.centre_id,
            name=audience.name,
            purpose=audience.purpose,
            category_area_id=audience.category_area_id,
            team_area_id=audience.team_area_id,
            membership_mode=MembershipMode(audience.membership_mode),
            sevadar_statuses=json.loads(audience.sevadar_statuses_json),
            member_statuses=json.loads(audience.member_statuses_json),
            attendance_enabled=audience.attendance_enabled,
            attendance_threshold=audience.attendance_threshold,
            attendance_window_months=audience.attendance_window_months,
            day_rules=json.loads(audience.day_rules_json),
            ignored_area_ids=json.loads(audience.ignored_area_ids_json),
            group_size=audience.group_size,
            revision=audience.revision,
            is_active=audience.is_active,
            created_at=audience.created_at,
            updated_at=audience.updated_at,
        )


class CommsListEntryCreate(SQLModel):
    list_kind: ListKind
    target_kind: TargetKind
    phone: Optional[str] = Field(default=None, max_length=40)
    sevadar_id: Optional[str] = Field(default=None, min_length=1, max_length=36)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

    @model_validator(mode="after")
    def _target_matches_kind(self) -> "CommsListEntryCreate":
        wants_phone = self.target_kind is TargetKind.NUMBER
        if wants_phone and (self.phone is None or self.sevadar_id is not None):
            raise ValueError("a NUMBER entry needs phone and no sevadar_id")
        if not wants_phone and (self.sevadar_id is None or self.phone is not None):
            raise ValueError("a SEVADAR entry needs sevadar_id and no phone")
        return self


class CommsListEntryRead(SQLModel):
    id: str
    audience_id: str
    list_kind: ListKind
    target_kind: TargetKind
    phone_e164: Optional[str] = None
    sevadar_id: Optional[str] = None
    reason: str
    created_by: Optional[str] = None
    created_at: datetime
