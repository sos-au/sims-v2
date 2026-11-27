"""Planner review contracts. Only a ready row contains a confirmation token."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.tour_allocation import Ref

MatchStatus = Literal[
    "ready", "linked", "incomplete", "no_match", "possible", "ambiguous", "sangat_only", "conflict"
]


class TourContactProfile(BaseModel):
    sevadar_id: str
    display_name: str
    centre_name: str


class TourContactMatchRow(BaseModel):
    submission_id: str
    reference: str
    first_name: str | None
    last_name: str | None
    phone_number: str | None
    status: MatchStatus
    reason: str
    match: TourContactProfile | None
    review_token: str | None


class TourContactMatchPreview(BaseModel):
    location: str
    rows: list[TourContactMatchRow]


class TourContactMatchPair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submission_id: Ref
    sevadar_id: Ref
    review_token: Annotated[str, Field(pattern="^[0-9a-f]{64}$", min_length=64, max_length=64)]


class TourContactMatchConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    location: str = Field(min_length=1, max_length=64)
    pairs: list[TourContactMatchPair] = Field(min_length=1, max_length=5000)


class TourContactMatchResult(BaseModel):
    confirmed: int
