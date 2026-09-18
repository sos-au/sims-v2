"""The single centre that owns one database."""

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditBase


class DatabaseCentre(AuditBase, table=True):
    """The centre that owns this database. Exactly one row is allowed."""

    __tablename__ = "database_centre"
    __table_args__ = (
        CheckConstraint("singleton = 1", name="ck_database_centre_singleton"),
        UniqueConstraint("singleton", name="uq_database_centre_singleton"),
    )

    singleton: int = Field(default=1, nullable=False)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
