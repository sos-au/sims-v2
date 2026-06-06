"""Waitlist endpoints.

GET  /waitlist       — list waitlist entries enriched with member name/gender
POST /waitlist       — add a member to a waitlist
GET  /waitlist/{id}  — get a single waitlist entry with restrictions and contact attempts
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import text
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep
from app.models.member import GenderEnum, Member
from app.models.waitlist import (
    TransportMode,
    WaitlistEntry,
    WaitlistEntryCreate,
    WaitlistEntryRead,
    WaitlistStatus,
)

router = APIRouter(prefix="/waitlist", tags=["waitlist"])


# ---------------------------------------------------------------------------
# Response schema
# ---------------------------------------------------------------------------


class WaitlistListItem(SQLModel):
    id: str
    member_id: str
    first_name: Optional[str]
    last_name: Optional[str]
    gender: Optional[GenderEnum]
    centre_id: str
    waitlist_type_id: str
    position: int
    status: WaitlistStatus
    wednesday_available: Optional[bool]
    transport_mode: Optional[TransportMode]
    original_waitlisted_at: str
    is_available: Optional[bool]
    notes: Optional[str]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("", response_model=list[WaitlistListItem])
def list_waitlist(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    centre_id: str | None = Query(default=None),
    waitlist_type_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> list[WaitlistListItem]:
    stmt = select(WaitlistEntry).where(WaitlistEntry.deleted_at.is_(None))

    if centre_id is not None:
        stmt = stmt.where(WaitlistEntry.centre_id == centre_id)
    if waitlist_type_id is not None:
        stmt = stmt.where(WaitlistEntry.waitlist_type_id == waitlist_type_id)
    if status_filter is not None:
        stmt = stmt.where(WaitlistEntry.status == status_filter)

    stmt = stmt.order_by(WaitlistEntry.position).offset(offset).limit(limit)
    entries = db.exec(stmt).all()

    # Build member lookup using raw SQL to avoid legacy title enum issues
    entry_member_ids = [e.member_id for e in entries]
    member_lookup: dict[str, tuple] = {}
    if entry_member_ids:
        placeholders = ",".join(f"'{mid}'" for mid in entry_member_ids)
        mrows = db.execute(
            text(f"SELECT id, first_name, last_name, gender FROM member WHERE id IN ({placeholders})")
        ).all()
        for mrow in mrows:
            member_lookup[mrow[0]] = (mrow[1], mrow[2], mrow[3])

    items: list[WaitlistListItem] = []
    for entry in entries:
        minfo = member_lookup.get(entry.member_id, (None, None, None))
        first_name, last_name, gender_raw = minfo
        try:
            gender = GenderEnum(gender_raw) if gender_raw else None
        except ValueError:
            gender = None

        items.append(
            WaitlistListItem(
                id=entry.id,
                member_id=entry.member_id,
                first_name=first_name,
                last_name=last_name,
                gender=gender,
                centre_id=entry.centre_id,
                waitlist_type_id=entry.waitlist_type_id,
                position=entry.position,
                status=entry.status,
                wednesday_available=entry.wednesday_available,
                transport_mode=entry.transport_mode,
                original_waitlisted_at=entry.original_waitlisted_at.isoformat(),
                is_available=entry.is_available,
                notes=entry.notes,
            )
        )

    return items


@router.post("", response_model=WaitlistEntryRead, status_code=status.HTTP_201_CREATED)
def add_to_waitlist(
    *, db: SessionDep, current_user: CurrentUser, body: WaitlistEntryCreate
) -> WaitlistEntryRead:
    entry = WaitlistEntry(
        **body.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return WaitlistEntryRead.model_validate(entry, from_attributes=True)


@router.get("/{entry_id}", response_model=WaitlistEntryRead)
def get_waitlist_entry(
    *, db: SessionDep, current_user: CurrentUser, entry_id: str
) -> WaitlistEntryRead:
    entry = db.get(WaitlistEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found")
    return WaitlistEntryRead.model_validate(entry, from_attributes=True)
