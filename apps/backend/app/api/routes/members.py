"""Member endpoints — sangat read + write views.

GET   /members            — paginated member list with sevadar and family enrichment
POST  /members            — create a new sangat member (optionally with a primary address)
GET   /members/{id}       — member detail including household
PATCH /members/{id}       — update an existing member's contact / status fields
GET   /families           — family list with member roster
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
from app.core.time import centre_today
from app.models.base import new_uuid
from app.models.centre import AustralianState
from app.models.member import (
    ContactPreference,
    GenderEnum,
    Member,
    MemberStatus,
    TitleEnum,
)
from app.services.files import clear_member_photo, set_member_photo
from app.services.files import photo_url as _photo_url
from app.services.identifiers import allocate_human_reference_for_request
from app.services.people_search import build_search_clauses

router = APIRouter(prefix="/members", tags=["members"])

# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class MemberListItem(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None  # "M" | "F" | "O" | "U" | null
    mobile: Optional[str] = None
    status: str
    suburb: Optional[str] = None  # from primary member_address
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    seva_area: Optional[str] = None  # "Category · Area" for active non-noise seva
    family_id: Optional[str] = None
    family_label: Optional[str] = None  # the family's UUID (its identity)
    age: Optional[int] = None  # current year - member.birth_year
    photo_url: Optional[str] = None  # /api/v1/files/{id} for the current photo, else null


class MemberListResponse(SQLModel):
    total: int
    items: list[MemberListItem]


class HouseholdMember(SQLModel):
    id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_sevadar: bool


class MemberDetail(SQLModel):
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
    household: list[HouseholdMember] = []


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


class MemberUpdate(SQLModel):
    """Editable fields on a sangat member (contact + status + suburb).

    All optional — only fields present in the request are updated. Mirrors
    SevadarUpdate in sevadars.py. Member columns are written via raw SQL (the
    legacy mixed-case ``title`` enum breaks ORM Member loads); ``suburb`` maps
    onto the member's primary member_address row.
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
    # Tick the seva waitlist on/off for this member (SATSANG, the centre's
    # default waitlist). True ensures an entry exists; False soft-removes it.
    on_waitlist: Optional[bool] = None


