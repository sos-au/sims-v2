"""The national feed configuration. The storage row is never an API schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr
from pydantic import Field as ApiField
from sqlalchemy import CheckConstraint, Text
from sqlmodel import Field, SQLModel

from app.core.config import TOUR_EOI_INTERVAL_MAX_MINUTES, TOUR_EOI_INTERVAL_MIN_MINUTES


class TourEoiFeedSettings(SQLModel, table=True):
    __tablename__ = "tour_eoi_feed_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_tour_eoi_feed_singleton"),)

    id: int = Field(default=1, primary_key=True)
    version: int = Field(nullable=False)
    api_url: str = Field(max_length=512)
    encrypted_key: str | None = Field(default=None, max_length=512, repr=False)
    location_centres: str = Field(sa_type=Text)
    legacy_location: str = Field(max_length=64)
    legacy_centre_code: str = Field(max_length=10)
    scope_legacy: bool
    include_guests: bool
    sync_enabled: bool
    interval_minutes: int


class TourEoiLocationMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    location: str
    centre_code: str


class TourEoiSettingsRead(BaseModel):
    revision: int
    api_url: str
    has_api_key: bool
    location_centres: list[TourEoiLocationMapping]
    include_guests: bool
    sync_enabled: bool
    interval_minutes: int
    source: Literal["deployment", "database"]


class TourEoiSettingsWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    expected_revision: int | None = ApiField(default=None, ge=0)
    api_url: str = ApiField(max_length=512)
    # Omitted means keep; null is not a synonym for an intentional removal.
    api_key: SecretStr = ApiField(default_factory=lambda: SecretStr(""), repr=False, exclude=True)
    clear_api_key: bool = False
    location_centres: list[TourEoiLocationMapping] = ApiField(min_length=1, max_length=100)
    include_guests: bool
    sync_enabled: bool
    interval_minutes: int = ApiField(
        ge=TOUR_EOI_INTERVAL_MIN_MINUTES, le=TOUR_EOI_INTERVAL_MAX_MINUTES
    )
