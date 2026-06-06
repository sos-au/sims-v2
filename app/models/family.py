"""Family and FamilyMember models — a household grouping of Members."""

from typing import Optional

from sqlmodel import Field, SQLModel

from app.models.base import AuditBase
from app.models.centre import AustralianState


class Family(AuditBase, table=True):
    __tablename__ = "family"

    centre_id: Optional[str] = Field(
        default=None,
        foreign_key="centre.id",
        max_length=36,
        nullable=True,
        index=True,
    )
    suburb: Optional[str] = Field(default=None, max_length=100, nullable=True)
    state: Optional[AustralianState] = Field(default=None, nullable=True)
    postcode: Optional[str] = Field(default=None, max_length=4, nullable=True)
    comments: Optional[str] = Field(default=None, nullable=True)


class FamilyMember(AuditBase, table=True):
    __tablename__ = "family_member"

    family_id: str = Field(
        foreign_key="family.id",
        max_length=36,
        nullable=False,
        index=True,
    )
    member_id: str = Field(
        foreign_key="member.id",
        max_length=36,
        nullable=False,
        index=True,
        unique=True,  # one family per member (UNIQUE constraint)
        sa_column_kwargs={"name": "member_id"},
    )
    relationship: Optional[str] = Field(default=None, max_length=30, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class FamilyMemberItem(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_sevadar: bool
    relationship: Optional[str] = None


class FamilyItem(SQLModel):
    id: str
    suburb: Optional[str] = None
    state: Optional[AustralianState] = None
    postcode: Optional[str] = None
    centre_id: Optional[str] = None
    member_count: int
    sevadar_count: int
    members: list[FamilyMemberItem] = []