class MemberCreate2(SQLModel):
    """Create a brand-new sangat member (Add member form).

    Named ``MemberCreate2`` to avoid clashing with ``MemberCreate`` in
    app.models.member. Mirrors SevadarRegister in sevadars.py but without the
    sevadar half — a plain member, optionally with a primary suburb.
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
# The member form carries a single "on the seva waitlist" tick-box. It maps to
# the centre's default (SATSANG) waitlist; ticking ensures an active entry,
# unticking soft-removes it. Keyed to member (every sevadar is a member).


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


def _ensure_waitlist_entry(db, member_id: str, centre_id: str, user_id: str) -> None:
    """Ensure the member has an active entry on the default waitlist (idempotent).

    Revives a soft-deleted entry at the back of the queue, no-ops if already
    active, else appends a fresh entry. Commit is the caller's responsibility.
    """
    type_id = _satsang_type_id(db)
    if type_id is None:
        return
    existing = db.execute(
        text(
            "SELECT id, deleted_at FROM waitlist_entry "
            "WHERE member_id = :mid AND waitlist_type_id = :tid LIMIT 1"
        ),
        {"mid": member_id, "tid": type_id},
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
        return  # already active -> no-op
    db.execute(
        text(
            "INSERT INTO waitlist_entry "
            "(id, member_id, waitlist_type_id, centre_id, position, status, "
            " original_waitlisted_at, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :mid, :tid, :cid, :pos, 'WAITING', :today, "
            " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": new_uuid(),
            "mid": member_id,
            "tid": type_id,
            "cid": centre_id,
            "pos": _next_waitlist_position(db, centre_id, type_id),
            "today": centre_today(db, centre_id),
            "uid": user_id,
        },
    )


def _remove_waitlist_entry(db, member_id: str, user_id: str) -> None:
    """Soft-remove any active waitlist entries for this member (untick)."""
    db.execute(
        text(
            "UPDATE waitlist_entry SET deleted_at = CURRENT_TIMESTAMP, updated_by = :uid, "
            "updated_at = CURRENT_TIMESTAMP WHERE member_id = :mid AND deleted_at IS NULL"
        ),
        {"mid": member_id, "uid": user_id},
    )


# ---------------------------------------------------------------------------
# GET /members
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=MemberListResponse,
    dependencies=[Depends(require_permission("member.read"))],
)
def list_members(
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
) -> MemberListResponse:
    """List all members enriched with sevadar and family data.

    Scoped to the user's centres (national users see all). Searchable by member
    name or phone number. Filterable by sevadar membership (filter), gender,
    status, suburb and waitlist presence. Uses raw SQL to project member fields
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
            return MemberListResponse(total=0, items=[])
        keys = [f"cid{i}" for i in range(len(scoped_ids))]
        where_parts.append("m.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, scoped_ids)))

    # Name + phone search — identical semantics across all three list endpoints
    # (see app.services.people_search). Member carries both mobile and alt_phone.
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
        # Correlated EXISTS (not a JOIN) — a member can have multiple addresses;
        # joining would fan out the row and inflate total.
        where_parts.append(
            "EXISTS (SELECT 1 FROM member_address ma "
            "WHERE ma.member_id = m.id AND ma.is_primary = 1 AND ma.suburb = :suburb)"
        )
        params["suburb"] = suburb

    if on_waitlist is not None:
        # EXISTS against active waitlist entries (deleted_at IS NULL).
        exists_sql = (
            "EXISTS (SELECT 1 FROM waitlist_entry we "
            "WHERE we.member_id = m.id AND we.deleted_at IS NULL)"
        )
        where_parts.append(exists_sql if on_waitlist else f"NOT {exists_sql}")

    # Sevadar filter join clause
    filter_val = (filter or "all").lower()
    if filter_val == "sevadars":
        join_clause = "JOIN sevadar sv ON sv.member_id = m.id"
    elif filter_val == "non_sevadars":
        join_clause = "LEFT JOIN sevadar sv ON sv.member_id = m.id"
        where_parts.append("sv.id IS NULL")
    else:
        join_clause = "LEFT JOIN sevadar sv ON sv.member_id = m.id"

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    # Count query
    count_sql = f"""
        SELECT COUNT(DISTINCT m.id)
        FROM member m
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
        FROM member m
        {join_clause}
        {where_sql}
        ORDER BY m.first_name, m.last_name
        LIMIT :limit OFFSET :offset
    """
    params["limit"] = limit
    params["offset"] = offset
    member_rows = db.execute(text(main_sql), params).all()

    if not member_rows:
        return MemberListResponse(total=total, items=[])

    member_ids = [r[0] for r in member_rows]

    # Batch-load primary address suburb for all returned members
    placeholders = ",".join(f"'{mid}'" for mid in member_ids)
    addr_rows = db.execute(
        text(
            f"SELECT member_id, suburb FROM member_address "
            f"WHERE member_id IN ({placeholders}) AND is_primary = 1"
        )
    ).all()
    member_suburb: dict[str, str] = {r[0]: r[1] for r in addr_rows if r[1]}

    # Batch-load family membership for all returned members
    fam_rows = db.execute(
        text(
            f"SELECT fm.member_id, fm.family_id, f.suburb AS f_suburb "
            f"FROM family_member fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.member_id IN ({placeholders})"
        )
    ).all()
    member_family: dict[str, tuple] = {}  # member_id -> (family_id, family_suburb)
    for r in fam_rows:
        member_family[r[0]] = (r[1], r[2])

    # Batch-load current photo file id for all returned members
    photo_rows = db.execute(
        text(f"SELECT id, photo_file_id FROM member WHERE id IN ({placeholders})")
    ).all()
    member_photo: dict[str, str] = {r[0]: r[1] for r in photo_rows if r[1]}

    items: list[MemberListItem] = []
    for row in member_rows:
        mid, first_name, last_name, gender_raw, mobile, member_status, sevadar_id, birth_year = row

        is_sevadar = sevadar_id is not None
        age: Optional[int] = (current_year - birth_year) if birth_year else None

        # seva_area label — one per-sevadar query (acceptable for paginated 50-row pages)
        seva_area: Optional[str] = None
        if is_sevadar:
            seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids)

        suburb = member_suburb.get(mid)
        fam_data = member_family.get(mid)
        family_id = fam_data[0] if fam_data else None
        family_label = family_id  # family identity is its UUID, not a surname

        items.append(
            MemberListItem(
                id=mid,
                first_name=first_name,
                last_name=last_name,
                gender=gender_raw,
                mobile=mobile,
                status=member_status,
                suburb=suburb,
                is_sevadar=is_sevadar,
                sevadar_id=sevadar_id,
                seva_area=seva_area,
                family_id=family_id,
                family_label=family_label,
                age=age,
                photo_url=_photo_url(member_photo.get(mid)),
            )
        )

    return MemberListResponse(total=total, items=items)


