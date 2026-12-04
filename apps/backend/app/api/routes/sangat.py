"""Sangat endpoints — sangat read + write views.

GET   /sangat             — paginated sangat list with sevadar and family enrichment
GET   /sangat/export      — CSV of sangat people matching list filters (Spec 10 EXP-02)
POST  /sangat             — create a new sangat person (optionally with a primary address)
GET   /sangat/{id}        — sangat detail including household
PATCH /sangat/{id}        — update an existing sangat person's contact / status fields
GET   /families           — family list with sangat roster
GET   /families/suburbs   — distinct household suburbs for centre-scoped filters
GET   /families/export    — CSV of families matching list filters (Spec 10 EXP-03)
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi import (
    File as FileParam,
)
from pydantic import ConfigDict, field_validator, model_validator
from sqlalchemy import text
from sqlmodel import Field, SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    assert_centre_permission,
    require_permission,
    require_privileged_permission,
    require_totp_assurance,
)
from app.api.validation import reject_null, require_text
from app.core.config import settings
from app.core.time import centre_today, utc_now_naive
from app.models.base import new_uuid
from app.models.centre import AustralianState, Centre
from app.models.family import PhoneTreeFileRead
from app.models.file import File as StoredFile
from app.models.sangat import (
    ContactPreference,
    GenderEnum,
    Sangat,
    SangatStatus,
    TitleEnum,
)
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE
from app.services import audit_service
from app.services.duplicate_matching import effective_duplicate_threshold
from app.services.export_presentation import public_export_headers
from app.services.family_household import (
    create_family,
    family_search_where_parts,
    link_sangat_to_family,
    require_family_in_centre,
    set_family_suburb_for_sangat,
    suburb_contains_param,
    suburb_contains_sql,
)
from app.services.family_list_export import (
    build_family_list_export,
)
from app.services.family_list_export import (
    freeze_filter_scope as freeze_family_filter_scope,
)
from app.services.family_list_export import (
    record_export_denied as record_family_export_denied,
)
from app.services.files import get_storage, ingest_document, soft_delete_file
from app.services.files import photo_url as _photo_url
from app.services.identifiers import (
    allocate_human_reference_for_request,
    current_human_references,
)
from app.services.people_search import build_search_clauses
from app.services.pipeline import (
    BlockedSevadarError,
    MissingPipelineFieldsError,
    PipelineError,
    apply_waitlist_checkbox,
    counts_as_sevadar,
    effective_sevadar_status_sql,
)
from app.services.sangat_centre_move import move_sangat_centre
from app.services.sangat_identity import (
    duplicate_candidate_payload,
    find_duplicate_candidates,
    find_duplicate_sangat_id,
    record_duplicate_review,
)
from app.services.sangat_list_export import (
    build_sangat_list_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.suburb_validation import validate_suburb

router = APIRouter(prefix="/sangat", tags=["sangat"])
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class SangatListItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None  # "MALE" | "FEMALE" | null
    mobile: Optional[str] = None
    status: str
    suburb: Optional[str] = None  # from linked family (Decision 031)
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    seva_area: Optional[str] = None  # "Category · Area" for active non-noise seva
    family_id: Optional[str] = None
    family_label: Optional[str] = None  # the family's canonical human reference
    # Every distinct surname in the household, so a list row can name the
    # household rather than repeating this person's own surname.
    family_surnames: list[str] = []
    photo_url: Optional[str] = None  # /api/v1/files/{id} for the current photo, else null


class SangatListResponse(SQLModel):
    total: int
    items: list[SangatListItem]


class DuplicateCandidateRequest(SQLModel):
    model_config = ConfigDict(extra="forbid")
    centre_id: str = Field(min_length=1, max_length=36)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    name: Optional[str] = Field(default=None, max_length=255)
    mobile: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=255)
    suburb: Optional[str] = Field(default=None, max_length=100)
    emergency_contacts: list[dict[str, object]] = Field(default_factory=list)
    exclude_sangat_id: Optional[str] = Field(default=None, max_length=36)


class DuplicateCandidateRead(SQLModel):
    candidate_id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    score: int
    reasons: list[str]
    centre_id: Optional[str] = None
    centre_name: Optional[str] = None
    suburb: Optional[str] = None
    emergency_contacts: list[dict[str, object]] = Field(default_factory=list)
    status: Optional[str] = None


class HouseholdSangat(SQLModel):
    id: str
    human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_sevadar: bool


class SangatSevadarSummary(SQLModel):
    id: str
    status: str
    has_active_seva: bool = False
    # Sevadar-owned waitlist / Pipeline fields (shown on the Sangat waitlist form).
    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None


class SangatWaitlistPayload(SQLModel):
    """Default SATSANG waitlist checkbox and its Sevadar-owned fields."""

    model_config = ConfigDict(extra="forbid")

    on_waitlist: bool
    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None


class SangatDetail(SQLModel):
    id: str
    centre_id: Optional[str] = None
    centre_name: Optional[str] = None
    human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    title: Optional[str] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: Optional[str] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    status: str
    # Household address fields are owned by the linked family (Decision 031).
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    contact_preference: Optional[str] = None
    comments: Optional[str] = None
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    sevadar_human_ref: Optional[str] = None
    sevadar: Optional[SangatSevadarSummary] = None
    seva_area: Optional[str] = None
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    on_waitlist: bool = False
    waitlist_entry_id: Optional[str] = None
    photo_url: Optional[str] = None  # /api/v1/files/{id} for the current photo, else null
    phone_tree: Optional[PhoneTreeFileRead] = None
    household: list[HouseholdSangat] = []


class SangatUpdate(SQLModel):
    """Editable fields on a sangat person (contact + status)."""

    model_config = ConfigDict(extra="forbid")

    # Moving a person between centres this database holds. The human reference
    # is namespaced by the database's owning centre, not the person's, so it is
    # deliberately left alone: reissuing one in another centre's namespace would
    # collide with that centre's own database.
    centre_id: Optional[str] = Field(default=None, max_length=36)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    # Household address is owned by the linked family.
    suburb: Optional[str] = None

    status: Optional[str] = None
    comments: Optional[str] = None
    contact_preference: Optional[str] = None
    # The nested payload keeps Sevadar-owned fields out of Sangat's schema.
    waitlist: Optional[SangatWaitlistPayload] = None

    _check_first_name = field_validator("first_name")(require_text("First name"))
    _check_last_name = field_validator("last_name")(require_text("Family name"))
    _check_gender = field_validator("gender")(reject_null("Gender"))
    _check_status = field_validator("status")(reject_null("Status"))


class FamilyCreateInline(SQLModel):
    """Create a household when creating or assigning a sangat person."""

    suburb: str = Field(
        min_length=1,
        regex=r".*\S.*",
        schema_extra={"pattern": r".*\S.*"},
    )
    state: Optional[AustralianState] = None
    postcode: Optional[str] = Field(default=None, max_length=4)
    comments: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("suburb")
    @classmethod
    def suburb_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Suburb must contain text.")
        return value


class SangatCreate2(SQLModel):
    """Create a brand-new sangat person (Add sangat form)."""

    centre_id: str
    first_name: str = Field(max_length=100)
    last_name: str = Field(max_length=255)
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: GenderEnum
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    contact_preference: Optional[ContactPreference] = None
    comments: Optional[str] = None
    waitlist: Optional[SangatWaitlistPayload] = None
    duplicate_action: Literal["CREATE_SEPARATE", "USE_EXISTING"] | None = None
    duplicate_candidate_id: Optional[str] = None
    duplicate_score: Optional[int] = Field(default=None, ge=0, le=100)
    duplicate_field_decisions: dict[str, object] = Field(default_factory=dict)

    _check_first_name = field_validator("first_name")(require_text("First name"))
    _check_last_name = field_validator("last_name")(require_text("Family name"))

    family_id: Optional[str] = Field(
        default=None,
        min_length=1,
        regex=r"^\S+$",
        schema_extra={"pattern": r"^\S+$"},
    )
    family: Optional[FamilyCreateInline] = None

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "oneOf": [
                {
                    "type": "object",
                    "required": ["family_id"],
                    "properties": {
                        "family_id": {"type": "string"},
                        "family": {"enum": []},
                    },
                },
                {
                    "type": "object",
                    "required": ["family"],
                    "properties": {
                        "family": {"$ref": "#/components/schemas/FamilyCreateInline"},
                        "family_id": {"enum": []},
                    },
                },
            ]
        },
    )

    @model_validator(mode="after")
    def _require_family_choice(self) -> SangatCreate2:
        has_family_id = "family_id" in self.model_fields_set
        has_family = "family" in self.model_fields_set
        if has_family_id and has_family:
            raise ValueError("Provide family_id or family, not both.")
        if has_family_id and not (self.family_id or "").strip():
            raise ValueError("family_id must not be blank.")
        if not has_family_id and not has_family:
            raise ValueError("family_id or family (with suburb) is required.")
        if has_family and self.family is None:
            raise ValueError("family must not be null.")
        return self


# ---------------------------------------------------------------------------
# Families router (declared here; mounted via families_router below)
# ---------------------------------------------------------------------------

families_router = APIRouter(prefix="/families", tags=["families"])


class FamilySangatItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    mobile: Optional[str] = None
    contact_preference: Optional[str] = None
    is_sevadar: bool
    sevadar_id: Optional[str] = None
    relationship: Optional[str] = None
    # Photos hang off the sevadar record, so only a member who is one has a
    # picture; everyone else falls back to initials.
    photo_url: Optional[str] = None


class FamilyItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    suburb: Optional[str] = None
    state: Optional[AustralianState] = None
    postcode: Optional[str] = None
    comments: Optional[str] = None
    centre_id: Optional[str] = None
    sangat_count: int
    sevadar_count: int
    sangats: list[FamilySangatItem] = []
    phone_tree: Optional[PhoneTreeFileRead] = None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

# Seva noise exclusions (mirrors sevadars.py constants)
_EXCLUDED_AREA_NAMES = {"Attendance Register"}
_EXCLUDED_EVENT_TYPE_CODES = {MASTER_TOUR_EVENT_TYPE_CODE}


def _resolve_seva_area_label(db, sevadar_id: str, exclude_et_ids: set[str]) -> Optional[str]:
    """Return "Category · Area" string for the sevadar's most recent active non-noise seva."""
    rows = db.execute(
        text(
            "SELECT sv.seva_area_id "
            "FROM seva sv "
            "WHERE sv.sevadar_id = :sid "
            "AND sv.status = 'ACTIVE' "
            "AND sv.deleted_at IS NULL "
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
    rows = db.execute(
        text("SELECT id FROM event_type WHERE code = :code"),
        {"code": MASTER_TOUR_EVENT_TYPE_CODE},
    ).all()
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
            "SELECT id, deleted_at, status FROM waitlist_entry "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid LIMIT 1"
        ),
        {"sid": sangat_id, "tid": type_id},
    ).first()
    if existing is not None:
        # Removed on the waitlist screen (status only) or soft-deleted by the
        # tick-box: either way revive at the back of the queue.
        if existing[1] is not None or existing[2] == "REMOVED":
            pos = _next_waitlist_position(db, centre_id, type_id)
            db.execute(
                text(
                    "UPDATE waitlist_entry SET deleted_at = NULL, removed_at = NULL, "
                    "position = :pos, status = 'WAITING', updated_by = :uid, "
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
    """Soft-remove the active default SATSANG entry for this sangat person."""
    type_id = _satsang_type_id(db)
    if type_id is None:
        return
    now = utc_now_naive()
    active = db.execute(
        text(
            "SELECT id, centre_id FROM waitlist_entry "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"sid": sangat_id, "tid": type_id},
    ).all()
    if not active:
        return
    db.execute(
        text(
            "UPDATE waitlist_entry SET deleted_at = :now, removed_at = :now, "
            "status = 'REMOVED', updated_by = :uid, updated_at = :now "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"now": now, "sid": sangat_id, "tid": type_id, "uid": user_id},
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


def _apply_waitlist_request(
    db,
    *,
    sangat_id: str,
    centre_id: str,
    on_waitlist: bool,
    fields: dict[str, object],
    actor_id: str,
) -> None:
    try:
        apply_waitlist_checkbox(
            db,
            sangat_id,
            centre_id,
            on_waitlist,
            fields,
            actor_id,
        )
    except BlockedSevadarError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MissingPipelineFieldsError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except PipelineError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


# ---------------------------------------------------------------------------
# POST /sangat/duplicate-candidates
# ---------------------------------------------------------------------------


@router.post(
    "/duplicate-candidates",
    response_model=list[DuplicateCandidateRead],
    dependencies=[Depends(require_permission("sangat.read"))],
)
def review_duplicate_candidates(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: DuplicateCandidateRequest,
) -> list[DuplicateCandidateRead]:
    assert_centre_permission(access, "sangat.write", body.centre_id)
    candidates = find_duplicate_candidates(
        db,
        body.model_dump(exclude={"centre_id", "exclude_sangat_id"}),
        exclude_sangat_id=body.exclude_sangat_id,
    )
    audit_service.record_registered(
        db,
        action="sangat.duplicate_candidates.review",
        entity_type="centre",
        entity_id=body.centre_id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="candidate_count",
        old_value=None,
        new_value=len(candidates),
    )
    payloads: list[DuplicateCandidateRead] = []
    for item in candidates:
        payloads.append(
            DuplicateCandidateRead.model_validate(
                duplicate_candidate_payload(
                    item,
                    redact_personal=not access.is_national and item.centre_id != body.centre_id,
                )
            )
        )
    return payloads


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
    search: Optional[str] = Query(default=None, max_length=100),
    gender: Optional[str] = Query(default=None, description="MALE | FEMALE"),
    filter: Optional[str] = Query(default="all", description="all | sevadars | non_sevadars"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    suburb: Optional[str] = Query(
        default=None,
        description="Case-insensitive contains match on household suburb",
    ),
    on_waitlist: Optional[bool] = Query(default=None, description="Has an active waitlist entry"),
    contactable: Optional[bool] = Query(
        default=None,
        description="Has at least one mobile or alternate phone number",
    ),
    one_per_family: bool = Query(
        default=False,
        description="Return one representative per household; ungrouped people remain separate",
    ),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> SangatListResponse:
    """List all sangat people enriched with sevadar and family data.

    Scoped to the user's centres (national users see all). Searchable by sangat
    name or phone number. Filterable by sevadar membership (filter), gender,
    status, suburb, waitlist presence, whether a phone number is available and
    optionally one representative per household. Uses raw SQL to project sangat
    fields and avoid the legacy mixed-case 'title' enum issue.
    """
    exclude_et_ids = _get_exclude_et_ids(db)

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

    suburb_term = suburb_contains_param(suburb)
    if suburb_term is not None:
        # Correlated EXISTS (not a JOIN) — a sangat person can have multiple addresses;
        # joining would fan out the row and inflate total.
        where_parts.append(
            "EXISTS (SELECT 1 FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            f"WHERE fm.sangat_id = m.id AND {suburb_contains_sql()})"
        )
        params["suburb"] = suburb_term

    if on_waitlist is not None:
        # The Sangat checkbox represents only the centre's default SATSANG queue.
        exists_sql = (
            "EXISTS (SELECT 1 FROM waitlist_entry we "
            "JOIN waitlist_type wt ON wt.id = we.waitlist_type_id "
            "WHERE we.sangat_id = m.id AND wt.code = 'SATSANG' "
            "AND we.deleted_at IS NULL AND we.status <> 'REMOVED')"
        )
        where_parts.append(exists_sql if on_waitlist else f"NOT {exists_sql}")

    if contactable is not None:
        contactable_sql = (
            "(NULLIF(TRIM(COALESCE(m.mobile, '')), '') IS NOT NULL OR "
            "NULLIF(TRIM(COALESCE(m.alt_phone, '')), '') IS NOT NULL)"
        )
        where_parts.append(contactable_sql if contactable else f"NOT {contactable_sql}")

    # Sevadar filter join clause — Pipeline rows are waitlist placeholders, not sevadars.
    effective_sv = effective_sevadar_status_sql("sv")
    filter_val = (filter or "all").lower()
    if filter_val == "sevadars":
        join_clause = f"JOIN sevadar sv ON sv.sangat_id = m.id AND {effective_sv}"
    elif filter_val == "non_sevadars":
        join_clause = f"LEFT JOIN sevadar sv ON sv.sangat_id = m.id AND {effective_sv}"
        where_parts.append("sv.id IS NULL")
    else:
        join_clause = "LEFT JOIN sevadar sv ON sv.sangat_id = m.id"

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    if one_per_family:
        # Apply all filters first, then retain one stable representative per
        # household. Ungrouped people partition by their own ID.
        ranked_sql = f"""
            SELECT
                m.id,
                m.first_name,
                m.last_name,
                m.gender,
                COALESCE(
                    NULLIF(TRIM(m.mobile), ''),
                    NULLIF(TRIM(m.alt_phone), '')
                ) AS mobile,
                m.status,
                sv.id AS sevadar_id,
                sv.status AS sevadar_status,
                ROW_NUMBER() OVER (
                    PARTITION BY COALESCE(fm_representative.family_id, m.id)
                    ORDER BY
                        CASE WHEN NULLIF(TRIM(COALESCE(m.mobile, '')), '') IS NOT NULL
                             OR NULLIF(TRIM(COALESCE(m.alt_phone, '')), '') IS NOT NULL
                             THEN 0 ELSE 1 END,
                        LOWER(COALESCE(m.first_name, '')),
                        LOWER(COALESCE(m.last_name, '')),
                        m.id
                ) AS household_rank
            FROM sangat m
            {join_clause}
            LEFT JOIN family_sangat fm_representative ON fm_representative.sangat_id = m.id
            {where_sql}
        """
        count_sql = f"""
            SELECT COUNT(*) FROM ({ranked_sql}) ranked_people
            WHERE ranked_people.household_rank = 1
        """
        main_sql = f"""
            SELECT id, first_name, last_name, gender, mobile, status,
                   sevadar_id, sevadar_status
            FROM ({ranked_sql}) ranked_people
            WHERE ranked_people.household_rank = 1
            ORDER BY first_name, last_name
            LIMIT :limit OFFSET :offset
        """
    else:
        count_sql = f"""
            SELECT COUNT(DISTINCT m.id)
            FROM sangat m
            {join_clause}
            {where_sql}
        """
        # Project only safe columns; avoid the title enum.
        main_sql = f"""
            SELECT
                m.id,
                m.first_name,
                m.last_name,
                m.gender,
                COALESCE(
                    NULLIF(TRIM(m.mobile), ''),
                    NULLIF(TRIM(m.alt_phone), '')
                ) AS mobile,
                m.status,
                sv.id AS sevadar_id,
                sv.status AS sevadar_status
            FROM sangat m
            {join_clause}
            {where_sql}
            ORDER BY m.first_name, m.last_name
            LIMIT :limit OFFSET :offset
        """

    total_row = db.execute(text(count_sql), params).first()
    total = total_row[0] if total_row else 0
    params["limit"] = limit
    params["offset"] = offset
    sangat_rows = db.execute(text(main_sql), params).all()

    if not sangat_rows:
        return SangatListResponse(total=total, items=[])

    sangat_ids = [r[0] for r in sangat_rows]
    sangat_refs = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=sangat_ids,
    )

    # Batch-load family membership + household suburb for all returned sangat people
    placeholders = ",".join(f"'{sid}'" for sid in sangat_ids)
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
    family_refs = current_human_references(
        db,
        entity_type="family",
        entity_uuids=[value[0] for value in sangat_family.values()],
    )

    # A household can hold more than one surname, and the row has to name the
    # household rather than this person. Ordered by name so the title is stable
    # between requests, and de-duplicated case-insensitively because the same
    # family is often entered with inconsistent capitalisation.
    family_ids = sorted({value[0] for value in sangat_family.values() if value[0]})
    family_surnames: dict[str, list[str]] = {}
    if family_ids:
        keyed = {f"fid{index}": family_id for index, family_id in enumerate(family_ids)}
        surname_rows = db.execute(
            text(
                "SELECT fm.family_id, m.last_name FROM family_sangat fm "
                "JOIN sangat m ON m.id = fm.sangat_id "
                f"WHERE fm.family_id IN ({','.join(f':{key}' for key in keyed)}) "
                "ORDER BY fm.family_id, m.last_name"
            ),
            keyed,
        ).all()
        for row_family_id, row_last_name in surname_rows:
            name = (row_last_name or "").strip()
            if not name:
                continue
            names = family_surnames.setdefault(row_family_id, [])
            if not any(existing.casefold() == name.casefold() for existing in names):
                names.append(name)

    # Batch-load current Sevadar photo file id for all returned people
    photo_rows = db.execute(
        text(
            f"SELECT s.sangat_id, s.photo_file_id FROM sevadar s "
            f"WHERE s.sangat_id IN ({placeholders})"
        )
    ).all()
    sangat_photo: dict[str, str] = {r[0]: r[1] for r in photo_rows if r[1]}

    items: list[SangatListItem] = []
    for row in sangat_rows:
        (
            sid,
            first_name,
            last_name,
            gender_raw,
            mobile,
            sangat_status,
            sevadar_id,
            sevadar_status,
        ) = row

        is_sevadar = counts_as_sevadar(sevadar_status)
        # seva_area label — one per-sevadar query (acceptable for paginated 50-row pages)
        seva_area: Optional[str] = None
        if is_sevadar:
            seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids)

        fam_data = sangat_family.get(sid)
        family_id = fam_data[0] if fam_data else None
        family_label = family_refs.get(family_id)
        suburb = fam_data[1] if fam_data else None

        items.append(
            SangatListItem(
                id=sid,
                human_ref=sangat_refs.get(sid),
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
                family_surnames=family_surnames.get(family_id, []) if family_id else [],
                photo_url=_photo_url(sangat_photo.get(sid) if is_sevadar else None, "thumbnail"),
            )
        )

    return SangatListResponse(total=total, items=items)


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV sangat person list export",
        }
    },
)
def export_sangats_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    centre_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=100),
    gender: Optional[str] = Query(default=None, description="MALE | FEMALE"),
    filter: Optional[str] = Query(default="all", description="all | sevadars | non_sevadars"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    suburb: Optional[str] = Query(
        default=None,
        description="Case-insensitive contains match on household suburb",
    ),
    on_waitlist: Optional[bool] = Query(default=None, description="Has an active waitlist entry"),
    limit: int = Query(default=10000, ge=1, le=10000),
) -> Response:
    """Export sangat people matching the list filters (Spec 10 EXP-02)."""
    filter_kwargs = {
        "centre_id": centre_id,
        "search": search,
        "filter": filter,
        "gender": gender,
        "status": status_filter,
        "suburb": suburb,
        "on_waitlist": on_waitlist,
        "limit": limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "sangat.export", centre_id)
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
                db,
                allowed_centres=audit_centres,
                **filter_kwargs,
            ),
            reason="sangat.export",
        )
        raise

    if centre_id is not None and db.get(Centre, centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                db,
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
                db,
                allowed_centres=None if scoped is None else set(scoped),
                **filter_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="sangat.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_sangat_list_export(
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

    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=public_export_headers(result),
    )


