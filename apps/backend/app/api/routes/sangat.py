"""Sangat endpoints — sangat read + write views.

GET   /sangat             — paginated sangat list with sevadar and family enrichment
POST  /sangat             — create a new sangat person (optionally with a primary address)
GET   /sangat/{id}        — sangat detail including household
PATCH /sangat/{id}        — update an existing sangat person's contact / status fields
GET   /families           — family list with sangat roster
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import model_validator
from sqlalchemy import text
from sqlmodel import Field, SQLModel

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.core.config import settings
from app.core.time import centre_today, utc_now_naive
from app.models.base import new_uuid
from app.models.centre import AustralianState
from app.models.sangat import (
    ContactPreference,
    GenderEnum,
    Sangat,
    SangatStatus,
    TitleEnum,
)
from app.services import audit_service
from app.services.files import clear_sangat_photo, set_sangat_photo
from app.services.files import photo_url as _photo_url
from app.services.identifiers import allocate_human_reference_for_request
from app.services.people_search import build_search_clauses

router = APIRouter(prefix="/sangat", tags=["sangat"])

# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class SangatListItem(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None  # "M" | "F" | "O" | "U" | null
    mobile: Optional[str] = None
    status: str
    suburb: Optional[str] = None  # from primary sangat_address
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    seva_area: Optional[str] = None  # "Category · Area" for active non-noise seva
    family_id: Optional[str] = None
    family_label: Optional[str] = None  # the family's UUID (its identity)
    age: Optional[int] = None  # current year - sangat.birth_year
    photo_url: Optional[str] = None  # /api/v1/files/{id} for the current photo, else null


class SangatListResponse(SQLModel):
    total: int
    items: list[SangatListItem]


class HouseholdSangat(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_sevadar: bool


class SangatDetail(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    title: Optional[str] = None
    middle_name: Optional[str] = None
    gender: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    alt_phone: Optional[str] = None
    status: str
    suburb: Optional[str] = None
    contact_preference: Optional[str] = None
    comments: Optional[str] = None
    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    seva_area: Optional[str] = None
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    age: Optional[int] = None
    on_waitlist: bool = False
    waitlist_entry_id: Optional[str] = None
    photo_url: Optional[str] = None  # /api/v1/files/{id} for the current photo, else null
    household: list[HouseholdSangat] = []


class HeadshotCrop(SQLModel):
    x: float = Field(default=0, ge=0, le=1)
    y: float = Field(default=0, ge=0, le=1)
    width: float = Field(default=1, gt=0, le=1)
    height: float = Field(default=1, gt=0, le=1)

    @model_validator(mode="after")
    def validate_bounds(self) -> "HeadshotCrop":
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("Crop rectangle is outside image bounds.")
        return self


def _headshot_crop_from_form(
    x: Annotated[float, Form(ge=0, le=1)] = 0,
    y: Annotated[float, Form(ge=0, le=1)] = 0,
    width: Annotated[float, Form(gt=0, le=1)] = 1,
    height: Annotated[float, Form(gt=0, le=1)] = 1,
) -> HeadshotCrop:
    if x + width > 1 or y + height > 1:
        raise HTTPException(status_code=422, detail="Crop rectangle is outside image bounds.")
    return HeadshotCrop(x=x, y=y, width=width, height=height)


class SangatUpdate(SQLModel):
    """Editable fields on a sangat person (contact + status + suburb).

    All optional — only fields present in the request are updated. Mirrors
    SevadarUpdate in sevadars.py. Sangat columns are written via raw SQL (the
    legacy mixed-case ``title`` enum breaks ORM Sangat loads); ``suburb`` maps
    onto the sangat person's primary sangat_address row.
    """

    first_name: Optional[str] = None
    last_name: Optional[str] = None
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    email: Optional[str] = None
    status: Optional[str] = None
    comments: Optional[str] = None
    contact_preference: Optional[str] = None
    suburb: Optional[str] = None
    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None
    # Tick the seva waitlist on/off for this sangat person (SATSANG, centre's
    # default waitlist). True ensures an entry exists; False soft-removes it.
    on_waitlist: Optional[bool] = None


class SangatCreate2(SQLModel):
    """Create a brand-new sangat person (Add sangat form).

    Named ``SangatCreate2`` to avoid clashing with ``SangatCreate`` in
    app.models.sangat. Mirrors SevadarRegister in sevadars.py but without the
    sevadar half — a plain sangat person, optionally with a primary suburb.
    """

    centre_id: str
    first_name: str
    last_name: Optional[str] = None
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    email: Optional[str] = None
    suburb: Optional[str] = None
    contact_preference: Optional[ContactPreference] = None
    comments: Optional[str] = None
    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None
    on_waitlist: bool = False


# ---------------------------------------------------------------------------
# Families router (declared here; mounted via families_router below)
# ---------------------------------------------------------------------------

families_router = APIRouter(prefix="/families", tags=["families"])


class FamilySangatItem(SQLModel):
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
    sangat_count: int
    sevadar_count: int
    sangats: list[FamilySangatItem] = []


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

# Seva noise exclusions (mirrors sevadars.py constants)
_EXCLUDED_AREA_NAMES = {"Attendance Register"}
_EXCLUDED_EVENT_TYPE_CODES = {"MASTR"}


def _resolve_seva_area_label(db, sevadar_id: str, exclude_et_ids: set[str]) -> Optional[str]:
    """Return "Category · Area" string for the sevadar's most recent active non-noise seva."""
    rows = db.execute(
        text(
            "SELECT sv.seva_area_id "
            "FROM seva sv "
            "WHERE sv.sevadar_id = :sid AND sv.status = 'ACTIVE' "
            "ORDER BY sv.start_date DESC"
        ),
        {"sid": sevadar_id},
    ).all()

    for row in rows:
        area_id = row[0]
        if area_id is None:
            continue

        area_row = db.execute(
            text("SELECT name, parent_id, depth, event_type_id FROM seva_area WHERE id = :aid"),
            {"aid": area_id},
        ).first()
        if area_row is None:
            continue

        area_name, parent_id, depth, event_type_id = area_row

        if area_name in _EXCLUDED_AREA_NAMES:
            continue
        if event_type_id in exclude_et_ids:
            continue

        # Resolve display label: walk up to get category / area names
        if depth == 2:
            # sub_area -> area -> category
            parent = db.execute(
                text("SELECT name, parent_id FROM seva_area WHERE id = :pid"),
                {"pid": parent_id},
            ).first()
            if parent:
                grandparent = db.execute(
                    text("SELECT name FROM seva_area WHERE id = :gid"),
                    {"gid": parent[1]},
                ).first()
                category = grandparent[0] if grandparent else None
                area = parent[0]
                return f"{category} · {area}" if category else area
        elif depth == 1:
            parent = db.execute(
                text("SELECT name FROM seva_area WHERE id = :pid"),
                {"pid": parent_id},
            ).first()
            category = parent[0] if parent else None
            return f"{category} · {area_name}" if category else area_name
        else:
            # depth == 0: root category itself
            return area_name

    return None