# ---------------------------------------------------------------------------
# GET /members/{id}
# ---------------------------------------------------------------------------


def _build_member_detail(db, member_id: str) -> MemberDetail:
    """Assemble the full MemberDetail (contact + sevadar + family + household).

    Shared by GET /members/{id}, and reused by PATCH/POST so a write returns the
    same enriched shape the read endpoint produces. Raises 404 if not found.
    """
    exclude_et_ids = _get_exclude_et_ids(db)
    current_year = date.today().year

    row = db.execute(
        text(
            "SELECT m.id, m.first_name, m.last_name, m.gender, m.mobile, m.email, "
            "m.alt_phone, m.status, m.contact_preference, m.comments, "
            "m.birth_year, m.current_occupation, m.title, m.middle_name, m.photo_file_id "
            "FROM member m WHERE m.id = :mid"
        ),
        {"mid": member_id},
    ).first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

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

    # Age now derives from the member's own birth_year (no longer sevadar-only).
    age: Optional[int] = (current_year - birth_year) if birth_year else None

    # Waitlist tick-box state — active entry on any (currently only SATSANG) waitlist.
    wl_row = db.execute(
        text("SELECT id FROM waitlist_entry WHERE member_id = :mid AND deleted_at IS NULL LIMIT 1"),
        {"mid": mid},
    ).first()
    on_waitlist = wl_row is not None
    waitlist_entry_id = wl_row[0] if wl_row else None

    # Primary address suburb
    addr_row = db.execute(
        text("SELECT suburb FROM member_address WHERE member_id = :mid AND is_primary = 1 LIMIT 1"),
        {"mid": mid},
    ).first()
    suburb = addr_row[0] if addr_row else None

    # Sevadar enrichment (sevadar_id + active seva area; age/occupation are member-level now)
    sv_row = db.execute(
        text("SELECT id FROM sevadar WHERE member_id = :mid LIMIT 1"),
        {"mid": mid},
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
            "FROM family_member fm JOIN family f ON f.id = fm.family_id "
            "WHERE fm.member_id = :mid LIMIT 1"
        ),
        {"mid": mid},
    ).first()
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    household: list[HouseholdMember] = []

    if fam_row:
        family_id = fam_row[0]
        family_label = family_id  # family identity is its UUID, not a surname

        # Household = other members in the same family
        hh_rows = db.execute(
            text(
                "SELECT fm2.member_id, m2.first_name, m2.last_name, sv2.id IS NOT NULL AS is_sv "
                "FROM family_member fm2 "
                "JOIN member m2 ON m2.id = fm2.member_id "
                "LEFT JOIN sevadar sv2 ON sv2.member_id = fm2.member_id "
                "WHERE fm2.family_id = :fid AND fm2.member_id != :mid"
            ),
            {"fid": family_id, "mid": mid},
        ).all()
        for hr in hh_rows:
            household.append(
                HouseholdMember(
                    id=hr[0],
                    first_name=hr[1],
                    last_name=hr[2],
                    is_sevadar=bool(hr[3]),
                )
            )

    return MemberDetail(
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
    "/{member_id}",
    response_model=MemberDetail,
    dependencies=[Depends(require_permission("member.read"))],
)
def get_member(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    member_id: str,
) -> MemberDetail:
    """Get one member with full contact info and household."""
    row = db.execute(
        text("SELECT centre_id FROM member WHERE id = :mid AND deleted_at IS NULL"),
        {"mid": member_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    assert_centre_access(access, row[0])
    return _build_member_detail(db, member_id)


@router.post(
    "/{member_id}/photo",
    response_model=MemberDetail,
    dependencies=[Depends(require_permission("member.write"))],
)
def upload_member_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    member_id: str,
    file: UploadFile = File(...),
    crop: Annotated[HeadshotCrop, Depends(_headshot_crop_from_form)],
) -> MemberDetail:
    """Set/replace a member's profile photo (validated + normalized server-side)."""
    row = db.execute(
        text("SELECT centre_id FROM member WHERE id = :mid AND deleted_at IS NULL"),
        {"mid": member_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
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
    set_member_photo(
        db,
        member_id,
        raw,
        file.filename,
        current_user.id,
        x=crop.x,
        y=crop.y,
        width=crop.width,
        height=crop.height,
    )
    return _build_member_detail(db, member_id)


@router.delete(
    "/{member_id}/photo",
    response_model=MemberDetail,
    dependencies=[Depends(require_permission("member.write"))],
)
def delete_member_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    member_id: str,
) -> MemberDetail:
    """Remove a member's profile photo (soft-deletes the file; reverts to initials)."""
    row = db.execute(
        text("SELECT centre_id FROM member WHERE id = :mid AND deleted_at IS NULL"),
        {"mid": member_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    assert_centre_access(access, row[0])
    clear_member_photo(db, member_id, current_user.id)
    return _build_member_detail(db, member_id)


# ---------------------------------------------------------------------------
# POST /members
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=MemberDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("member.write"))],
)
def create_member(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: MemberCreate2,
) -> MemberDetail:
    """Create a new sangat member, optionally with a primary address suburb.

    The Member row is created via ORM (a brand-new row is ORM-safe — only loads
    of legacy rows with mixed-case ``title`` values break). If ``suburb`` is
    given, a primary member_address is created alongside it.
    """
    assert_centre_access(access, body.centre_id)
    member = Member(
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
        status=MemberStatus.ACTIVE,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(member)
    db.flush()
    allocate_human_reference_for_request(
        db,
        entity_type="member",
        entity_uuid=member.id,
        centre_id=body.centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )
    db.commit()
    db.refresh(member)
    # Capture the id as a plain string now: writing title below expires the ORM
    # object, and any later attribute access would lazy-reload it — which fails on
    # the title column (MySQL stores the value 'Mr' but SQLModel maps by name 'MR').
    new_member_id = member.id

    # title is written via raw SQL for the same reason — no ORM round-trip on title.
    if body.title is not None:
        db.execute(
            text("UPDATE member SET title = :t WHERE id = :mid"),
            {"t": body.title.value, "mid": new_member_id},
        )
        db.commit()

    suburb = (body.suburb or "").strip()
    if suburb:
        db.execute(
            text(
                "INSERT INTO member_address "
                "(id, member_id, address_type, suburb, country, is_primary, "
                " created_by, created_at, updated_by, updated_at) "
                "VALUES (:id, :mid, 'HOME', :suburb, 'Australia', 1, "
                " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
            ),
            {
                "id": new_uuid(),
                "mid": new_member_id,
                "suburb": suburb,
                "uid": current_user.id,
            },
        )
        db.commit()

    if body.on_waitlist:
        _ensure_waitlist_entry(db, new_member_id, body.centre_id, current_user.id)
        db.commit()

    return _build_member_detail(db, new_member_id)


# ---------------------------------------------------------------------------
# PATCH /members/{id}
# ---------------------------------------------------------------------------


@router.patch(
    "/{member_id}",
    response_model=MemberDetail,
    dependencies=[Depends(require_permission("member.write"))],
)
def update_member(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    member_id: str,
    body: MemberUpdate,
) -> MemberDetail:
    """Update an existing member's contact / status fields (and suburb).

    Member columns are written via raw SQL (mirrors sevadars.py — the legacy
    mixed-case ``title`` enum breaks ORM Member loads). ``suburb`` updates the
    member's primary member_address, inserting one if none exists.
    """
    # Ensure the member exists (raw SQL — avoid the title enum ORM issue)
    exists = db.execute(
        text("SELECT id, centre_id FROM member WHERE id = :mid AND deleted_at IS NULL"),
        {"mid": member_id},
    ).first()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    member_centre_id = exists[1]
    assert_centre_access(access, member_centre_id)

    data = body.model_dump(exclude_unset=True)

    # Validate status against MemberStatus before writing
    if "status" in data and data["status"] is not None:
        try:
            data["status"] = MemberStatus(data["status"]).value
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {data['status']}",
            )

    # Member columns — everything except suburb (which lives on member_address)
    member_cols: dict[str, object] = {}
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
            member_cols[k] = v.value if hasattr(v, "value") else v

    if member_cols:
        member_cols["updated_by"] = current_user.id
        sets = ", ".join(f"{c} = :{c}" for c in member_cols)
        params = dict(member_cols)
        params["mid"] = member_id
        db.execute(
            text(f"UPDATE member SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = :mid"),
            params,
        )

    # Suburb -> primary member_address (update if present, else insert)
    if "suburb" in data:
        suburb_val = data["suburb"]
        addr_row = db.execute(
            text("SELECT id FROM member_address WHERE member_id = :mid AND is_primary = 1 LIMIT 1"),
            {"mid": member_id},
        ).first()
        if addr_row is not None:
            db.execute(
                text(
                    "UPDATE member_address SET suburb = :suburb, "
                    "updated_by = :uid, updated_at = CURRENT_TIMESTAMP WHERE id = :aid"
                ),
                {"suburb": suburb_val, "uid": current_user.id, "aid": addr_row[0]},
            )
        else:
            db.execute(
                text(
                    "INSERT INTO member_address "
                    "(id, member_id, address_type, suburb, country, is_primary, "
                    " created_by, created_at, updated_by, updated_at) "
                    "VALUES (:id, :mid, 'HOME', :suburb, 'Australia', 1, "
                    " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
                ),
                {
                    "id": new_uuid(),
                    "mid": member_id,
                    "suburb": suburb_val,
                    "uid": current_user.id,
                },
            )

    # Waitlist tick-box — ensure / soft-remove the member's entry.
    if "on_waitlist" in data and data["on_waitlist"] is not None:
        if data["on_waitlist"]:
            _ensure_waitlist_entry(db, member_id, member_centre_id, current_user.id)
        else:
            _remove_waitlist_entry(db, member_id, current_user.id)

    db.commit()

    return _build_member_detail(db, member_id)


# ---------------------------------------------------------------------------
# POST /members/{id}/family  — assign to an existing family or mint a new one
# ---------------------------------------------------------------------------


class FamilyAssign(SQLModel):
    """Assign a member to a family. ``family_id`` omitted/null mints a new
    (UUID) family scoped to the member's centre and adds them to it."""

    family_id: Optional[str] = None


@router.post(
    "/{member_id}/family",
    response_model=MemberDetail,
    dependencies=[Depends(require_permission("member.write"))],
)
def assign_family(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    member_id: str,
    body: FamilyAssign,
) -> MemberDetail:
    """Put the member in a family — an existing one (``family_id``) or a fresh
    UUID family (no ``family_id``). A member belongs to at most one family
    (UNIQUE on family_member.member_id), so this replaces any current membership.
    """
    row = db.execute(
        text("SELECT id, centre_id FROM member WHERE id = :mid"), {"mid": member_id}
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    member_centre_id = row[1]
    assert_centre_access(access, member_centre_id)

    family_id = body.family_id
    if family_id:
        fam = db.execute(
            text("SELECT id, centre_id FROM family WHERE id = :fid"), {"fid": family_id}
        ).first()
        if fam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
        assert_centre_access(access, fam[1])
        if fam[1] != member_centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Family and member must belong to the same centre.",
            )
    else:
        # Mint a fresh UUID family, scoped to the member's centre + suburb.
        sub = db.execute(
            text(
                "SELECT suburb FROM member_address "
                "WHERE member_id = :mid AND is_primary = 1 LIMIT 1"
            ),
            {"mid": member_id},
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
                "cid": member_centre_id,
                "suburb": sub[0] if sub else None,
                "uid": current_user.id,
            },
        )

    allocate_human_reference_for_request(
        db,
        entity_type="family",
        entity_uuid=family_id,
        centre_id=member_centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )

    # Replace any existing membership (UNIQUE on member_id).
    db.execute(text("DELETE FROM family_member WHERE member_id = :mid"), {"mid": member_id})
    db.execute(
        text(
            "INSERT INTO family_member "
            "(id, family_id, member_id, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :fid, :mid, :uid, CURRENT_TIMESTAMP, "
            ":uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": new_uuid(),
            "fid": family_id,
            "mid": member_id,
            "uid": current_user.id,
        },
    )
    db.commit()
    return _build_member_detail(db, member_id)


