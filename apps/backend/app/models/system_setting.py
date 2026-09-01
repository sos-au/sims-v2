"""Application-wide non-personal settings."""

from sqlalchemy import CheckConstraint
from sqlmodel import Field

from app.models.base import AuditBase


class SystemSetting(AuditBase, table=True):
    __tablename__ = "system_setting"
    __table_args__ = (
        CheckConstraint(
            "value_int >= 0 AND value_int <= 100", name="ck_system_setting_value_int_range"
        ),
    )

    key: str = Field(max_length=100, unique=True, nullable=False, index=True)
    value_int: int = Field(nullable=False)
