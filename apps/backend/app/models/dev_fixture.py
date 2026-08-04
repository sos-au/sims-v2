"""Durable marker for generated demo fixture datasets."""

from datetime import datetime

from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime


class DevFixtureMarker(SQLModel, table=True):
    __tablename__ = "dev_fixture_marker"

    id: str = Field(primary_key=True, max_length=36)
    marker: str = Field(max_length=64, nullable=False, unique=True)
    seed_version: str = Field(max_length=64, nullable=False)
    created_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