def _get_exclude_et_ids(db) -> set[str]:
    rows = db.execute(text("SELECT id FROM event_type WHERE code IN ('MASTR')")).all()
    return {r[0] for r in rows}


# --- Waitlist tick-box helpers --------------------------------------------
# The sangat form carries a single "on the seva waitlist" tick-box. It maps to
# the centre's default (SATSANG) waitlist; ticking ensures an active entry,
# unticking soft-removes it. Keyed to sangat person (every sevadar is one).


def _satsang_type_id(db) -> Optional[str]:
    """Resolve the default (SATSANG) waitlist type id."""
    row = db.execute(text("SELECT id FROM waitlist_type WHERE code = 'SATSANG' LIMIT 1")).first()
    return row[0] if row else None


def _next_waitlist_position(db, centre_id: str, type_id: str) -> int:
    """Back-of-queue position: MAX(position)+1 for that centre + waitlist type."""
    row = db.execute(
        text(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM waitlist_entry "
            "WHERE centre_id = :cid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"cid": centre_id, "tid": type_id},
    ).first()
    return int(row[0]) if row else 1


def _ensure_waitlist_entry(db, sangat_id: str, centre_id: str, user_id: str) -> None:
    """Ensure the sangat person has an active default waitlist entry (idempotent).

    Revives a soft-deleted entry at the back of the queue, no-ops if already
    active, else appends a fresh entry. Commit is the caller's responsibility.
    """
    type_id = _satsang_type_id(db)
    if type_id is None:
        return
    existing = db.execute(
        text(
            "SELECT id, deleted_at FROM waitlist_entry "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid LIMIT 1"
        ),
        {"sid": sangat_id, "tid": type_id},
    ).first()
    if existing is not None:
        if existing[1] is not None:  # soft-deleted -> revive at the back
            pos = _next_waitlist_position(db, centre_id, type_id)
            db.execute(
                text(
                    "UPDATE waitlist_entry SET deleted_at = NULL, position = :pos, "
                    "status = 'WAITING', updated_by = :uid, "
                    "updated_at = CURRENT_TIMESTAMP "
                    "WHERE id = :id"
                ),
                {"pos": pos, "uid": user_id, "id": existing[0]},
            )
            audit_service.record_registered(
                db,
                action="waitlist.create",
                entity_type="waitlist_entry",
                entity_id=existing[0],
                actor_id=user_id,
                centre_id=centre_id,
                field="status",
                old_value="REMOVED",
                new_value="WAITING",
                reason="sangat_on_waitlist_revive",
            )
        return  # already active -> no-op
    entry_id = new_uuid()
    db.execute(
        text(
            "INSERT INTO waitlist_entry "
            "(id, sangat_id, waitlist_type_id, centre_id, position, status, "
            " original_waitlisted_at, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :sid, :tid, :cid, :pos, 'WAITING', :today, "
            " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": entry_id,
            "sid": sangat_id,
            "tid": type_id,
            "cid": centre_id,
            "pos": _next_waitlist_position(db, centre_id, type_id),
            "today": centre_today(db, centre_id),
            "uid": user_id,
        },
    )
    audit_service.record_registered(
        db,
        action="waitlist.create",
        entity_type="waitlist_entry",
        entity_id=entry_id,
        actor_id=user_id,
        centre_id=centre_id,
        field="sangat_id",
        old_value=None,
        new_value=sangat_id,
        reason="sangat_on_waitlist",
    )


def _remove_waitlist_entry(db, sangat_id: str, user_id: str) -> None:
    """Soft-remove any active waitlist entries for this sangat person (untick)."""
    now = utc_now_naive()
    active = db.execute(
        text(
            "SELECT id, centre_id FROM waitlist_entry WHERE sangat_id = :sid AND deleted_at IS NULL"
        ),
        {"sid": sangat_id},
    ).all()
    if not active:
        return
    db.execute(
        text(
            "UPDATE waitlist_entry SET deleted_at = :now, updated_by = :uid, "
            "updated_at = :now WHERE sangat_id = :sid AND deleted_at IS NULL"
        ),
        {"now": now, "sid": sangat_id, "uid": user_id},
    )
    for row in active:
        audit_service.record_registered(
            db,
            action="waitlist.remove",
            entity_type="waitlist_entry",
            entity_id=row[0],
            actor_id=user_id,
            centre_id=row[1],
            field="deleted_at",
            old_value=None,
            new_value=now,
            reason="sangat_off_waitlist",
        )


# ---------------------------------------------------------------------------
# GET /sangat
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=SangatListResponse,
    dependencies=[Depends(require_permission("sangat.read"))],
)
def list_sangats(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    filter: Optional[str] = Query(default="all", description="all | sevadars | non_sevadars"),
    gender: Optional[str] = Query(default=None, description="M | F | O | U"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    suburb: Optional[str] = Query(default=None, description="Exact suburb (primary address)"),
    on_waitlist: Optional[bool] = Query(default=None, description="Has an active waitlist entry"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> SangatListResponse:
    """List all sangat people enriched with sevadar and family data.

    Scoped to the user's centres (national users see all). Searchable by sangat
    name or phone number. Filterable by sevadar membership (filter), gender,
    status, suburb and waitlist presence. Uses raw SQL to project sangat fields
    and avoid the legacy mixed-case 'title' enum issue.
    """
    exclude_et_ids = _get_exclude_et_ids(db)
    current_year = date.today().year

    # Build WHERE clauses
    where_parts: list[str] = []
    params: dict = {}

    # Centre scoping: limit to the centres this user may see.
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return SangatListResponse(total=0, items=[])
        keys = [f"cid{i}" for i in range(len(scoped_ids))]
        where_parts.append("m.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, scoped_ids)))

    # Name + phone search — identical semantics across all three list endpoints
    # (see app.services.people_search). Sangat carries both mobile and alt_phone.
    if search:
        frags, sparams = build_search_clauses(search, alias="m", phone_cols=["mobile", "alt_phone"])
        where_parts.extend(frags)
        params.update(sparams)

    if gender is not None:
        where_parts.append("m.gender = :gender")
        params["gender"] = gender

    if status_filter is not None:
        where_parts.append("m.status = :status")
        params["status"] = status_filter

    if suburb is not None:
        # Correlated EXISTS (not a JOIN) — a sangat person can have multiple addresses;
        # joining would fan out the row and inflate total.
        where_parts.append(
            "EXISTS (SELECT 1 FROM sangat_address ma "
            "WHERE ma.sangat_id = m.id AND ma.is_primary = 1 AND ma.suburb = :suburb)"
        )
        params["suburb"] = suburb

    if on_waitlist is not None:
        # EXISTS against active waitlist entries (deleted_at IS NULL).
        exists_sql = (
            "EXISTS (SELECT 1 FROM waitlist_entry we "
            "WHERE we.sangat_id = m.id AND we.deleted_at IS NULL)"
        )
        where_parts.append(exists_sql if on_waitlist else f"NOT {exists_sql}")

    # Sevadar filter join clause
    filter_val = (filter or "all").lower()
    if filter_val == "sevadars":
        join_clause = "JOIN sevadar sv ON sv.sangat_id = m.id"
    elif filter_val == "non_sevadars":
        join_clause = "LEFT JOIN sevadar sv ON sv.sangat_id = m.id"
        where_parts.append("sv.id IS NULL")
    else:
        join_clause = "LEFT JOIN sevadar sv ON sv.sangat_id = m.id"

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    # Count query
    count_sql = f"""
        SELECT COUNT(DISTINCT m.id)
        FROM sangat m
        {join_clause}
        {where_sql}
    """
    total_row = db.execute(text(count_sql), params).first()
    total = total_row[0] if total_row else 0

    # Main query — project only safe columns; avoid the title enum
    main_sql = f"""
        SELECT
            m.id,
            m.first_name,
            m.last_name,
            m.gender,
            m.mobile,
            m.status,
            sv.id     AS sevadar_id,
            m.birth_year
        FROM sangat m
        {join_clause}
        {where_sql}
        ORDER BY m.first_name, m.last_name
        LIMIT :limit OFFSET :offset
    """
    params["limit"] = limit
    params["offset"] = offset
    sangat_rows = db.execute(text(main_sql), params).all()

    if not sangat_rows:
        return SangatListResponse(total=total, items=[])

    sangat_ids = [r[0] for r in sangat_rows]

    # Batch-load primary address suburb for all returned sangat people
    placeholders = ",".join(f"'{sid}'" for sid in sangat_ids)
    addr_rows = db.execute(
        text(
            f"SELECT sangat_id, suburb FROM sangat_address "
            f"WHERE sangat_id IN ({placeholders}) AND is_primary = 1"
        )
    ).all()
    sangat_suburb: dict[str, str] = {r[0]: r[1] for r in addr_rows if r[1]}

    # Batch-load family membership for all returned sangat people
    fam_rows = db.execute(
        text(
            f"SELECT fm.sangat_id, fm.family_id, f.suburb AS f_suburb "
            f"FROM family_sangat fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.sangat_id IN ({placeholders})"
        )
    ).all()
    sangat_family: dict[str, tuple] = {}  # sangat_id -> (family_id, family_suburb)
    for r in fam_rows:
        sangat_family[r[0]] = (r[1], r[2])

    # Batch-load current photo file id for all returned sangat people
    photo_rows = db.execute(
        text(f"SELECT id, photo_file_id FROM sangat WHERE id IN ({placeholders})")
    ).all()
    sangat_photo: dict[str, str] = {r[0]: r[1] for r in photo_rows if r[1]}

    items: list[SangatListItem] = []
    for row in sangat_rows:
        sid, first_name, last_name, gender_raw, mobile, sangat_status, sevadar_id, birth_year = row

        is_sevadar = sevadar_id is not None
        age: Optional[int] = (current_year - birth_year) if birth_year else None

        # seva_area label — one per-sevadar query (acceptable for paginated 50-row pages)
        seva_area: Optional[str] = None
        if is_sevadar:
            seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids)

        suburb = sangat_suburb.get(sid)
        fam_data = sangat_family.get(sid)
        family_id = fam_data[0] if fam_data else None
        family_label = family_id  # family identity is its UUID, not a surname

        items.append(
            SangatListItem(
                id=sid,
                first_name=first_name,
                last_name=last_name,
                gender=gender_raw,
                mobile=mobile,
                status=sangat_status,
                suburb=suburb,
                is_sevadar=is_sevadar,
                sevadar_id=sevadar_id,
                seva_area=seva_area,
                family_id=family_id,
                family_label=family_label,
                age=age,
                photo_url=_photo_url(sangat_photo.get(sid)),
            )
        )

    return SangatListResponse(total=total, items=items)


# ---------------------------------------------------------------------------
# GET /sangat/{id}
# ---------------------------------------------------------------------------


def _build_sangat_detail(db, sangat_id: str) -> SangatDetail:
    """Assemble the full SangatDetail (contact + sevadar + family + household).

    Shared by GET /sangat/{id}, and reused by PATCH/POST so a write returns the
    same enriched shape the read endpoint produces. Raises 404 if not found.
    """
    exclude_et_ids = _get_exclude_et_ids(db)
    current_year = date.today().year

    row = db.execute(
        text(
            "SELECT m.id, m.first_name, m.last_name, m.gender, m.mobile, m.email, "
            "m.alt_phone, m.status, m.contact_preference, m.comments, "
            "m.birth_year, m.current_occupation, m.title, m.middle_name, m.photo_file_id "
            "FROM sangat m WHERE m.id = :sid"
        ),
        {"sid": sangat_id},
    ).first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")

    (
        mid,
        first_name,
        last_name,
        gender_raw,
        mobile,
        email,
        alt_phone,
        m_status,
        contact_pref,
        comments,
        birth_year,
        current_occupation,
        title,
        middle_name,
        photo_file_id,
    ) = row

    # Age now derives from the sangat person's own birth_year (no longer sevadar-only).
    age: Optional[int] = (current_year - birth_year) if birth_year else None

    # Waitlist tick-box state — active entry on any (currently only SATSANG) waitlist.
    wl_row = db.execute(
        text("SELECT id FROM waitlist_entry WHERE sangat_id = :sid AND deleted_at IS NULL LIMIT 1"),
        {"sid": mid},
    ).first()
    on_waitlist = wl_row is not None
    waitlist_entry_id = wl_row[0] if wl_row else None

    # Primary address suburb
    addr_row = db.execute(
        text("SELECT suburb FROM sangat_address WHERE sangat_id = :sid AND is_primary = 1 LIMIT 1"),
        {"sid": mid},
    ).first()
    suburb = addr_row[0] if addr_row else None

    # Sevadar enrichment (sevadar_id + active seva area; age/occupation are sangat-level now)
    sv_row = db.execute(
        text("SELECT id FROM sevadar WHERE sangat_id = :sid LIMIT 1"),
        {"sid": mid},
    ).first()
    is_sevadar = sv_row is not None
    sevadar_id: Optional[str] = None
    seva_area: Optional[str] = None
    if is_sevadar:
        sevadar_id = sv_row[0]
        seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids)

    # Family membership
    fam_row = db.execute(
        text(
            "SELECT fm.family_id, f.suburb AS f_suburb "
            "FROM family_sangat fm JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": mid},
    ).first()
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    household: list[HouseholdSangat] = []

    if fam_row:
        family_id = fam_row[0]
        family_label = family_id  # family identity is its UUID, not a surname

        # Household = other sangat people in same family
        hh_rows = db.execute(
            text(
                "SELECT fm2.sangat_id, m2.first_name, m2.last_name, sv2.id IS NOT NULL AS is_sv "
                "FROM family_sangat fm2 "
                "JOIN sangat m2 ON m2.id = fm2.sangat_id "
                "LEFT JOIN sevadar sv2 ON sv2.sangat_id = fm2.sangat_id "
                "WHERE fm2.family_id = :fid AND fm2.sangat_id != :sid"
            ),
            {"fid": family_id, "sid": mid},
        ).all()
        for hr in hh_rows:
            household.append(
                HouseholdSangat(
                    id=hr[0],
                    first_name=hr[1],
                    last_name=hr[2],
                    is_sevadar=bool(hr[3]),
                )
            )

    return SangatDetail(
        id=mid,
        first_name=first_name,
        last_name=last_name,
        title=title,
        middle_name=middle_name,
        gender=gender_raw,
        mobile=mobile,
        email=email,
        alt_phone=alt_phone,
        status=m_status,
        suburb=suburb,
        contact_preference=contact_pref,
        comments=comments,
        birth_year=birth_year,
        current_occupation=current_occupation,
        is_sevadar=is_sevadar,
        sevadar_id=sevadar_id,
        seva_area=seva_area,
        family_id=family_id,
        family_label=family_label,
        age=age,
        on_waitlist=on_waitlist,
        waitlist_entry_id=waitlist_entry_id,
        photo_url=_photo_url(photo_file_id),
        household=household,
    )


@router.get(
    "/{sangat_id}",
    response_model=SangatDetail,
    dependencies=[Depends(require_permission("sangat.read"))],
)
def get_sangat(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sangat_id: str,
) -> SangatDetail:
    """Get one sangat person with full contact info and household."""
    row = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid AND deleted_at IS NULL"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, row[0])
    return _build_sangat_detail(db, sangat_id)


@router.post(
    "/{sangat_id}/photo",
    response_model=SangatDetail,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def upload_sangat_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sangat_id: str,
    file: UploadFile = File(...),
    crop: Annotated[HeadshotCrop, Depends(_headshot_crop_from_form)],
) -> SangatDetail:
    """Set/replace a sangat person's profile photo (validated + normalized server-side)."""
    row = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid AND deleted_at IS NULL"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, row[0])
    # Bound the read so an oversized body can't be slurped fully into RAM (the
    # cap is also re-checked in the service). Reverse-proxy body limits are the
    # first line of defence; this is app-level defence-in-depth.
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — max {settings.MAX_UPLOAD_MB} MB.",
        )
    set_sangat_photo(
        db,
        sangat_id,
        raw,
        file.filename,
        current_user.id,
        x=crop.x,
        y=crop.y,
        width=crop.width,
        height=crop.height,
    )
    audit_service.record_registered(
        db,
        action="sangat.photo_set",
        entity_type="sangat",
        entity_id=sangat_id,
        actor_id=current_user.id,
        centre_id=row[0],
        field="photo_file_id",
        old_value=None,
        new_value="set",
    )
    db.commit()
    return _build_sangat_detail(db, sangat_id)


@router.delete(
    "/{sangat_id}/photo",
    response_model=SangatDetail,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def delete_sangat_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sangat_id: str,
) -> SangatDetail:
    """Remove a sangat person's profile photo (soft-deletes the file; reverts to initials)."""
    row = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid AND deleted_at IS NULL"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, row[0])
    clear_sangat_photo(db, sangat_id, current_user.id)
    audit_service.record_registered(
        db,
        action="sangat.photo_clear",
        entity_type="sangat",
        entity_id=sangat_id,
        actor_id=current_user.id,
        centre_id=row[0],
        field="photo_file_id",
        old_value="set",
        new_value=None,
    )
    db.commit()
    return _build_sangat_detail(db, sangat_id)


# ---------------------------------------------------------------------------
# POST /sangat
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=SangatDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def create_sangat(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SangatCreate2,
) -> SangatDetail:
    """Create a new sangat person, optionally with a primary address suburb.

    The Sangat row is created via ORM (a brand-new row is ORM-safe — only loads
    of legacy rows with mixed-case ``title`` values break). If ``suburb`` is
    given, a primary sangat_address is created alongside it.
    """
    assert_centre_access(access, body.centre_id)
    sangat = Sangat(
        centre_id=body.centre_id,
        first_name=body.first_name,
        last_name=body.last_name,
        gender=body.gender,
        mobile=body.mobile,
        alt_phone=body.alt_phone,
        email=body.email,
        middle_name=body.middle_name,
        contact_preference=body.contact_preference or ContactPreference.UNSPECIFIED,
        comments=body.comments,
        birth_year=body.birth_year,
        current_occupation=body.current_occupation,
        status=SangatStatus.ACTIVE,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(sangat)
    db.flush()
    allocate_human_reference_for_request(
        db,
        entity_type="sangat",
        entity_uuid=sangat.id,
        centre_id=body.centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )
    # Capture the id as a plain string now: writing title below expires the ORM
    # object, and any later attribute access would lazy-reload it — which fails on
    # the title column (MySQL stores the value 'Mr' but SQLModel maps by name 'MR').
    new_sangat_id = sangat.id

    # title is written via raw SQL for the same reason — no ORM round-trip on title.
    if body.title is not None:
        db.execute(
            text("UPDATE sangat SET title = :t WHERE id = :sid"),
            {"t": body.title.value, "sid": new_sangat_id},
        )

    suburb = (body.suburb or "").strip()
    if suburb:
        db.execute(
            text(
                "INSERT INTO sangat_address "
                "(id, sangat_id, address_type, suburb, country, is_primary, "
                " created_by, created_at, updated_by, updated_at) "
                "VALUES (:id, :sid, 'HOME', :suburb, 'Australia', 1, "
                " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
            ),
            {
                "id": new_uuid(),
                "sid": new_sangat_id,
                "suburb": suburb,
                "uid": current_user.id,
            },
        )

    audit_service.record_registered(
        db,
        action="sangat.create",
        entity_type="sangat",
        entity_id=new_sangat_id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="status",
        old_value=None,
        new_value=SangatStatus.ACTIVE.value,
    )
    if suburb:
        audit_service.record_registered(
            db,
            action="sangat.create",
            entity_type="sangat",
            entity_id=new_sangat_id,
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="suburb",
            old_value=None,
            new_value=suburb,
        )

    if body.on_waitlist:
        _ensure_waitlist_entry(db, new_sangat_id, body.centre_id, current_user.id)

    db.commit()
    return _build_sangat_detail(db, new_sangat_id)


# ---------------------------------------------------------------------------
# PATCH /sangat/{id}
# ---------------------------------------------------------------------------


@router.patch(
    "/{sangat_id}",
    response_model=SangatDetail,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def update_sangat(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sangat_id: str,
    body: SangatUpdate,
) -> SangatDetail:
    """Update an existing sangat person's contact / status fields (and suburb).

    Sangat columns are written via raw SQL (mirrors sevadars.py — the legacy
    mixed-case ``title`` enum breaks ORM Sangat loads). ``suburb`` updates the
    sangat person's primary sangat_address, inserting one if none exists.
    """
    # Ensure the sangat person exists (raw SQL — avoid the title enum ORM issue)
    exists = db.execute(
        text("SELECT id, centre_id FROM sangat WHERE id = :sid AND deleted_at IS NULL"),
        {"sid": sangat_id},
    ).first()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    sangat_centre_id = exists[1]
    assert_centre_access(access, sangat_centre_id)

    data = body.model_dump(exclude_unset=True)

    # Snapshot current scalar + suburb values for field-level audit.
    before_row = db.execute(
        text(
            "SELECT first_name, last_name, gender, mobile, alt_phone, email, title, "
            "middle_name, status, comments, contact_preference, birth_year, "
            "current_occupation FROM sangat WHERE id = :sid"
        ),
        {"sid": sangat_id},
    ).first()
    if before_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    suburb_before = db.execute(
        text("SELECT suburb FROM sangat_address WHERE sangat_id = :sid AND is_primary = 1 LIMIT 1"),
        {"sid": sangat_id},
    ).first()
    audit_before = {
        "first_name": before_row[0],
        "last_name": before_row[1],
        "gender": before_row[2],
        "mobile": before_row[3],
        "alt_phone": before_row[4],
        "email": before_row[5],
        "title": before_row[6],
        "middle_name": before_row[7],
        "status": before_row[8],
        "comments": before_row[9],
        "contact_preference": before_row[10],
        "birth_year": before_row[11],
        "current_occupation": before_row[12],
        "suburb": suburb_before[0] if suburb_before else None,
    }
    audit_after = dict(audit_before)

    # Validate status against SangatStatus before writing
    if "status" in data and data["status"] is not None:
        try:
            data["status"] = SangatStatus(data["status"]).value
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {data['status']}",
            )

    # Sangat columns — everything except suburb (which lives on sangat_address)
    sangat_cols: dict[str, object] = {}
    for k in (
        "first_name",
        "last_name",
        "gender",
        "mobile",
        "alt_phone",
        "email",
        "title",
        "middle_name",
        "status",
        "comments",
        "contact_preference",
        "birth_year",
        "current_occupation",
    ):
        if k in data:
            v = data[k]
            sangat_cols[k] = v.value if hasattr(v, "value") else v
            audit_after[k] = sangat_cols[k]

    if sangat_cols:
        sangat_cols["updated_by"] = current_user.id
        sets = ", ".join(f"{c} = :{c}" for c in sangat_cols)
        params = dict(sangat_cols)
        params["sid"] = sangat_id
        db.execute(
            text(f"UPDATE sangat SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = :sid"),
            params,
        )

    # Suburb -> primary sangat_address (update if present, else insert)
    if "suburb" in data:
        suburb_val = data["suburb"]
        audit_after["suburb"] = suburb_val
        addr_row = db.execute(
            text("SELECT id FROM sangat_address WHERE sangat_id = :sid AND is_primary = 1 LIMIT 1"),
            {"sid": sangat_id},
        ).first()
        if addr_row is not None:
            db.execute(
                text(
                    "UPDATE sangat_address SET suburb = :suburb, "
                    "updated_by = :uid, updated_at = CURRENT_TIMESTAMP WHERE id = :aid"
                ),
                {"suburb": suburb_val, "uid": current_user.id, "aid": addr_row[0]},
            )
        else:
            db.execute(
                text(
                    "INSERT INTO sangat_address "
                    "(id, sangat_id, address_type, suburb, country, is_primary, "
                    " created_by, created_at, updated_by, updated_at) "
                    "VALUES (:id, :sid, 'HOME', :suburb, 'Australia', 1, "
                    " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
                ),
                {
                    "id": new_uuid(),
                    "sid": sangat_id,
                    "suburb": suburb_val,
                    "uid": current_user.id,
                },
            )

    # Waitlist tick-box — ensure / soft-remove the sangat person's entry.
    if "on_waitlist" in data and data["on_waitlist"] is not None:
        if data["on_waitlist"]:
            _ensure_waitlist_entry(db, sangat_id, sangat_centre_id, current_user.id)
        else:
            _remove_waitlist_entry(db, sangat_id, current_user.id)

    audit_service.record_field_changes(
        db,
        entity_type="sangat",
        entity_id=sangat_id,
        actor_id=current_user.id,
        centre_id=sangat_centre_id,
        before=audit_before,
        after=audit_after,
        action="sangat.update",
    )

    db.commit()

    return _build_sangat_detail(db, sangat_id)


# ---------------------------------------------------------------------------
# POST /sangat/{id}/family  — assign to an existing family or mint a new one
# ---------------------------------------------------------------------------


class FamilyAssign(SQLModel):
    """Assign a sangat person to a family. ``family_id`` omitted/null mints a new
    (UUID) family scoped to the person's centre and adds them to it."""

    family_id: Optional[str] = None


@router.post(
    "/{sangat_id}/family",
    response_model=SangatDetail,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def assign_family(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sangat_id: str,
    body: FamilyAssign,
) -> SangatDetail:
    """Put the sangat person in a family — an existing one (``family_id``) or a fresh
    UUID family (no ``family_id``). A person belongs to at most one family
    (UNIQUE on family_sangat.sangat_id), so this replaces current membership.
    """
    row = db.execute(
        text("SELECT id, centre_id FROM sangat WHERE id = :sid"), {"sid": sangat_id}
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    sangat_centre_id = row[1]
    assert_centre_access(access, sangat_centre_id)

    family_id = body.family_id
    if family_id:
        fam = db.execute(
            text("SELECT id, centre_id FROM family WHERE id = :fid"), {"fid": family_id}
        ).first()
        if fam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
        assert_centre_access(access, fam[1])
        if fam[1] != sangat_centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Family and sangat person must belong to the same centre.",
            )
    else:
        # Mint a fresh UUID family, scoped to the sangat person's centre + suburb.
        sub = db.execute(
            text(
                "SELECT suburb FROM sangat_address "
                "WHERE sangat_id = :sid AND is_primary = 1 LIMIT 1"
            ),
            {"sid": sangat_id},
        ).first()
        family_id = new_uuid()
        db.execute(
            text(
                "INSERT INTO family "
                "(id, centre_id, suburb, created_by, created_at, updated_by, updated_at) "
                "VALUES (:id, :cid, :suburb, :uid, CURRENT_TIMESTAMP, "
                ":uid, CURRENT_TIMESTAMP)"
            ),
            {
                "id": family_id,
                "cid": sangat_centre_id,
                "suburb": sub[0] if sub else None,
                "uid": current_user.id,
            },
        )

    allocate_human_reference_for_request(
        db,
        entity_type="family",
        entity_uuid=family_id,
        centre_id=sangat_centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )

    # Replace any existing membership (UNIQUE on sangat_id).
    old_family = db.execute(
        text("SELECT family_id FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
        {"sid": sangat_id},
    ).first()
    db.execute(text("DELETE FROM family_sangat WHERE sangat_id = :sid"), {"sid": sangat_id})
    db.execute(
        text(
            "INSERT INTO family_sangat "
            "(id, family_id, sangat_id, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :fid, :sid, :uid, CURRENT_TIMESTAMP, "
            ":uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": new_uuid(),
            "fid": family_id,
            "sid": sangat_id,
            "uid": current_user.id,
        },
    )
    audit_service.record_registered(
        db,
        action="sangat.family_assign",
        entity_type="sangat",
        entity_id=sangat_id,
        actor_id=current_user.id,
        centre_id=sangat_centre_id,
        field="family_id",
        old_value=old_family[0] if old_family else None,
        new_value=family_id,
    )
    db.commit()
    return _build_sangat_detail(db, sangat_id)


# ---------------------------------------------------------------------------
# GET /families
# ---------------------------------------------------------------------------


@families_router.get(
    "",
    response_model=list[FamilyItem],
    dependencies=[Depends(require_permission("sangat.read"))],
)
def list_families(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, description="Search by suburb"),
) -> list[FamilyItem]:
    """List families with their sangat roster. Ordered by suburb then sangat count."""
    where_parts: list[str] = []
    params: dict = {}

    # Centre scoping: limit to the centres this user may see.
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return []
        keys = [f"cid{i}" for i in range(len(scoped_ids))]
        where_parts.append("f.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, scoped_ids)))

    if search:
        where_parts.append("f.suburb LIKE :search")
        params["search"] = f"%{search}%"

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    family_rows = db.execute(
        text(
            f"SELECT f.id, f.suburb, f.state, f.postcode, f.centre_id "
            f"FROM family f "
            f"{where_sql} "
            f"ORDER BY f.suburb, f.id"
        ),
        params,
    ).all()

    if not family_rows:
        return []

    family_ids = [r[0] for r in family_rows]
    placeholders = ",".join(f"'{fid}'" for fid in family_ids)

    # Batch-load all family_sangat rows with sangat name + sevadar flag
    sangat_rows = db.execute(
        text(
            f"SELECT fm.family_id, fm.sangat_id, fm.relationship, "
            f"m.first_name, m.last_name, "
            f"(sv.id IS NOT NULL) AS is_sv "
            f"FROM family_sangat fm "
            f"JOIN sangat m ON m.id = fm.sangat_id "
            f"LEFT JOIN sevadar sv ON sv.sangat_id = fm.sangat_id "
            f"WHERE fm.family_id IN ({placeholders}) "
            f"ORDER BY fm.family_id, m.last_name, m.first_name"
        )
    ).all()

    # Group by family_id
    family_sangats_map: dict[str, list] = {fid: [] for fid in family_ids}
    for mr in sangat_rows:
        fid = mr[0]
        if fid in family_sangats_map:
            family_sangats_map[fid].append(mr)

    result: list[FamilyItem] = []
    for frow in family_rows:
        fid, suburb, state_raw, postcode, f_centre_id = frow
        sangats_data = family_sangats_map.get(fid, [])

        try:
            state = AustralianState(state_raw) if state_raw else None
        except ValueError:
            state = None

        sangat_list: list[FamilySangatItem] = []
        sevadar_count = 0
        for mr in sangats_data:
            _, sangat_id, relationship, first_name, last_name, is_sv = mr
            is_sv_bool = bool(is_sv)
            if is_sv_bool:
                sevadar_count += 1
            sangat_list.append(
                FamilySangatItem(
                    id=sangat_id,
                    first_name=first_name,
                    last_name=last_name,
                    is_sevadar=is_sv_bool,
                    relationship=relationship,
                )
            )

        result.append(
            FamilyItem(
                id=fid,
                suburb=suburb,
                state=state,
                postcode=postcode,
                centre_id=f_centre_id,
                sangat_count=len(sangat_list),
                sevadar_count=sevadar_count,
                sangats=sangat_list,
            )
        )

    return result
