"""Rotation models — RotationCycle, RotationProposal, RotationLeadFeedback."""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Index, text
from sqlmodel import Field, Relationship, SQLModel, UniqueConstraint

from app.core.time import UTCDateTime
from app.models.base import AuditBase
from app.models.seva import SevaRole


class CycleStatus(str, Enum):
    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    CONFIRMED = "CONFIRMED"
    COMPLETE = "COMPLETE"


#: Cycle states that still occupy the centre/category/year slot. A cycle in any
#: other state is finished and no longer blocks creating the next one.
OPEN_CYCLE_STATUSES: tuple[CycleStatus, ...] = (CycleStatus.DRAFT, CycleStatus.IN_REVIEW)
OPEN_CYCLE_PREDICATE = "status IN ('DRAFT', 'IN_REVIEW')"


class ProposalAction(str, Enum):
    KEEP = "KEEP"
    ROTATE = "ROTATE"
    DISCONTINUE = "DISCONTINUE"
    NEW = "NEW"
    REMOVE_FROM_WAITLIST = "REMOVE_FROM_WAITLIST"


class ProposalStatus(str, Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"


class RecommendedAction(str, Enum):
    KEEP = "KEEP"
    ROTATE = "ROTATE"
    DISCONTINUE = "DISCONTINUE"


# ---------------------------------------------------------------------------
# RotationCycle
# ---------------------------------------------------------------------------


class RotationCycle(AuditBase, table=True):
    __tablename__ = "rotation_cycle"
    __table_args__ = (
        # Only one *open* cycle per centre/category/year. Once a cycle reaches a
        # terminal state (CONFIRMED or COMPLETE) a further cycle may be created
        # for the same year.
        Index(
            "uq_rotation_cycle_open",
            "centre_id",
            "category_area_id",
            "cycle_year",
            unique=True,
            sqlite_where=text(OPEN_CYCLE_PREDICATE),
            postgresql_where=text(OPEN_CYCLE_PREDICATE),
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    category_area_id: str = Field(
        foreign_key="seva_area.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=100, nullable=False)
    cycle_year: int = Field(nullable=False)
    status: CycleStatus = Field(default=CycleStatus.DRAFT, nullable=False)
    opens_at: Optional[date] = Field(default=None, nullable=True)
    target_close_at: Optional[date] = Field(default=None, nullable=True)
    confirmed_at: Optional[date] = Field(default=None, nullable=True)
    notes: Optional[str] = Field(default=None, nullable=True)

    # Relationships
    proposals: list["RotationProposal"] = Relationship(back_populates="rotation_cycle")


# ---------------------------------------------------------------------------
# RotationProposal
# ---------------------------------------------------------------------------


class RotationProposal(AuditBase, table=True):
    __tablename__ = "rotation_proposal"
    __table_args__ = (
        UniqueConstraint("rotation_cycle_id", "sangat_id", name="uq_rotation_proposal"),
    )

    rotation_cycle_id: str = Field(
        foreign_key="rotation_cycle.id", max_length=36, nullable=False, index=True
    )
    sangat_id: str = Field(foreign_key="sangat.id", max_length=36, nullable=False, index=True)
    current_seva_area_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True
    )
    current_seva_start_date: Optional[date] = Field(default=None, nullable=True)
    proposed_seva_area_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True
    )
    proposed_role: Optional[SevaRole] = Field(default=None, nullable=True)
    action: ProposalAction = Field(default=ProposalAction.KEEP, nullable=False)
    from_waitlist: bool = Field(default=False, nullable=False)
    waitlist_entry_id: Optional[str] = Field(
        default=None, foreign_key="waitlist_entry.id", max_length=36, nullable=True
    )
    discontinuation_reason: Optional[str] = Field(default=None, nullable=True)
    status: ProposalStatus = Field(default=ProposalStatus.DRAFT, nullable=False)
    confirmed_by: Optional[str] = Field(
        default=None, foreign_key="user.id", max_length=36, nullable=True
    )
    confirmed_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    comments: Optional[str] = Field(default=None, nullable=True)

    # Relationships
    rotation_cycle: Optional[RotationCycle] = Relationship(back_populates="proposals")
    lead_feedback: list["RotationLeadFeedback"] = Relationship(back_populates="rotation_proposal")


# ---------------------------------------------------------------------------
# RotationLeadFeedback
# ---------------------------------------------------------------------------


class RotationLeadFeedback(AuditBase, table=True):
    __tablename__ = "rotation_lead_feedback"
    __table_args__ = (
        UniqueConstraint("rotation_proposal_id", "lead_id", name="uq_rotation_lead_feedback"),
    )

    rotation_proposal_id: str = Field(
        foreign_key="rotation_proposal.id", max_length=36, nullable=False, index=True
    )
    sangat_id: str = Field(foreign_key="sangat.id", max_length=36, nullable=False, index=True)
    lead_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    seva_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False, index=True)
    rating_attendance: Optional[int] = Field(default=None, nullable=True)
    rating_punctuality: Optional[int] = Field(default=None, nullable=True)
    rating_follows_instructions: Optional[int] = Field(default=None, nullable=True)
    rating_responsible: Optional[int] = Field(default=None, nullable=True)
    rating_team_player: Optional[int] = Field(default=None, nullable=True)
    rating_takes_initiative: Optional[int] = Field(default=None, nullable=True)
    wants_to_continue: Optional[bool] = Field(default=None, nullable=True)
    can_attend_wednesday: Optional[bool] = Field(default=None, nullable=True)
    leave_planned: Optional[bool] = Field(default=None, nullable=True)  # leave over next 6 months
    recommends_action: Optional[RecommendedAction] = Field(default=None, nullable=True)
    comments: Optional[str] = Field(default=None, nullable=True)
    submitted_at: datetime = Field(sa_type=UTCDateTime, nullable=False)

    # Relationships
    rotation_proposal: Optional[RotationProposal] = Relationship(back_populates="lead_feedback")


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class RotationAreaRef(SQLModel):
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    seva_area_id: Optional[str] = None


class ProposalFeedbackRead(SQLModel):
    count: int
    avg_rating: Optional[float] = None
    wants_to_continue: Optional[bool] = None
    can_attend_wednesday: Optional[bool] = None
    recommends_actions: list[RecommendedAction]
    comments: list[str]


class RotationProposalBoardRead(SQLModel):
    id: str
    rotation_cycle_id: str
    sangat_id: str
    first_name: Optional[str]
    last_name: Optional[str]
    gender: Optional[str]
    photo_url: Optional[str]
    since_year: Optional[int]
    current_area: Optional[RotationAreaRef]
    proposed_area: Optional[RotationAreaRef]
    current_seva_area_id: Optional[str]
    proposed_seva_area_id: Optional[str]
    role: Optional[str]
    proposed_role: Optional[SevaRole]
    sevadar_id: Optional[str]
    attendance_12m: int
    seva_since: Optional[str]
    seva_continuous_months: Optional[int]
    seva_on_break: bool
    age: Optional[int]
    suburb: Optional[str]
    caller_comments: list[str]
    current_seva_start_date: Optional[str]
    action: ProposalAction
    from_waitlist: bool
    waitlist_entry_id: Optional[str]
    discontinuation_reason: Optional[str]
    status: ProposalStatus
    confirmed_at: Optional[str]
    comments: Optional[str]
    feedback: Optional[ProposalFeedbackRead]


class RotationCycleCreate(SQLModel):
    centre_id: str
    category_area_id: str
    name: str
    cycle_year: int
    opens_at: Optional[date] = None
    target_close_at: Optional[date] = None
    notes: Optional[str] = None


class RotationCycleRead(SQLModel):
    id: str
    centre_id: str
    category_area_id: str
    name: str
    cycle_year: int
    status: CycleStatus
    opens_at: Optional[date]
    target_close_at: Optional[date]
    confirmed_at: Optional[date]
    notes: Optional[str]


class RotationProposalCreate(SQLModel):
    sangat_id: str
    current_seva_area_id: Optional[str] = None
    current_seva_start_date: Optional[date] = None
    proposed_seva_area_id: Optional[str] = None
    action: ProposalAction = ProposalAction.KEEP
    from_waitlist: bool = False
    waitlist_entry_id: Optional[str] = None
    discontinuation_reason: Optional[str] = None
    comments: Optional[str] = None


class RotationProposalUpdate(SQLModel):
    proposed_seva_area_id: Optional[str] = None
    proposed_role: Optional[SevaRole] = None
    action: Optional[ProposalAction] = None
    discontinuation_reason: Optional[str] = None
    comments: Optional[str] = None


class RotationProposalRead(SQLModel):
    id: str
    rotation_cycle_id: str
    sangat_id: str
    current_seva_area_id: Optional[str]
    current_seva_start_date: Optional[date]
    proposed_seva_area_id: Optional[str]
    proposed_role: Optional[SevaRole]
    action: ProposalAction
    from_waitlist: bool
    waitlist_entry_id: Optional[str]
    discontinuation_reason: Optional[str]
    status: ProposalStatus
    confirmed_by: Optional[str]
    confirmed_at: Optional[datetime]
    comments: Optional[str]


class LeadFeedbackCreate(SQLModel):
    sangat_id: str
    seva_area_id: str
    rating_attendance: Optional[int] = None
    rating_punctuality: Optional[int] = None
    rating_follows_instructions: Optional[int] = None
    rating_responsible: Optional[int] = None
    rating_team_player: Optional[int] = None
    rating_takes_initiative: Optional[int] = None
    wants_to_continue: Optional[bool] = None
    can_attend_wednesday: Optional[bool] = None
    leave_planned: Optional[bool] = None
    recommends_action: Optional[RecommendedAction] = None
    comments: Optional[str] = None
    submitted_at: datetime