# ---------------------------------------------------------------------------
# GET /sangat/{id}
# ---------------------------------------------------------------------------


def _phone_tree_file_read(file_row: StoredFile) -> PhoneTreeFileRead:
    uploaded_at = (
        file_row.created_at.isoformat()
        if hasattr(file_row.created_at, "isoformat")
        else str(file_row.created_at)
    )
    return PhoneTreeFileRead(
        file_id=file_row.id,
        original_filename=file_row.original_filename,
        size_bytes=file_row.size_bytes,
        uploaded_at=uploaded_at,
        url=f"/api/v1/files/{file_row.id}",
    )


def _phone_tree_read(db, file_id: str | None) -> PhoneTreeFileRead | None:
    if not file_id:
        return None
    file_row = db.get(StoredFile, file_id)
    if file_row is None or file_row.deleted_at is not None:
        return None
    return _phone_tree_file_read(file_row)


def _phone_tree_reads(db, file_ids: list[str]) -> dict[str, PhoneTreeFileRead]:
    if not file_ids:
        return {}
    files = db.exec(
        select(StoredFile).where(
            StoredFile.id.in_(file_ids),
            StoredFile.deleted_at.is_(None),
        )
    ).all()
    return {file_row.id: _phone_tree_file_read(file_row) for file_row in files}