# ---------------------------------------------------------------------------
# GET /families
# ---------------------------------------------------------------------------


@families_router.get(
    "",
    response_model=list[FamilyItem],
    dependencies=[Depends(require_permission("member.read"))],
)
def list_families(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, description="Search by suburb"),
) -> list[FamilyItem]:
    """List families with their member roster. Ordered by suburb then member count."""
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

    # Batch-load all family_member rows with member name + sevadar flag
    member_rows = db.execute(
        text(
            f"SELECT fm.family_id, fm.member_id, fm.relationship, "
            f"m.first_name, m.last_name, "
            f"(sv.id IS NOT NULL) AS is_sv "
            f"FROM family_member fm "
            f"JOIN member m ON m.id = fm.member_id "
            f"LEFT JOIN sevadar sv ON sv.member_id = fm.member_id "
            f"WHERE fm.family_id IN ({placeholders}) "
            f"ORDER BY fm.family_id, m.last_name, m.first_name"
        )
    ).all()

    # Group by family_id
    family_members_map: dict[str, list] = {fid: [] for fid in family_ids}
    for mr in member_rows:
        fid = mr[0]
        if fid in family_members_map:
            family_members_map[fid].append(mr)

    result: list[FamilyItem] = []
    for frow in family_rows:
        fid, suburb, state_raw, postcode, f_centre_id = frow
        members_data = family_members_map.get(fid, [])

        try:
            state = AustralianState(state_raw) if state_raw else None
        except ValueError:
            state = None

        member_list: list[FamilyMemberItem] = []
        sevadar_count = 0
        for mr in members_data:
            _, member_id, relationship, first_name, last_name, is_sv = mr
            is_sv_bool = bool(is_sv)
            if is_sv_bool:
                sevadar_count += 1
            member_list.append(
                FamilyMemberItem(
                    id=member_id,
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
                member_count=len(member_list),
                sevadar_count=sevadar_count,
                members=member_list,
            )
        )

    return result
