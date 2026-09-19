"""Family and FamilySangat models — a household grouping of Sangat people."""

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
    phone_tree_file_id: Optional[str] = Field(
        default=None,
        foreign_key="file.id",
        max_length=36,
        nullable=True,
        index=True,
    )


class FamilySangat(AuditBase, table=True):
    __tablename__ = "family_sangat"

    family_id: str = Field(
        foreign_key="family.id",
        max_length=36,
        nullable=False,
        index=True,
    )
    sangat_id: str = Field(
        foreign_key="sangat.id",
        max_length=36,
        nullable=False,
        index=True,
        unique=True,  # one family per sangat person (UNIQUE constraint)
        sa_column_kwargs={"name": "sangat_id"},
    )
    relationship: Optional[str] = Field(default=None, max_length=30, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class FamilySangatItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    mobile: Optional[str] = None
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    relationship: Optional[str] = None


class PhoneTreeFileRead(SQLModel):
    file_id: str
    original_filename: Optional[str] = None
    size_bytes: int
    uploaded_at: str
    url: str


class FamilyItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    suburb: Optional[str] = None
    state: Optional[AustralianState] = None
    postcode: Optional[str] = None
    centre_id: Optional[str] = None
    sangat_count: int
    sevadar_count: int
    sangats: list[FamilySangatItem] = []
    phone_tree: Optional[PhoneTreeFileRead] = None
