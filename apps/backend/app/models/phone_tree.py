"""Phone-tree campaign, team, caller, assignment and upload models."""

from datetime import datetime
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from sqlmodel import Field, Relationship, SQLModel, UniqueConstraint

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class PhoneTreeCampaignStatus(str, Enum):
    DRAFT = "DRAFT"
    GENERATED = "GENERATED"
    PARTIAL = "PARTIAL"
    COMPLETE = "COMPLETE"
    ARCHIVED = "ARCHIVED"


class PhoneTreeCampaign(AuditBase, table=True):
    __tablename__ = "phone_tree_campaign"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=200, nullable=False)
    status: PhoneTreeCampaignStatus = Field(
        default=PhoneTreeCampaignStatus.DRAFT, nullable=False, index=True
    )
    source_filters_json: str = Field(default="{}", sa_column=sa.Column(sa.Text(), nullable=False))
    generated_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    teams: list["PhoneTreeTeam"] = Relationship(back_populates="campaign")
    assignments: list["PhoneTreeAssignment"] = Relationship(back_populates="campaign")
    uploads: list["PhoneTreeUpload"] = Relationship(back_populates="campaign")


class PhoneTreeTeam(AuditBase, table=True):
    __tablename__ = "phone_tree_team"
    __table_args__ = (
        UniqueConstraint("campaign_id", "position", name="uq_phone_tree_team_position"),
    )

    campaign_id: str = Field(
        foreign_key="phone_tree_campaign.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=120, nullable=False)
    team_leader_name: str = Field(max_length=200, nullable=False)
    position: int = Field(default=0, nullable=False)

    campaign: Optional[PhoneTreeCampaign] = Relationship(back_populates="teams")
    callers: list["PhoneTreeCaller"] = Relationship(back_populates="team")


class PhoneTreeCaller(AuditBase, table=True):
    __tablename__ = "phone_tree_caller"
    __table_args__ = (
        UniqueConstraint("team_id", "position", name="uq_phone_tree_caller_position"),
    )

    team_id: str = Field(
        foreign_key="phone_tree_team.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=200, nullable=False)
    position: int = Field(default=0, nullable=False)
    file_name: str = Field(max_length=255, nullable=False)
    password_ciphertext: str = Field(sa_column=sa.Column(sa.Text(), nullable=False))

    team: Optional[PhoneTreeTeam] = Relationship(back_populates="callers")
    assignments: list["PhoneTreeAssignment"] = Relationship(back_populates="caller")


class PhoneTreeAssignment(AuditBase, table=True):
    __tablename__ = "phone_tree_assignment"
    __table_args__ = (
        UniqueConstraint("campaign_id", "sangat_id", name="uq_phone_tree_campaign_sangat"),
        UniqueConstraint("caller_id", "list_order", name="uq_phone_tree_caller_order"),
    )

    campaign_id: str = Field(
        foreign_key="phone_tree_campaign.id", max_length=36, nullable=False, index=True
    )
    team_id: str = Field(
        foreign_key="phone_tree_team.id", max_length=36, nullable=False, index=True
    )
    caller_id: str = Field(
        foreign_key="phone_tree_caller.id", max_length=36, nullable=False, index=True
    )
    sangat_id: str = Field(foreign_key="sangat.id", max_length=36, nullable=False, index=True)
    list_order: int = Field(nullable=False)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    mobile: Optional[str] = Field(default=None, max_length=20)
    suburb: Optional[str] = Field(default=None, max_length=100)
    phone_call_status: Optional[str] = Field(default=None, max_length=120, index=True)
    management_response_required: Optional[bool] = Field(default=None, nullable=True)
    language_callback_required: Optional[bool] = Field(default=None, nullable=True)
    additional_comments: Optional[str] = Field(
        default=None, sa_column=sa.Column(sa.Text(), nullable=True)
    )
    imported_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    imported_filename: Optional[str] = Field(default=None, max_length=255)

    campaign: Optional[PhoneTreeCampaign] = Relationship(back_populates="assignments")
    caller: Optional[PhoneTreeCaller] = Relationship(back_populates="assignments")


class PhoneTreeUpload(AuditBase, table=True):
    __tablename__ = "phone_tree_upload"

    campaign_id: str = Field(
        foreign_key="phone_tree_campaign.id", max_length=36, nullable=False, index=True
    )
    filename: str = Field(max_length=255, nullable=False)
    content_hash: str = Field(max_length=64, nullable=False, index=True)
    imported_rows: int = Field(default=0, nullable=False)
    rejected_rows: int = Field(default=0, nullable=False)
    uploaded_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    uploaded_by_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)

    campaign: Optional[PhoneTreeCampaign] = Relationship(back_populates="uploads")


class PhoneTreeCallerInput(SQLModel):
    name: str = Field(min_length=1, max_length=200)


class PhoneTreeTeamInput(SQLModel):
    name: str = Field(min_length=1, max_length=120)
    team_leader_name: str = Field(min_length=1, max_length=200)
    callers: list[PhoneTreeCallerInput]


class PhoneTreeSourceFilters(SQLModel):
    search: Optional[str] = Field(default=None, max_length=100)
    filter: str = Field(default="all", regex="^(all|sevadars|non_sevadars)$")
    gender: Optional[str] = Field(default=None, regex="^(M|F|O|U)$")
    status: Optional[str] = Field(default=None, max_length=30)
    suburb: Optional[str] = Field(default=None, max_length=100)
    on_waitlist: Optional[bool] = None
    contactable: Optional[bool] = None
    one_per_family: bool = False


class PhoneTreeCampaignCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    sangat_ids: list[str] = Field(default_factory=list)
    source_filters: PhoneTreeSourceFilters = Field(default_factory=PhoneTreeSourceFilters)
    teams: list[PhoneTreeTeamInput]