def _build_sangat_detail(db, sangat_id: str) -> SangatDetail:
    """Assemble the full SangatDetail (contact + sevadar + family + household).

    Shared by GET /sangat/{id}, and reused by PATCH/POST so a write returns the
    same enriched shape the read endpoint produces. Raises 404 if not found.
    """
    exclude_et_ids = _get_exclude_et_ids(db)

    row = db.execute(
        text(
            "SELECT m.id, m.centre_id, c.name, m.first_name, m.last_name, m.gender, m.mobile, "
            "m.alt_phone, m.status, m.contact_preference, m.comments, "
            "m.title, m.middle_name, m.preferred_name, sv.photo_file_id "
            "FROM sangat m LEFT JOIN sevadar sv ON sv.sangat_id = m.id "
            "LEFT JOIN centre c ON c.id = m.centre_id "
            "WHERE m.id = :sid"
        ),
        {"sid": sangat_id},
    ).first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")

    (
        mid,
        centre_id,
        centre_name,
        first_name,
        last_name,
        gender_raw,
        mobile,
        alt_phone,
        m_status,
        contact_pref,
        comments,
        title,
        middle_name,
        preferred_name,
        photo_file_id,
    ) = row

    # Waitlist tick-box state — active default SATSANG entry.
    wl_row = db.execute(
        text(
            "SELECT we.id FROM waitlist_entry we "
            "JOIN waitlist_type wt ON wt.id = we.waitlist_type_id "
            "WHERE we.sangat_id = :sid AND wt.code = 'SATSANG' "
            "AND we.deleted_at IS NULL AND we.status <> 'REMOVED' LIMIT 1"
        ),
        {"sid": mid},
    ).first()
    on_waitlist = wl_row is not None
    waitlist_entry_id = wl_row[0] if wl_row else None

    sv_row = db.execute(
        text(
            "SELECT id, status, "
            "EXISTS (SELECT 1 FROM seva WHERE sevadar_id = sevadar.id "
            "AND status = 'ACTIVE' AND deleted_at IS NULL) AS has_active_seva, "
            "birth_year, current_occupation "
            "FROM sevadar WHERE sangat_id = :sid LIMIT 1"
        ),
        {"sid": mid},
    ).first()
    is_sevadar = sv_row is not None and counts_as_sevadar(sv_row[1])
    sevadar_id: Optional[str] = None
    sevadar_summary: Optional[SangatSevadarSummary] = None
    seva_area: Optional[str] = None
    if sv_row is not None:
        sevadar_id = sv_row[0]
        sevadar_summary = SangatSevadarSummary(
            id=sv_row[0],
            status=sv_row[1],
            has_active_seva=bool(sv_row[2]),
            birth_year=sv_row[3],
            current_occupation=sv_row[4],
        )
        if is_sevadar:
            seva_area = _resolve_seva_area_label(db, sevadar_id, exclude_et_ids)

    # Family membership + household address (Decision 031)
    fam_row = db.execute(
        text(
            "SELECT fm.family_id, f.suburb AS f_suburb, f.postcode AS f_postcode, "
            "f.phone_tree_file_id "
            "FROM family_sangat fm JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": mid},
    ).first()
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    phone_tree_file_id: Optional[str] = None
    household: list[HouseholdSangat] = []

    if fam_row:
        family_id = fam_row[0]
        family_label = current_human_references(
            db,
            entity_type="family",
            entity_uuids=[family_id],
        ).get(family_id)
        suburb = fam_row[1]
        postcode = fam_row[2]
        phone_tree_file_id = fam_row[3]

        # Household = other sangat people in same family
        hh_rows = db.execute(
            text(
                "SELECT fm2.sangat_id, m2.first_name, m2.last_name, "
                f"(sv2.id IS NOT NULL AND {effective_sevadar_status_sql('sv2')}) AS is_sv "
                "FROM family_sangat fm2 "
                "JOIN sangat m2 ON m2.id = fm2.sangat_id "
                "LEFT JOIN sevadar sv2 ON sv2.sangat_id = fm2.sangat_id "
                "WHERE fm2.family_id = :fid AND fm2.sangat_id != :sid"
            ),
            {"fid": family_id, "sid": mid},
        ).all()
        household_refs = current_human_references(
            db,
            entity_type="sangat",
            entity_uuids=[hr[0] for hr in hh_rows],
        )
        for hr in hh_rows:
            household.append(
                HouseholdSangat(
                    id=hr[0],
                    human_ref=household_refs.get(hr[0]),
                    first_name=hr[1],
                    last_name=hr[2],
                    is_sevadar=bool(hr[3]),
                )
            )

    sangat_ref = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=[mid],
    ).get(mid)
    sevadar_ref = (
        current_human_references(
            db,
            entity_type="sevadar",
            entity_uuids=[sevadar_id],
        ).get(sevadar_id)
        if sevadar_id
        else None
    )

    return SangatDetail(
        id=mid,
        centre_id=centre_id,
        centre_name=centre_name,
        human_ref=sangat_ref,
        first_name=first_name,
        last_name=last_name,
        title=title,
        middle_name=middle_name,
        preferred_name=preferred_name,
        gender=gender_raw,
        mobile=mobile,
        alt_phone=alt_phone,
        status=m_status,
        suburb=suburb,
        postcode=postcode,
        contact_preference=contact_pref,
        comments=comments,
        is_sevadar=is_sevadar,
        sevadar_id=sevadar_id,
        sevadar=sevadar_summary,
        sevadar_human_ref=sevadar_ref,
        seva_area=seva_area,
        family_id=family_id,
        family_label=family_label,
        on_waitlist=on_waitlist,
        waitlist_entry_id=waitlist_entry_id,
        photo_url=_photo_url(photo_file_id if is_sevadar else None, "profile"),
        phone_tree=_phone_tree_read(db, phone_tree_file_id),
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
        text("SELECT centre_id FROM sangat WHERE id = :sid"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, row[0])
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
    """Create a sangat person and link them to a family (Decision 031).

    Requires ``family_id`` (join existing) or ``family`` with required suburb.
    """
    assert_centre_access(access, body.centre_id)
    suburb = body.family.suburb if body.family is not None else None
    if body.family_id:
        family_row = db.execute(
            text("SELECT suburb FROM family WHERE id = :fid AND centre_id = :cid"),
            {"fid": body.family_id, "cid": body.centre_id},
        ).first()
        suburb = family_row[0] if family_row else None
    submitted = {
        "first_name": body.first_name,
        "last_name": body.last_name,
        "mobile": body.mobile,
        "suburb": suburb,
    }

    candidates = find_duplicate_candidates(db, submitted)
    threshold = effective_duplicate_threshold(db, body.centre_id)

    def high(candidate) -> bool:
        return (
            candidate.score >= threshold
            and any(reason.startswith("name_") for reason in candidate.reasons)
            and any(reason in {"mobile_exact", "email_exact"} for reason in candidate.reasons)
        )

    likely = [candidate for candidate in candidates if high(candidate)]
    if likely and body.duplicate_action not in {"CREATE_SEPARATE", "USE_EXISTING"}:
        audit_service.record_registered(
            db,
            action="sangat.duplicate_candidates.blocked",
            entity_type="centre",
            entity_id=body.centre_id,
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="candidate_count",
            old_value=None,
            new_value=len(likely),
            reason="review_required",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DUPLICATE_REVIEW_REQUIRED",
                "message": "Review likely duplicate profiles before creating a new person.",
                "candidates": [
                    duplicate_candidate_payload(
                        item,
                        redact_personal=(
                            not access.is_national and item.centre_id != body.centre_id
                        ),
                    )
                    for item in candidates
                ],
            },
        )
    if body.duplicate_action == "USE_EXISTING":
        selected = next(
            (item for item in likely if item.candidate_id == body.duplicate_candidate_id), None
        )
        if selected is None or (
            body.duplicate_score is not None and body.duplicate_score != selected.score
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "DUPLICATE_CANDIDATE_CHANGED",
                    "message": "Candidate changed; review again.",
                },
            )
        assert_centre_access(access, selected.centre_id)
        decisions = body.duplicate_field_decisions
        updates: dict[str, object] = {}
        if (
            decisions.get("first_name") == "USE_SUBMITTED"
            or decisions.get("name") == "USE_SUBMITTED"
        ):
            updates["first_name"] = body.first_name
        if (
            decisions.get("last_name") == "USE_SUBMITTED"
            or decisions.get("name") == "USE_SUBMITTED"
        ):
            updates["last_name"] = body.last_name
        if decisions.get("mobile") == "USE_SUBMITTED":
            updates["mobile"] = body.mobile
        if updates:
            updates["updated_by"] = current_user.id
            sets = ", ".join(f"{field} = :{field}" for field in updates)
            db.execute(
                text(f"UPDATE sangat SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = :sid"),
                {**updates, "sid": selected.candidate_id},
            )
        if decisions.get("suburb") == "USE_SUBMITTED" and suburb:
            set_family_suburb_for_sangat(
                db,
                sangat_id=selected.candidate_id,
                centre_id=selected.centre_id,
                suburb=suburb,
                actor_id=current_user.id,
            )
        review = record_duplicate_review(
            db,
            {
                "centre_id": body.centre_id,
                "candidate_ids": [item.candidate_id for item in candidates],
                "candidate_scores": {item.candidate_id: item.score for item in candidates},
                "score": selected.score,
                "action": body.duplicate_action,
                "field_decisions": decisions,
                "result_sangat_id": selected.candidate_id,
                "linked_sangat_id": selected.candidate_id,
            },
            actor_id=current_user.id,
        )
        audit_service.record_registered(
            db,
            action="duplicate_review.record",
            entity_type="duplicate_review",
            entity_id=review.id,
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="decision",
            old_value=None,
            new_value=body.duplicate_action,
        )
        if body.waitlist is not None:
            waitlist: dict[str, Any] = body.waitlist.model_dump(exclude_unset=True)
            waitlist_fields: dict[str, object] = {
                key: waitlist[key]
                for key in ("birth_year", "current_occupation")
                if key in waitlist
            }
            _apply_waitlist_request(
                db,
                sangat_id=selected.candidate_id,
                centre_id=selected.centre_id,
                on_waitlist=bool(waitlist["on_waitlist"]),
                fields=waitlist_fields,
                actor_id=current_user.id,
            )

        db.commit()
        return _build_sangat_detail(db, selected.candidate_id)
    if body.family_id:
        require_family_in_centre(
            db,
            family_id=body.family_id,
            centre_id=body.centre_id,
            access_centre_check=lambda cid: assert_centre_access(access, cid),
        )
        family_id = body.family_id
    else:
        assert body.family is not None
        family_id = create_family(
            db,
            centre_id=body.centre_id,
            suburb=body.family.suburb,
            state=body.family.state,
            postcode=body.family.postcode,
            comments=body.family.comments,
            actor_id=current_user.id,
        )

    allocate_human_reference_for_request(
        db,
        entity_type="family",
        entity_uuid=family_id,
        centre_id=body.centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )

    sangat = Sangat(
        centre_id=body.centre_id,
        first_name=body.first_name,
        last_name=body.last_name,
        gender=body.gender,
        mobile=body.mobile,
        alt_phone=body.alt_phone,
        middle_name=body.middle_name,
        preferred_name=body.preferred_name,
        contact_preference=body.contact_preference or ContactPreference.UNSPECIFIED,
        comments=body.comments,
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
    new_sangat_id = sangat.id

    if body.title is not None:
        db.execute(
            text("UPDATE sangat SET title = :t WHERE id = :sid"),
            {"t": body.title.value, "sid": new_sangat_id},
        )

    link_sangat_to_family(
        db,
        sangat_id=new_sangat_id,
        family_id=family_id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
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

    if body.duplicate_action == "CREATE_SEPARATE" and candidates:
        review = record_duplicate_review(
            db,
            {
                "centre_id": body.centre_id,
                "candidate_ids": [item.candidate_id for item in candidates],
                "candidate_scores": {item.candidate_id: item.score for item in candidates},
                "score": max(item.score for item in candidates),
                "action": body.duplicate_action,
                "field_decisions": body.duplicate_field_decisions,
                "result_sangat_id": new_sangat_id,
                "linked_sangat_id": new_sangat_id,
            },
            actor_id=current_user.id,
        )
        audit_service.record_registered(
            db,
            action="duplicate_review.record",
            entity_type="duplicate_review",
            entity_id=review.id,
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="decision",
            old_value=None,
            new_value=body.duplicate_action,
        )

    if body.waitlist is not None:
        waitlist = body.waitlist.model_dump(exclude_unset=True)
        _apply_waitlist_request(
            db,
            sangat_id=new_sangat_id,
            centre_id=body.centre_id,
            on_waitlist=bool(waitlist["on_waitlist"]),
            fields={
                key: waitlist[key]
                for key in ("birth_year", "current_occupation")
                if key in waitlist
            },
            actor_id=current_user.id,
        )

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
    """Update an existing sangat person's contact / status fields.

    Sangat columns are written via raw SQL (mirrors sevadars.py — the legacy
    mixed-case ``title`` enum breaks ORM Sangat loads). Household suburb
    updates the linked family (Decision 031).
    """
    exists = db.execute(
        text("SELECT id, centre_id FROM sangat WHERE id = :sid"),
        {"sid": sangat_id},
    ).first()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    sangat_centre_id = exists[1]
    assert_centre_access(access, sangat_centre_id)

    data = body.model_dump(exclude_unset=True)

    requested_centre_id = data.pop("centre_id", None)

    before_row = db.execute(
        text(
            "SELECT first_name, last_name, gender, mobile, alt_phone, title, "
            "middle_name, preferred_name, status, comments, contact_preference "
            "FROM sangat WHERE id = :sid"
        ),
        {"sid": sangat_id},
    ).first()
    if before_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    audit_before = {
        "centre_id": sangat_centre_id,
        "first_name": before_row[0],
        "last_name": before_row[1],
        "gender": before_row[2],
        "mobile": before_row[3],
        "alt_phone": before_row[4],
        "title": before_row[5],
        "middle_name": before_row[6],
        "preferred_name": before_row[7],
        "status": before_row[8],
        "comments": before_row[9],
        "contact_preference": before_row[10],
    }
    audit_after = dict(audit_before)

    if "status" in data and data["status"] is not None:
        try:
            data["status"] = SangatStatus(data["status"]).value
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {data['status']}",
            )

    sangat_cols: dict[str, object] = {}
    for k in (
        "first_name",
        "last_name",
        "gender",
        "mobile",
        "alt_phone",
        "title",
        "middle_name",
        "preferred_name",
        "status",
        "comments",
        "contact_preference",
    ):
        if k in data:
            v = data[k]
            sangat_cols[k] = v.value if hasattr(v, "value") else v
            audit_after[k] = sangat_cols[k]

    if any(k in sangat_cols for k in ("first_name", "last_name", "mobile")):
        duplicate_id = find_duplicate_sangat_id(
            db,
            centre_id=sangat_centre_id,
            first_name=audit_after.get("first_name"),
            last_name=audit_after.get("last_name"),
            mobile=audit_after.get("mobile"),
            exclude_sangat_id=sangat_id,
        )
        if duplicate_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "A sangat person with the same first name, last name and mobile "
                    f"already exists in that centre (id={duplicate_id})."
                ),
            )

    if sangat_cols:
        sangat_cols["updated_by"] = current_user.id
        sets = ", ".join(f"{c} = :{c}" for c in sangat_cols)
        params = dict(sangat_cols)
        params["sid"] = sangat_id
        db.execute(
            text(f"UPDATE sangat SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE id = :sid"),
            params,
        )

    # After the column writes, so the move's duplicate check compares the names
    # the person ends up with.
    destination_centre_id = move_sangat_centre(
        db,
        sangat_id=sangat_id,
        destination_centre_id=requested_centre_id,
        access=access,
        actor_id=current_user.id,
    )
    if destination_centre_id is not None:
        audit_after["centre_id"] = destination_centre_id

    # Everything below acts on the person as they now are. A move has already
    # rewritten their centre_id, and these helpers check it or write rows
    # against it, so the centre just left would make them reject the save.
    current_centre_id = destination_centre_id or sangat_centre_id

    if body.waitlist is not None:
        waitlist = body.waitlist.model_dump(exclude_unset=True)
        _apply_waitlist_request(
            db,
            sangat_id=sangat_id,
            centre_id=current_centre_id,
            on_waitlist=bool(waitlist["on_waitlist"]),
            fields={
                key: waitlist[key]
                for key in ("birth_year", "current_occupation")
                if key in waitlist
            },
            actor_id=current_user.id,
        )
    if data.get("suburb") is not None:
        set_family_suburb_for_sangat(
            db,
            sangat_id=sangat_id,
            centre_id=current_centre_id,
            suburb=data["suburb"],
            actor_id=current_user.id,
        )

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
    """Assign a sangat person to a family.

    Join an existing family with ``family_id``, or create a new household with
    required ``suburb`` (optional state/postcode/comments). A person always
    belongs to exactly one family after this call (Decision 031).
    """

    family_id: Optional[str] = Field(
        default=None,
        min_length=1,
        regex=r"^\S+$",
        schema_extra={"pattern": r"^\S+$"},
    )
    suburb: Optional[str] = Field(
        default=None,
        min_length=1,
        regex=r".*\S.*",
        schema_extra={"pattern": r".*\S.*"},
    )
    state: Optional[AustralianState] = None
    postcode: Optional[str] = Field(default=None, max_length=4)
    comments: Optional[str] = Field(default=None, max_length=2000)

    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {
                    "type": "object",
                    "required": ["family_id"],
                    "properties": {
                        "family_id": {"type": "string"},
                        "suburb": {"enum": []},
                        "state": {"enum": []},
                        "postcode": {"enum": []},
                        "comments": {"enum": []},
                    },
                },
                {
                    "type": "object",
                    "required": ["suburb"],
                    "properties": {
                        "suburb": {"type": "string"},
                        "family_id": {"enum": []},
                    },
                },
            ]
        }
    )

    @model_validator(mode="after")
    def _require_join_or_create(self) -> FamilyAssign:
        has_family_id = "family_id" in self.model_fields_set
        creation_fields = {"suburb", "state", "postcode", "comments"}
        has_creation_fields = bool(self.model_fields_set & creation_fields)
        if has_family_id and has_creation_fields:
            raise ValueError("Provide family_id or suburb for a new family, not both.")
        if has_family_id and not (self.family_id or "").strip():
            raise ValueError("family_id must not be blank.")
        if not has_family_id and not (self.suburb or "").strip():
            raise ValueError("family_id or suburb is required.")
        return self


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
    """Join an existing family or create a new household with suburb."""
    row = db.execute(
        text("SELECT id, centre_id FROM sangat WHERE id = :sid"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    sangat_centre_id = row[1]
    assert_centre_access(access, sangat_centre_id)

    if body.family_id:
        require_family_in_centre(
            db,
            family_id=body.family_id,
            centre_id=sangat_centre_id,
            access_centre_check=lambda cid: assert_centre_access(access, cid),
        )
        family_id = body.family_id
    else:
        family_id = create_family(
            db,
            centre_id=sangat_centre_id,
            suburb=body.suburb or "",
            state=body.state,
            postcode=body.postcode,
            comments=body.comments,
            actor_id=current_user.id,
        )

    allocate_human_reference_for_request(
        db,
        entity_type="family",
        entity_uuid=family_id,
        centre_id=sangat_centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )

    link_sangat_to_family(
        db,
        sangat_id=sangat_id,
        family_id=family_id,
        actor_id=current_user.id,
        centre_id=sangat_centre_id,
    )
    db.commit()
    return _build_sangat_detail(db, sangat_id)


def _family_phone_tree_row(db, family_id: str):
    return db.execute(
        text("SELECT centre_id, phone_tree_file_id FROM family WHERE id = :fid"),
        {"fid": family_id},
    ).first()


def _read_bounded_upload(file: UploadFile) -> bytes:
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — max {settings.MAX_UPLOAD_MB} MB.",
        )
    return raw


@families_router.post(
    "/{family_id}/phone-tree",
    response_model=PhoneTreeFileRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def upload_family_phone_tree(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    family_id: str,
    file: UploadFile = FileParam(...),
) -> PhoneTreeFileRead:
    """Upload or replace household phone-tree form."""
    row = _family_phone_tree_row(db, family_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    centre_id, old_file_id = row
    assert_centre_permission(access, "sangat.write", centre_id)
    stored = ingest_document(
        db,
        entity_type="family",
        entity_id=family_id,
        document_type="phone_tree",
        raw=_read_bounded_upload(file),
        original_filename=file.filename,
        created_by=current_user.id,
        commit=False,
    )
    try:
        updated = db.execute(
            text(
                "UPDATE family SET phone_tree_file_id = :file_id, updated_by = :user_id, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = :family_id "
                "AND ((phone_tree_file_id = :old_file_id) "
                "OR (:old_file_id IS NULL AND phone_tree_file_id IS NULL))"
            ),
            {
                "file_id": stored.id,
                "user_id": current_user.id,
                "family_id": family_id,
                "old_file_id": old_file_id,
            },
        )
        if updated.rowcount != 1:
            raise HTTPException(
                status_code=409, detail="Phone-tree changed; refresh and try again."
            )
        audit_service.record_registered(
            db,
            action="family.phone_tree_replace" if old_file_id else "family.phone_tree_upload",
            entity_type="family",
            entity_id=family_id,
            actor_id=current_user.id,
            centre_id=centre_id,
            field="phone_tree_file_id",
            old_value="set" if old_file_id else None,
            new_value="set",
        )
        if old_file_id:
            soft_delete_file(db, old_file_id, current_user.id, commit=False)
        db.commit()
    except Exception:
        db.rollback()
        if db.get(StoredFile, stored.id) is None:
            try:
                get_storage().delete(stored.storage_key)
            except Exception:
                logger.exception(
                    "Failed to remove unattached phone-tree blob",
                    extra={"storage_key": stored.storage_key},
                )
        else:
            soft_delete_file(db, stored.id, current_user.id)
        raise
    return _phone_tree_file_read(stored)


@families_router.delete(
    "/{family_id}/phone-tree",
    dependencies=[Depends(require_permission("sangat.write"))],
)
def delete_family_phone_tree(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    family_id: str,
) -> dict[str, bool]:
    """Remove current household phone-tree form while retaining audit history."""
    row = _family_phone_tree_row(db, family_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    centre_id, old_file_id = row
    assert_centre_permission(access, "sangat.write", centre_id)
    if old_file_id is None:
        return {"deleted": False}
    updated = db.execute(
        text(
            "UPDATE family SET phone_tree_file_id = NULL, updated_by = :user_id, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = :family_id "
            "AND phone_tree_file_id = :old_file_id"
        ),
        {
            "user_id": current_user.id,
            "family_id": family_id,
            "old_file_id": old_file_id,
        },
    )
    if updated.rowcount != 1:
        raise HTTPException(status_code=409, detail="Phone-tree changed; refresh and try again.")
    audit_service.record_registered(
        db,
        action="family.phone_tree_delete",
        entity_type="family",
        entity_id=family_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="phone_tree_file_id",
        old_value="set",
        new_value=None,
    )
    soft_delete_file(db, old_file_id, current_user.id, commit=False)
    db.commit()
    return {"deleted": True}


class FamilyAddressUpdate(SQLModel):
    """Household address. Suburb and state are validated against the catalogue."""

    suburb: str = Field(min_length=1, max_length=100)
    state: Optional[AustralianState] = None
    comments: Optional[str] = Field(default=None, max_length=2000)


class FamilyAddressRead(SQLModel):
    """The household's address after a write. The list carries everything else."""

    id: str
    suburb: Optional[str] = None
    state: Optional[str] = None
    postcode: Optional[str] = None
    comments: Optional[str] = None


# ---------------------------------------------------------------------------
# PATCH /families/{id}
# ---------------------------------------------------------------------------


@families_router.patch(
    "/{family_id}",
    response_model=FamilyAddressRead,
    dependencies=[Depends(require_permission("sangat.write"))],
)
def update_family_address(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    family_id: str,
    body: FamilyAddressUpdate,
) -> FamilyAddressRead:
    """Correct a household's address in place.

    Decision 031 made the address family-owned and deferred this edit, leaving
    operators to mint a replacement household and move everyone across. That
    loses the household's own history and its FAM- reference for what is
    usually a typo, so the address is editable here. The postcode follows the
    catalogue rather than being typed, so it cannot drift from the suburb.
    """
    row = db.execute(
        text("SELECT centre_id, suburb, state, postcode, comments FROM family WHERE id = :fid"),
        {"fid": family_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    centre_id, old_suburb, old_state, old_postcode, old_comments = row
    assert_centre_permission(access, "sangat.write", centre_id)

    # An unspecified state keeps the household's own, so correcting a suburb
    # spelling does not silently move the household interstate.
    state_value = body.state.value if body.state else old_state
    canonical = validate_suburb(db, suburb=body.suburb, state=state_value)

    db.execute(
        text(
            "UPDATE family SET suburb = :suburb, state = :state, postcode = :postcode, "
            "comments = :comments, updated_by = :actor, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = :fid"
        ),
        {
            "suburb": canonical.name,
            "state": canonical.state,
            "postcode": canonical.postcode,
            "comments": body.comments if body.comments is not None else old_comments,
            "actor": current_user.id,
            "fid": family_id,
        },
    )
    audit_service.record_field_changes(
        db,
        entity_type="family",
        entity_id=family_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        before={
            "suburb": old_suburb,
            "state": old_state,
            "postcode": old_postcode,
            "comments": old_comments,
        },
        after={
            "suburb": canonical.name,
            "state": canonical.state,
            "postcode": canonical.postcode,
            "comments": body.comments if body.comments is not None else old_comments,
        },
        action="family.update",
    )
    db.commit()
    return FamilyAddressRead(
        id=family_id,
        suburb=canonical.name,
        state=canonical.state,
        postcode=canonical.postcode,
        comments=body.comments if body.comments is not None else old_comments,
    )


# ---------------------------------------------------------------------------
# DELETE /families/{id}
# ---------------------------------------------------------------------------


@families_router.delete(
    "/{family_id}",
    dependencies=[Depends(require_privileged_permission("person.delete"))],
)
def delete_family(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    family_id: str,
    phone_tree_confirmed: bool = Query(
        default=False,
        description="Acknowledge that an attached phone-tree form will be removed",
    ),
) -> dict[str, bool]:
    """Delete a household that holds nobody.

    Decision 031 requires every sangat person to belong to a family, so a
    household with members cannot be removed without orphaning them: the
    members move or go first. Carries the same privileged permission as
    deleting a person, because it destroys an issued FAM- reference.
    """
    row = db.execute(
        text("SELECT centre_id, phone_tree_file_id FROM family WHERE id = :fid"),
        {"fid": family_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    centre_id, phone_tree_file_id = row
    assert_centre_permission(access, "person.delete", centre_id)

    members = db.execute(
        text("SELECT COUNT(*) FROM family_sangat WHERE family_id = :fid"),
        {"fid": family_id},
    ).scalar_one()
    if members:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This household still has {members} member"
                f"{'' if members == 1 else 's'}. Move or remove them before deleting it."
            ),
        )

    # The form is the household's own record, not a member's, so deleting the
    # household takes it with them. Deleting it silently would lose a document
    # the operator may not know is attached.
    if phone_tree_file_id is not None and not phone_tree_confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="PHONE_TREE_ATTACHED",
        )

    audit_service.record_registered(
        db,
        action="family.delete",
        entity_type="family",
        entity_id=family_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="id",
        old_value=family_id,
        new_value=None,
    )
    if phone_tree_file_id is not None:
        soft_delete_file(db, phone_tree_file_id, current_user.id, commit=False)
    db.execute(text("DELETE FROM family WHERE id = :fid"), {"fid": family_id})
    db.commit()
    return {"deleted": True}


# ---------------------------------------------------------------------------
# GET /families
# ---------------------------------------------------------------------------


@families_router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV family/household list export",
        }
    },
)
def export_families_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    centre_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(
        default=None,
        max_length=100,
        description="Search by suburb, family member name or phone (digits)",
    ),
    limit: int = Query(default=10000, ge=1, le=10000),
) -> Response:
    """Export families matching the list filters (Spec 10 EXP-03)."""
    filter_kwargs = {
        "centre_id": centre_id,
        "search": search,
        "limit": limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "family.export", centre_id)
    except HTTPException:
        audit_centres = (
            {centre_id}
            if centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_family_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=(
                centre_id
                if centre_id is not None and db.get(Centre, centre_id) is not None
                else None
            ),
            filter_scope=freeze_family_filter_scope(
                db,
                allowed_centres=audit_centres,
                **filter_kwargs,
            ),
            reason="family.export",
        )
        raise

    if centre_id is not None and db.get(Centre, centre_id) is None:
        record_family_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_family_filter_scope(
                db,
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
        record_family_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=centre_id,
            filter_scope=freeze_family_filter_scope(
                db,
                allowed_centres=None if scoped is None else set(scoped),
                **filter_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="family.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_family_list_export(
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

    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=public_export_headers(result),
    )


@families_router.get(
    "/suburbs",
    response_model=list[str],
    dependencies=[Depends(require_permission("sangat.read"))],
)
def list_family_suburbs(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: Optional[str] = Query(default=None),
) -> list[str]:
    """Distinct non-empty household suburbs for the caller's centre scope."""
    where_parts: list[str] = [
        "f.suburb IS NOT NULL",
        "TRIM(f.suburb) != ''",
    ]
    params: dict = {}

    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return []
        keys = [f"cid{i}" for i in range(len(scoped_ids))]
        where_parts.append("f.centre_id IN (" + ",".join(f":{k}" for k in keys) + ")")
        params.update(dict(zip(keys, scoped_ids)))

    where_sql = "WHERE " + " AND ".join(where_parts)
    rows = db.execute(
        text(f"SELECT DISTINCT TRIM(f.suburb) AS suburb FROM family f {where_sql} ORDER BY suburb"),
        params,
    ).all()
    return [str(row[0]) for row in rows if row[0]]


def _build_family_items(db, family_rows: list) -> list[FamilyItem]:
    """Assemble FamilyItem rows for a set of family records.

    Shared by the list and the single-household read so both carry the same
    members, references, counts and phone-tree form.
    """
    if not family_rows:
        return []

    family_ids = [r[0] for r in family_rows]
    family_refs = current_human_references(
        db,
        entity_type="family",
        entity_uuids=family_ids,
    )
    phone_tree_files = _phone_tree_reads(
        db,
        [row[6] for row in family_rows if row[6]],
    )
    placeholders = ",".join(f"'{fid}'" for fid in family_ids)

    # Batch-load all family_sangat rows with name, phone, and sevadar link
    sangat_rows = db.execute(
        text(
            f"SELECT fm.family_id, fm.sangat_id, fm.relationship, "
            f"m.first_name, m.last_name, m.mobile, m.contact_preference, "
            f"sv.id AS sevadar_id, sv.status AS sevadar_status, "
            f"sv.photo_file_id AS photo_file_id "
            f"FROM family_sangat fm "
            f"JOIN family f ON f.id = fm.family_id "
            f"JOIN sangat m ON m.id = fm.sangat_id "
            f"AND m.centre_id = f.centre_id "
            f"AND m.status = 'ACTIVE' "
            f"LEFT JOIN sevadar sv ON sv.sangat_id = fm.sangat_id "
            f"WHERE fm.family_id IN ({placeholders}) "
            f"ORDER BY fm.family_id, m.last_name, m.first_name"
        )
    ).all()
    sangat_refs = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=[row[1] for row in sangat_rows],
    )

    # Group by family_id
    family_sangats_map: dict[str, list] = {fid: [] for fid in family_ids}
    for mr in sangat_rows:
        fid = mr[0]
        if fid in family_sangats_map:
            family_sangats_map[fid].append(mr)

    result: list[FamilyItem] = []
    for frow in family_rows:
        (
            fid,
            suburb,
            state_raw,
            postcode,
            comments,
            f_centre_id,
            phone_tree_file_id,
        ) = frow
        sangats_data = family_sangats_map.get(fid, [])

        try:
            state = AustralianState(state_raw) if state_raw else None
        except ValueError:
            state = None

        sangat_list: list[FamilySangatItem] = []
        sevadar_count = 0
        for mr in sangats_data:
            (
                _,
                sangat_id,
                relationship,
                first_name,
                last_name,
                mobile,
                contact_preference,
                sevadar_id,
                sevadar_status,
                photo_file_id,
            ) = mr
            is_sv_bool = counts_as_sevadar(sevadar_status)
            if is_sv_bool:
                sevadar_count += 1
            sangat_list.append(
                FamilySangatItem(
                    id=sangat_id,
                    human_ref=sangat_refs.get(sangat_id),
                    first_name=first_name,
                    last_name=last_name,
                    mobile=mobile,
                    contact_preference=contact_preference,
                    is_sevadar=is_sv_bool,
                    sevadar_id=sevadar_id,
                    relationship=relationship,
                    photo_url=_photo_url(photo_file_id if is_sv_bool else None, "thumbnail"),
                )
            )

        result.append(
            FamilyItem(
                id=fid,
                human_ref=family_refs.get(fid),
                suburb=suburb,
                state=state,
                postcode=postcode,
                comments=comments,
                centre_id=f_centre_id,
                sangat_count=len(sangat_list),
                sevadar_count=sevadar_count,
                sangats=sangat_list,
                phone_tree=phone_tree_files.get(phone_tree_file_id),
            )
        )

    return result


# ---------------------------------------------------------------------------
# GET /families/{id}
# ---------------------------------------------------------------------------


@families_router.get(
    "/{family_id}",
    response_model=FamilyItem,
    dependencies=[Depends(require_permission("sangat.read"))],
)
def get_family(
    *,
    db: SessionDep,
    access: CurrentAccess,
    family_id: str,
) -> FamilyItem:
    """One household with its members, so a detail view need not filter a list.

    Declared after the literal /export and /suburbs paths: FastAPI matches in
    declaration order, so a leading {family_id} would swallow both.
    """
    row = db.execute(
        text(
            "SELECT id, suburb, state, postcode, comments, centre_id, "
            "phone_tree_file_id FROM family WHERE id = :fid"
        ),
        {"fid": family_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    assert_centre_access(access, row[5])
    items = _build_family_items(db, [tuple(row)])
    if not items:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    return items[0]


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
    search: Optional[str] = Query(
        default=None,
        max_length=100,
        description="Search by suburb, family member name or phone (digits)",
    ),
    limit: Optional[int] = Query(default=None, ge=1, le=200),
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

    search_term = (search or "").strip()
    search_limit_sql = ""
    if search_term:
        search_parts, search_params = family_search_where_parts(
            search_term,
            family_alias="f",
            member_alias="m_search",
            prefix="search",
        )
        where_parts.extend(search_parts)
        params.update(search_params)

    family_limit = limit if limit is not None else (50 if search_term else None)
    if family_limit is not None:
        search_limit_sql = " LIMIT :family_limit"
        params["family_limit"] = family_limit

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    family_rows = db.execute(
        text(
            f"SELECT f.id, f.suburb, f.state, f.postcode, f.comments, "
            f"f.centre_id, f.phone_tree_file_id "
            f"FROM family f "
            f"{where_sql} "
            f"ORDER BY f.suburb, f.id"
            f"{search_limit_sql}"
        ),
        params,
    ).all()

    return _build_family_items(db, family_rows)
