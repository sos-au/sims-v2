"""Waitlist endpoints.

GET   /waitlist                       — list waitlist entries enriched with sangat name/gender
GET   /waitlist/export                — CSV matching list filters (Spec 10 EXP-04)
POST  /waitlist                       — add a sangat person to a waitlist
GET   /waitlist/{id}                  — enriched detail (sangat person, caller, contact log)
PATCH /waitlist/{id}                  — update assigned caller / status / contact preference
POST  /waitlist/{id}/contact-attempts — log a contact attempt (Call/SMS/Email/In person)
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import extract, text
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
    require_totp_assurance,
)
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.rotation import RotationCycle, RotationProposal
from app.models.sangat import ContactPreference, GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.user import User
from app.models.waitlist import (
    ContactMethod,
    ContactOutcome,
    TransportMode,
    WaitlistContactAttempt,
    WaitlistEntry,
    WaitlistEntryCreate,
    WaitlistEntryRead,
    WaitlistStatus,
    WaitlistType,
)
from app.services import audit_service
from app.services.auth import get_effective_access
from app.services.files import photo_url as _photo_url
from app.services.identifiers import current_human_references
from app.services.people_search import apply_search
from app.services.waitlist_list_export import (
    build_waitlist_list_export,
    freeze_filter_scope,
    record_export_denied,
)

router = APIRouter(prefix="/waitlist", tags=["waitlist"])


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class WaitlistAllocation(SQLModel):
    """Signals that this waitlist entry already has a rotation proposal somewhere —
    surfaced so staff don't re-select someone who's already been brought into seva."""

    cycle_id: str
    cycle_name: str
    cycle_status: str


class WaitlistListItem(SQLModel):
    id: str
    sangat_id: str
    first_name: Optional[str]
    last_name: Optional[str]
    gender: Optional[GenderEnum]
    birth_year: Optional[int] = None
    suburb: Optional[str] = None
    contact_preference: Optional[ContactPreference] = None
    photo_url: Optional[str] = None  # /api/v1/files/{id} from the sangat person's photo, else null
    centre_id: str
    waitlist_type_id: str
    position: int
    status: WaitlistStatus
    wednesday_available: Optional[bool]
    transport_mode: Optional[TransportMode]
    original_waitlisted_at: str
    is_available: Optional[bool]
    notes: Optional[str]
    assigned_caller: Optional[str] = None
    assigned_caller_id: Optional[str] = None
    contact_count: int = 0
    allocation: Optional[WaitlistAllocation] = None


class CallerRef(SQLModel):
    id: str
    name: str


class ContactAttemptRead(SQLModel):
    id: str
    method: Optional[ContactMethod]
    outcome: Optional[ContactOutcome]
    notes: Optional[str]
    attempted_at: str  # ISO
    by_name: Optional[str]


class WaitlistDetail(SQLModel):
    # waitlist fields
    id: str
    sangat_id: str
    sangat_human_ref: Optional[str] = None
    waitlist_type_code: Optional[str] = None
    centre_id: str
    position: int
    status: WaitlistStatus
    wednesday_available: Optional[bool]
    transport_mode: Optional[TransportMode]
    has_family_dependent: Optional[bool]
    family_arrangement: Optional[str]
    planned_leave_6m: Optional[bool]
    original_waitlisted_at: str  # ISO
    is_available: Optional[bool]
    notes: Optional[str]
    removed_at: Optional[str] = None  # ISO; set when status -> REMOVED
    # sangat projection
    first_name: Optional[str]
    last_name: Optional[str]
    gender: Optional[GenderEnum]
    mobile: Optional[str]
    email: Optional[str]
    suburb: Optional[str]
    birth_year: Optional[int]
    contact_preference: Optional[ContactPreference] = None
    photo_url: Optional[str] = None  # /api/v1/files/{id} from the sangat person's photo, else null
    is_sevadar: bool
    sevadar_id: Optional[str]
    # assigned caller
    assigned_caller: Optional[CallerRef]
    # contact log (newest first)
    contact_attempts: list[ContactAttemptRead]
    allocation: Optional[WaitlistAllocation] = None


# ---------------------------------------------------------------------------
# Body schemas
# ---------------------------------------------------------------------------


class ContactAttemptCreate(SQLModel):
    method: ContactMethod
    notes: Optional[str] = None
    outcome: Optional[str] = None


class WaitlistEntryUpdate(SQLModel):
    assigned_caller_id: Optional[str] = None
    status: Optional[str] = None
    wednesday_available: Optional[bool] = None
    is_available: Optional[bool] = None
    transport_mode: Optional[str] = None
    has_family_dependent: Optional[bool] = None
    family_arrangement: Optional[str] = None
    planned_leave_6m: Optional[bool] = None
    # Lives on the linked sangat person, not the entry — callers record
    # "happy to be contacted?" answers straight from the waitlist workflow.
    contact_preference: ContactPreference = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _require_waitlist_type_for_centre(db: SessionDep, *, type_id: str, centre_id: str) -> None:
    waitlist_type = db.get(WaitlistType, type_id)
    if waitlist_type is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist type not found")
    if waitlist_type.centre_id is not None and waitlist_type.centre_id != centre_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Waitlist type and entry must belong to the same centre.",
        )


def _require_waitlist_create_relationships(db: SessionDep, body: WaitlistEntryCreate) -> None:
    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    if not centre.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Centre is inactive"
        )
    sangat = db.get(Sangat, body.sangat_id)
    if sangat is None or sangat.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    if sangat.centre_id != body.centre_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sangat person and waitlist entry must belong to the same centre.",
        )
    if sangat.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sangat person is not active.",
        )
    _require_waitlist_type_for_centre(db, type_id=body.waitlist_type_id, centre_id=body.centre_id)


def _require_assignable_caller(db: SessionDep, *, user_id: str, centre_id: str) -> None:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caller not found")
    access = get_effective_access(db, user.id)
    if not access.can_access_centre(centre_id) or "waitlist.write" not in access.permissions_for(
        centre_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Assigned caller is not authorised for this centre.",
        )


def _allocation_lookup(db, entry_ids: list[str]) -> dict[str, WaitlistAllocation]:
    """For each given waitlist_entry_id, the most recent rotation proposal (if any)
    that was created from it — one query for the whole batch, no N+1."""
    if not entry_ids:
        return {}
    rows = db.exec(
        select(RotationProposal, RotationCycle)
        .join(RotationCycle, RotationCycle.id == RotationProposal.rotation_cycle_id)
        .where(RotationProposal.waitlist_entry_id.in_(entry_ids))
        .order_by(RotationProposal.created_at.desc())
    ).all()
    lookup: dict[str, WaitlistAllocation] = {}
    for proposal, cycle in rows:
        if proposal.waitlist_entry_id in lookup:
            continue  # already have the most-recent one (rows are newest-first)
        lookup[proposal.waitlist_entry_id] = WaitlistAllocation(
            cycle_id=cycle.id, cycle_name=cycle.name, cycle_status=cycle.status.value
        )
    return lookup


def _user_name(db, user_id: Optional[str]) -> Optional[str]:
    """Resolve a user id to a display name."""
    if not user_id:
        return None
    row = db.execute(
        text("SELECT first_name, last_name, username FROM user WHERE id = :uid"),
        {"uid": user_id},
    ).first()
    if row is None:
        return None
    first, last, username = row
    name = " ".join(p for p in (first, last) if p).strip()
    return name or username


def _build_detail(db, entry: WaitlistEntry) -> WaitlistDetail:
    """Assemble the enriched WaitlistDetail for a single entry."""
    # Sangat projection via raw SQL (legacy mixed-case title enum breaks ORM load)
    mrow = db.execute(
        text(
            "SELECT m.first_name, m.last_name, m.gender, m.mobile, sd.email, sd.birth_year, "
            "sd.photo_file_id, m.contact_preference FROM sangat m "
            "LEFT JOIN sevadar sd ON sd.sangat_id = m.id AND sd.deleted_at IS NULL "
            "WHERE m.id = :sid AND m.deleted_at IS NULL"
        ),
        {"sid": entry.sangat_id},
    ).first()
    first_name = last_name = gender_raw = mobile = email = birth_year = photo_file_id = None
    contact_pref_raw = None
    if mrow is not None:
        (
            first_name,
            last_name,
            gender_raw,
            mobile,
            email,
            birth_year,
            photo_file_id,
            contact_pref_raw,
        ) = mrow

    try:
        gender = GenderEnum(gender_raw) if gender_raw else None
    except ValueError:
        gender = None

    try:
        contact_preference = ContactPreference(contact_pref_raw) if contact_pref_raw else None
    except ValueError:
        contact_preference = None

    sub_row = db.execute(
        text(
            "SELECT f.suburb FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": entry.sangat_id},
    ).first()
    suburb = sub_row[0] if sub_row else None

    sev_row = db.execute(
        text("SELECT id FROM sevadar WHERE sangat_id = :sid AND deleted_at IS NULL LIMIT 1"),
        {"sid": entry.sangat_id},
    ).first()
    sevadar_id = sev_row[0] if sev_row else None

    # Assigned caller
    assigned_caller: Optional[CallerRef] = None
    if entry.assigned_caller_id:
        cname = _user_name(db, entry.assigned_caller_id)
        if cname is not None:
            assigned_caller = CallerRef(id=entry.assigned_caller_id, name=cname)

    # Contact attempts, newest first
    attempts = db.exec(
        select(WaitlistContactAttempt)
        .where(WaitlistContactAttempt.waitlist_entry_id == entry.id)
        .order_by(WaitlistContactAttempt.attempted_at.desc())
    ).all()
    attempt_items = [
        ContactAttemptRead(
            id=a.id,
            method=a.method,
            outcome=a.outcome,
            notes=a.notes,
            attempted_at=a.attempted_at.isoformat(),
            by_name=_user_name(db, a.attempted_by),
        )
        for a in attempts
    ]

    # Gapless queue position (matches list_waitlist): rank among active entries of
    # this centre ordered by stored position. Using "< position" + 1 keeps active
    # entries 1-based and reads sensibly for a removed entry being viewed.
    from sqlmodel import func

    queue_position = (
        db.exec(
            select(func.count())
            .select_from(WaitlistEntry)
            .where(
                WaitlistEntry.centre_id == entry.centre_id,
                WaitlistEntry.deleted_at.is_(None),
                WaitlistEntry.status != WaitlistStatus.REMOVED,
                WaitlistEntry.position < entry.position,
            )
        ).one()
        + 1
    )
    sangat_human_ref = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=[entry.sangat_id],
    ).get(entry.sangat_id)
    waitlist_type = db.get(WaitlistType, entry.waitlist_type_id)

    return WaitlistDetail(
        id=entry.id,
        sangat_id=entry.sangat_id,
        sangat_human_ref=sangat_human_ref,
        waitlist_type_code=waitlist_type.code if waitlist_type else None,
        centre_id=entry.centre_id,
        position=queue_position,
        status=entry.status,
        wednesday_available=entry.wednesday_available,
        transport_mode=entry.transport_mode,
        has_family_dependent=entry.has_family_dependent,
        family_arrangement=entry.family_arrangement,
        planned_leave_6m=entry.planned_leave_6m,
        original_waitlisted_at=entry.original_waitlisted_at.isoformat(),
        is_available=entry.is_available,
        notes=entry.notes,
        removed_at=entry.removed_at.isoformat() if entry.removed_at else None,
        first_name=first_name,
        last_name=last_name,
        gender=gender,
        mobile=mobile,
        email=email,
        suburb=suburb,
        birth_year=birth_year,
        contact_preference=contact_preference,
        photo_url=_photo_url(photo_file_id if sevadar_id else None),
        is_sevadar=sevadar_id is not None,
        sevadar_id=sevadar_id,
        assigned_caller=assigned_caller,
        contact_attempts=attempt_items,
        allocation=_allocation_lookup(db, [entry.id]).get(entry.id),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


class WaitlistListResponse(SQLModel):
    total: int
    years: list[int] = []  # distinct years added, for the year filter
    birth_years: list[int] = []  # distinct sangat years-of-birth, for YOB filter
    items: list[WaitlistListItem]


@router.get(
    "",
    response_model=WaitlistListResponse,
    dependencies=[Depends(require_permission("waitlist.read"))],
)
def list_waitlist(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    waitlist_type_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    wednesday_available: bool | None = Query(default=None),
    is_available: bool | None = Query(default=None, description="Available now"),
    transport_mode: str | None = Query(default=None),
    assigned_caller_id: str | None = Query(default=None, description="Filter by assigned caller"),
    search: str | None = Query(
        default=None, max_length=100, description="Search by sangat name or phone (digits)"
    ),
    year: int | None = Query(default=None, description="Filter by year added to the waitlist"),
    birth_year: int | None = Query(default=None, description="Filter by sangat year of birth"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> WaitlistListResponse:
    from sqlmodel import func

    stmt = select(WaitlistEntry).where(WaitlistEntry.deleted_at.is_(None))

    # Restrict to the centres the user can see (national users: no restriction).
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return WaitlistListResponse(total=0, items=[])
        stmt = stmt.where(WaitlistEntry.centre_id.in_(scoped_ids))
    if waitlist_type_id is not None:
        filter_centre_id = centre_id or (
            scoped_ids[0] if scoped_ids and len(scoped_ids) == 1 else None
        )
        if filter_centre_id is not None:
            _require_waitlist_type_for_centre(
                db, type_id=waitlist_type_id, centre_id=filter_centre_id
            )
        stmt = stmt.where(WaitlistEntry.waitlist_type_id == waitlist_type_id)
    if status_filter is not None:
        stmt = stmt.where(WaitlistEntry.status == status_filter)
    else:
        # Default view = the active waitlist. Removed entries stay in the DB for
        # history but drop out of the list (and its count) unless explicitly
        # filtered for via ?status=REMOVED.
        stmt = stmt.where(WaitlistEntry.status != WaitlistStatus.REMOVED)
    if wednesday_available is not None:
        stmt = stmt.where(WaitlistEntry.wednesday_available == wednesday_available)
    if is_available is not None:
        stmt = stmt.where(WaitlistEntry.is_available == is_available)
    if transport_mode is not None:
        stmt = stmt.where(WaitlistEntry.transport_mode == transport_mode)
    if assigned_caller_id is not None:
        stmt = stmt.where(WaitlistEntry.assigned_caller_id == assigned_caller_id)
    if year is not None:
        stmt = stmt.where(extract("year", WaitlistEntry.original_waitlisted_at) == year)
    if birth_year is not None:
        stmt = stmt.where(
            WaitlistEntry.sangat_id.in_(select(Sevadar.sangat_id).where(Sevadar.birth_year == birth_year))
        )

    # Name + phone search — join sangat (1:1 via sangat_id, no fan-out) and apply
    # the shared search semantics (see app.services.people_search).
    if search:
        stmt = stmt.join(Sangat, Sangat.id == WaitlistEntry.sangat_id)
        stmt = apply_search(stmt, search, phone_cols=["mobile", "alt_phone"])

    total = db.exec(select(func.count()).select_from(stmt.subquery())).one()

    # Distinct years added (centre-scoped, ignoring the other filters) for the picker.
    year_stmt = (
        select(extract("year", WaitlistEntry.original_waitlisted_at))
        .where(WaitlistEntry.deleted_at.is_(None))
        .where(WaitlistEntry.original_waitlisted_at.is_not(None))
        .distinct()
    )
    if scoped_ids is not None:
        year_stmt = year_stmt.where(WaitlistEntry.centre_id.in_(scoped_ids))
    years = sorted({int(y) for y in db.exec(year_stmt).all() if y is not None}, reverse=True)

    # Distinct sangat years-of-birth (centre-scoped) for birth-year picker.
    by_stmt = (
        select(Sevadar.birth_year)
        .join(WaitlistEntry, WaitlistEntry.sangat_id == Sevadar.sangat_id)
        .where(WaitlistEntry.deleted_at.is_(None))
        .where(Sevadar.birth_year.is_not(None))
        .distinct()
    )
    if scoped_ids is not None:
        by_stmt = by_stmt.where(WaitlistEntry.centre_id.in_(scoped_ids))
    birth_years = sorted({int(b) for b in db.exec(by_stmt).all() if b is not None}, reverse=True)

    stmt = stmt.order_by(WaitlistEntry.position).offset(offset).limit(limit)
    entries = db.exec(stmt).all()

    # Build sangat lookup using raw SQL to avoid legacy title enum issues
    entry_sangat_ids = [e.sangat_id for e in entries]
    sangat_lookup: dict[str, tuple] = {}
    suburb_lookup: dict[str, str | None] = {}
    if entry_sangat_ids:
        placeholders = ",".join(f"'{sid}'" for sid in entry_sangat_ids)
        mrows = db.execute(
            text(
                f"SELECT m.id, m.first_name, m.last_name, m.gender, sd.birth_year, "
                f"sd.photo_file_id, "
                f"EXISTS (SELECT 1 FROM sevadar sv WHERE sv.sangat_id = m.id "
                f"AND sv.deleted_at IS NULL) AS is_sevadar, "
                f"m.contact_preference "
                f"FROM sangat m LEFT JOIN sevadar sd ON sd.sangat_id = m.id "
                f"AND sd.deleted_at IS NULL "
                f"WHERE m.deleted_at IS NULL AND m.id IN ({placeholders})"
            )
        ).all()
        for mrow in mrows:
            sangat_lookup[mrow[0]] = (
                mrow[1],
                mrow[2],
                mrow[3],
                mrow[4],
                mrow[5],
                bool(mrow[6]),
                mrow[7],
            )
        srows = db.execute(
            text(
                f"SELECT fm.sangat_id, f.suburb FROM family_sangat fm "
                f"JOIN family f ON f.id = fm.family_id "
                f"WHERE fm.sangat_id IN ({placeholders})"
            )
        ).all()
        for srow in srows:
            suburb_lookup[srow[0]] = srow[1]

    # Batch the real contact-attempt counts (the "tries" shown in the list) so logging
    # an attempt on the detail page is reflected here — not the stale legacy notes prefix.
    entry_ids = [e.id for e in entries]
    allocation_lookup = _allocation_lookup(db, entry_ids)
    contact_counts: dict[str, int] = {}
    caller_lookup: dict[str, str] = {}
    if entry_ids:
        eph = ",".join(f"'{eid}'" for eid in entry_ids)
        crows = db.execute(
            text(
                f"SELECT waitlist_entry_id, COUNT(*) FROM waitlist_contact_attempt "
                f"WHERE waitlist_entry_id IN ({eph}) GROUP BY waitlist_entry_id"
            )
        ).all()
        for crow in crows:
            contact_counts[crow[0]] = crow[1]

        caller_ids = {e.assigned_caller_id for e in entries if e.assigned_caller_id}
        if caller_ids:
            cph = ",".join(f"'{cid}'" for cid in caller_ids)
            urows = db.execute(
                text(f"SELECT id, first_name, last_name, username FROM user WHERE id IN ({cph})")
            ).all()
            for urow in urows:
                name = " ".join(p for p in (urow[1], urow[2]) if p).strip() or urow[3]
                caller_lookup[urow[0]] = name

    # Gapless queue position: the displayed "#" is the entry's rank among the
    # active (non-removed) entries of its centre, ordered by the stored position.
    # The stored `position` keeps its original value, so removed entries otherwise
    # leave holes (e.g. removing #1 makes the list start at #2). Computed at read
    # time so it self-heals for existing gaps without mutating rows.
    from bisect import bisect_right

    rank_stmt = select(WaitlistEntry.centre_id, WaitlistEntry.position).where(
        WaitlistEntry.deleted_at.is_(None),
        WaitlistEntry.status != WaitlistStatus.REMOVED,
    )
    if scoped_ids is not None:
        rank_stmt = rank_stmt.where(WaitlistEntry.centre_id.in_(scoped_ids))
    active_positions: dict[str, list[int]] = {}
    for cid, pos in db.exec(rank_stmt).all():
        active_positions.setdefault(cid, []).append(pos)
    for arr in active_positions.values():
        arr.sort()

    def _queue_rank(e: WaitlistEntry) -> int:
        return bisect_right(active_positions.get(e.centre_id, []), e.position)

    items: list[WaitlistListItem] = []
    for entry in entries:
        minfo = sangat_lookup.get(entry.sangat_id, (None, None, None, None, None, False, None))
        (
            first_name,
            last_name,
            gender_raw,
            birth_year,
            photo_file_id,
            is_sevadar,
            contact_pref_raw,
        ) = minfo
        try:
            gender = GenderEnum(gender_raw) if gender_raw else None
        except ValueError:
            gender = None
        try:
            contact_preference = ContactPreference(contact_pref_raw) if contact_pref_raw else None
        except ValueError:
            contact_preference = None

        items.append(
            WaitlistListItem(
                id=entry.id,
                sangat_id=entry.sangat_id,
                first_name=first_name,
                last_name=last_name,
                gender=gender,
                birth_year=birth_year,
                suburb=suburb_lookup.get(entry.sangat_id),
                contact_preference=contact_preference,
                photo_url=_photo_url(photo_file_id if is_sevadar else None),
                centre_id=entry.centre_id,
                waitlist_type_id=entry.waitlist_type_id,
                position=_queue_rank(entry),
                status=entry.status,
                wednesday_available=entry.wednesday_available,
                transport_mode=entry.transport_mode,
                original_waitlisted_at=entry.original_waitlisted_at.isoformat(),
                is_available=entry.is_available,
                notes=entry.notes,
                assigned_caller=caller_lookup.get(entry.assigned_caller_id),
                assigned_caller_id=entry.assigned_caller_id,
                contact_count=contact_counts.get(entry.id, 0),
                allocation=allocation_lookup.get(entry.id),
            )
        )

    return WaitlistListResponse(total=total, years=years, birth_years=birth_years, items=items)


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV waitlist changelist export",
        }
    },
)
def export_waitlist_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    centre_id: str | None = Query(default=None),
    waitlist_type_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    wednesday_available: bool | None = Query(default=None),
    is_available: bool | None = Query(default=None, description="Available now"),
    transport_mode: str | None = Query(default=None),
    assigned_caller_id: str | None = Query(default=None, description="Filter by assigned caller"),
    search: str | None = Query(
        default=None, max_length=100, description="Search by sangat name or phone (digits)"
    ),
    year: int | None = Query(default=None, description="Filter by year added to the waitlist"),
    birth_year: int | None = Query(default=None, description="Filter by sangat year of birth"),
    limit: int = Query(default=10000, ge=1, le=10000),
) -> Response:
    """Export waitlist entries matching the list filters (Spec 10 EXP-04)."""
    filter_kwargs = {
        "centre_id": centre_id,
        "waitlist_type_id": waitlist_type_id,
        "status": status_filter,
        "wednesday_available": wednesday_available,
        "is_available": is_available,
        "transport_mode": transport_mode,
        "assigned_caller_id": assigned_caller_id,
        "search": search,
        "year": year,
        "birth_year": birth_year,
        "limit": limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "waitlist.export", centre_id)
    except HTTPException:
        audit_centres = (
            {centre_id}
            if centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=(
                centre_id
                if centre_id is not None and db.get(Centre, centre_id) is not None
                else None
            ),
            filter_scope=freeze_filter_scope(
                allowed_centres=audit_centres,
                **filter_kwargs,
            ),
            reason="waitlist.export",
        )
        raise

    if centre_id is not None and db.get(Centre, centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                allowed_centres={centre_id},
                **filter_kwargs,
            ),
            reason="invalid_centre",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="centre_id not found.",
        )

    def record_totp_denial() -> None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=centre_id,
            filter_scope=freeze_filter_scope(
                allowed_centres=None if scoped is None else set(scoped),
                **filter_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="waitlist.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_waitlist_list_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id_for_audit=centre_id,
            **filter_kwargs,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    generated = result.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires = result.stream_expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "X-Checksum-SHA256": result.checksum_sha256,
            "X-Generated-At": generated,
            "X-Generation-Id": result.generation_id,
            "X-Classification": result.classification,
            "X-Stream-Expires-At": expires,
            "X-Filter-Scope": json.dumps(result.filter_scope, sort_keys=True),
        },
    )


@router.post(
    "",
    response_model=WaitlistEntryRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("waitlist.write"))],
)
def add_to_waitlist(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: WaitlistEntryCreate
) -> WaitlistEntryRead:
    assert_centre_access(access, body.centre_id)
    _require_waitlist_create_relationships(db, body)
    entry = WaitlistEntry(
        **body.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(entry)
    db.flush()
    audit_service.record_registered(
        db,
        action="waitlist.create",
        entity_type="waitlist_entry",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=entry.centre_id,
        field="sangat_id",
        old_value=None,
        new_value=entry.sangat_id,
    )
    db.commit()
    db.refresh(entry)
    return WaitlistEntryRead.model_validate(entry, from_attributes=True)


@router.get(
    "/{entry_id}",
    response_model=WaitlistDetail,
    dependencies=[Depends(require_permission("waitlist.read"))],
)
def get_waitlist_entry(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, entry_id: str
) -> WaitlistDetail:
    entry = db.get(WaitlistEntry, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Waitlist entry not found",
        )
    assert_centre_access(access, entry.centre_id)
    return _build_detail(db, entry)


@router.post(
    "/{entry_id}/contact-attempts",
    response_model=ContactAttemptRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("waitlist.write"))],
)
def log_contact_attempt(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
    body: ContactAttemptCreate,
) -> ContactAttemptRead:
    entry = db.get(WaitlistEntry, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Waitlist entry not found",
        )
    assert_centre_access(access, entry.centre_id)

    outcome: Optional[ContactOutcome] = None
    if body.outcome:
        try:
            outcome = ContactOutcome(body.outcome)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid outcome: {body.outcome}",
            )

    attempt = WaitlistContactAttempt(
        waitlist_entry_id=entry.id,
        attempted_at=utc_now(),
        attempted_by=current_user.id,
        method=body.method,
        outcome=outcome,
        notes=body.notes,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(attempt)
    db.flush()
    audit_service.record_registered(
        db,
        action="waitlist.contact_attempt",
        entity_type="waitlist_entry",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=entry.centre_id,
        field="outcome",
        old_value=None,
        new_value=outcome,
        reason=body.method,
    )
    db.commit()
    db.refresh(attempt)

    return ContactAttemptRead(
        id=attempt.id,
        method=attempt.method,
        outcome=attempt.outcome,
        notes=attempt.notes,
        attempted_at=attempt.attempted_at.isoformat(),
        by_name=_user_name(db, attempt.attempted_by),
    )


@router.patch(
    "/{entry_id}",
    response_model=WaitlistDetail,
    dependencies=[Depends(require_permission("waitlist.write"))],
)
def update_waitlist_entry(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
    body: WaitlistEntryUpdate,
) -> WaitlistDetail:
    entry = db.get(WaitlistEntry, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Waitlist entry not found",
        )
    assert_centre_access(access, entry.centre_id)

    data = body.model_dump(exclude_unset=True)
    old_status = entry.status
    audit_before = {
        "assigned_caller_id": entry.assigned_caller_id,
        "transport_mode": entry.transport_mode,
        "wednesday_available": entry.wednesday_available,
        "is_available": entry.is_available,
        "has_family_dependent": entry.has_family_dependent,
        "family_arrangement": entry.family_arrangement,
        "planned_leave_6m": entry.planned_leave_6m,
    }

    if "assigned_caller_id" in data:
        if data["assigned_caller_id"] is not None:
            _require_assignable_caller(
                db,
                user_id=data["assigned_caller_id"],
                centre_id=entry.centre_id,
            )
        entry.assigned_caller_id = data["assigned_caller_id"]  # may be None to clear

    if "status" in data and data["status"] is not None:
        try:
            new_status = WaitlistStatus(data["status"])
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {data['status']}",
            )
        # Stamp the removal time when crossing into REMOVED; clear it on restore so
        # an accidentally-removed sangat person reads as active again.
        if new_status == WaitlistStatus.REMOVED and entry.status != WaitlistStatus.REMOVED:
            entry.removed_at = utc_now()
        elif new_status != WaitlistStatus.REMOVED:
            entry.removed_at = None
        entry.status = new_status

    if "transport_mode" in data:
        tm = data["transport_mode"]
        if tm in (None, ""):
            entry.transport_mode = None
        else:
            try:
                entry.transport_mode = TransportMode(tm)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid transport mode: {tm}",
                )

    for field in (
        "wednesday_available",
        "is_available",
        "has_family_dependent",
        "family_arrangement",
        "planned_leave_6m",
    ):
        if field in data:
            setattr(entry, field, data[field])

    # Contact preference lives on the linked sangat person; written via raw SQL
    # like sangat.py (the legacy mixed-case ``title`` enum breaks ORM loads) and
    # audited as a sangat field change, not a waitlist_entry one.
    if "contact_preference" in data:
        if data["contact_preference"] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="contact_preference must be YES, NO or UNSPECIFIED",
            )
        try:
            new_pref = ContactPreference(data["contact_preference"])
        except TypeError, ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="contact_preference must be YES, NO or UNSPECIFIED",
            )
        pref_row = db.execute(
            text(
                "SELECT centre_id, contact_preference FROM sangat "
                "WHERE id = :sid AND deleted_at IS NULL"
            ),
            {"sid": entry.sangat_id},
        ).first()
        if pref_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found"
            )
        if pref_row[0] != entry.centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Sangat person and waitlist entry must belong to the same centre.",
            )
        old_pref = pref_row[1]
        if old_pref != new_pref.value:
            updated = db.execute(
                text(
                    "UPDATE sangat SET contact_preference = :cp, updated_by = :uid, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = :sid "
                    "AND centre_id = :cid AND deleted_at IS NULL "
                    "AND contact_preference = :old_cp"
                ),
                {
                    "cp": new_pref.value,
                    "uid": current_user.id,
                    "sid": entry.sangat_id,
                    "cid": entry.centre_id,
                    "old_cp": old_pref,
                },
            )
            if updated.rowcount != 1:
                current_pref = db.execute(
                    text(
                        "SELECT contact_preference FROM sangat "
                        "WHERE id = :sid AND centre_id = :cid AND deleted_at IS NULL"
                    ),
                    {"sid": entry.sangat_id, "cid": entry.centre_id},
                ).scalar_one_or_none()
                if current_pref != new_pref.value:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Contact preference changed. Retry this update.",
                    )
            else:
                audit_service.record_field_changes(
                    db,
                    entity_type="sangat",
                    entity_id=entry.sangat_id,
                    actor_id=current_user.id,
                    centre_id=entry.centre_id,
                    before={"contact_preference": old_pref},
                    after={"contact_preference": new_pref.value},
                    action="sangat.update",
                )

    entry.updated_by = current_user.id
    db.add(entry)

    if entry.status != old_status:
        audit_service.record_registered(
            db,
            action="waitlist.status_update",
            entity_type="waitlist_entry",
            entity_id=entry.id,
            actor_id=current_user.id,
            centre_id=entry.centre_id,
            field="status",
            old_value=old_status,
            new_value=entry.status,
        )

    audit_after = {
        "assigned_caller_id": entry.assigned_caller_id,
        "transport_mode": entry.transport_mode,
        "wednesday_available": entry.wednesday_available,
        "is_available": entry.is_available,
        "has_family_dependent": entry.has_family_dependent,
        "family_arrangement": entry.family_arrangement,
        "planned_leave_6m": entry.planned_leave_6m,
    }
    audit_service.record_field_changes(
        db,
        entity_type="waitlist_entry",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=entry.centre_id,
        before=audit_before,
        after=audit_after,
        action="waitlist.update",
    )

    db.commit()
    db.refresh(entry)

    return _build_detail(db, entry)
