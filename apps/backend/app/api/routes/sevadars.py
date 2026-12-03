"""Sevadar endpoints.

GET   /sevadars                  — paginated sevadar list
GET   /sevadars/export           — CSV of sevadars matching list filters (Spec 10 EXP-01)
POST  /sevadars                  — register a sangat person as a sevadar (issues QR)
GET   /sevadars/{id}/profile/export — server PDF profile sheet (Spec 10 RPT-07)
GET   /sevadars/{id}/seva        — list the sevadar's seva (newest first), for the management view
POST  /sevadars/{id}/seva        — add a new ACTIVE seva
POST  /sevadars/{id}/qr-code/regenerate — issue a new check-in QR token (old one becomes revertible)
POST  /sevadars/{id}/qr-code/revert     — swap back to the QR token held before the last regenerate
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import ConfigDict, field_validator, model_validator
from sqlalchemy import text, update
from sqlalchemy.exc import IntegrityError, OperationalError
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
from app.api.headshot import HeadshotCrop, headshot_crop_from_form
from app.api.validation import reject_null, require_text
from app.core.config import settings
from app.core.time import as_utc, centre_today, utc_now
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.hosted_guest import GuestHandoffExportResponse
from app.models.id_card import IdCardEventSource, QrResetRequest, QrResetUndoRequest
from app.models.operational_placement import (
    PlacementCentreOption,
    PlacementCreate,
    PlacementListResponse,
    PlacementRecord,
    SevadarOperationalPlacement,
)
from app.models.sangat import ContactPreference, GenderEnum, Sangat, SangatStatus, TitleEnum
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import (
    MASTER_TOUR_EVENT_TYPE_CODE,
    Event,
    EventType,
    SevaArea,
)
from app.models.sevadar import (
    CertificateReviewStatus,
    CertificateType,
    CertificateVerificationRead,
    CertificateWaiverCreate,
    CertificateWaiverRead,
    Sevadar,
    SevadarCertificate,
    SevadarStatus,
    SevdarCreate,
    SevdarRead,
    normalise_certificate_review_status,
)
from app.services import audit_service, seva_service
from app.services import operational_placement as placement_service
from app.services.availability_retirement import reject_retired_availability_payload
from app.services.card_ids import assign_card_id_for_request
from app.services.card_lifecycle import reset_card_qr, undo_card_qr_reset
from app.services.card_messages import refusal
from app.services.display_time import database_time_zone, database_today
from app.services.duplicate_matching import effective_duplicate_threshold
from app.services.export_presentation import public_export_headers
from app.services.family_household import (
    create_family,
    family_postcode_for_sangat,
    family_state_for_sangat,
    family_suburb_for_sangat,
    link_sangat_to_family,
    set_family_suburb_for_sangat,
)
from app.services.files import (
    clear_sevadar_photo,
    ingest_document,
    set_sevadar_photo,
    soft_delete_file,
)
from app.services.files import photo_url as _photo_url
from app.services.id_cards import card_subject, create_initial_card
from app.services.identifiers import (
    allocate_human_reference_for_request,
    current_human_references,
)
from app.services.people_search import apply_search
from app.services.pipeline import (
    BlockedSevadarError,
    MissingPipelineFieldsError,
    PipelineError,
    apply_waitlist_checkbox,
    missing_application_fields,
    promote_pipeline_if_complete,
)
from app.services.qr_credentials import (
    active_qr_credential,
    has_revertible_qr_credential,
    issue_qr_credential,
)
from app.services.sangat_centre_move import move_sangat_centre
from app.services.sangat_identity import (
    duplicate_candidate_payload,
    emergency_contact_decision,
    find_duplicate_candidates,
    normalise_emergency_contact_key,
    record_duplicate_review,
)
from app.services.seva_service import SevaCreateBody, SevaRecord
from app.services.sevadar_list_export import (
    build_sevadar_list_export,
    freeze_filter_scope,
)
from app.services.sevadar_list_export import (
    record_export_denied as record_sevadar_list_export_denied,
)
from app.services.sevadar_profile_export import (
    build_sevadar_profile_export,
    load_profile_photo_bytes,
)
from app.services.sevadar_profile_export import (
    freeze_filter_scope as freeze_profile_filter_scope,
)
from app.services.sevadar_profile_export import (
    record_export_denied as record_profile_export_denied,
)
from app.services.sevadar_profile_pdf import (
    ProfileCertItem,
    ProfileEmergencyContact,
    ProfileSevaHistoryItem,
    SevadarProfilePdfInput,
)
from app.services.skill_retirement import reject_retired_skill_payload

router = APIRouter(prefix="/sevadars", tags=["sevadars"])

# Seva that is administrative/non-operational noise — excluded when resolving a
# sevadar's "current area" for list/table views:
#   - "Attendance Register" is an auto-created admin seva (~1.6k sevadars carry it)
#   - any seva under the Master Tour event type is master seva, not a real
#     ongoing area
EXCLUDED_AREA_NAMES = {"Attendance Register"}
EXCLUDED_EVENT_TYPE_CODES = {MASTER_TOUR_EVENT_TYPE_CODE}
_SEVADAR_RESOURCE_SPECS = (
    ("language_ids", "sevadar_language", ("language_id",)),
    (
        "certificates",
        "sevadar_certificate",
        (
            "certificate_type_id",
            "id_number",
            "expiry_date",
            "comment",
            "review_status",
            "waived_at",
        ),
    ),
    (
        "emergency_contacts",
        "emergency_contact",
        ("name", "phone", "relationship", "is_primary", "notes"),
    ),
)
_RESOURCE_DIGEST_BATCH_SIZE = 500
_RESOURCE_DIGEST_MAX_ROWS = 10_000
_RESOURCE_DIGEST_TOTAL_MAX_ROWS = 10_000


def _resource_digest(
    db: SessionDep,
    *,
    table: str,
    columns: tuple[str, ...],
    sevadar_id: str,
    row_count: int,
) -> str:
    if row_count > _RESOURCE_DIGEST_MAX_ROWS:
        raise ValueError("resource collection exceeds audit digest limit")
    selected = ", ".join(columns)
    ordering = ", ".join(columns)
    digest = hashlib.sha256()
    offset = 0
    while offset < min(row_count, _RESOURCE_DIGEST_MAX_ROWS):
        rows = db.execute(
            text(
                f"SELECT {selected} FROM {table} WHERE sevadar_id = :sid "
                f"ORDER BY {ordering} LIMIT :lim OFFSET :off"
            ),
            {
                "sid": sevadar_id,
                "lim": min(_RESOURCE_DIGEST_BATCH_SIZE, _RESOURCE_DIGEST_MAX_ROWS - offset),
                "off": offset,
            },
        ).all()
        if not rows:
            break
        for row in rows:
            digest.update(
                json.dumps(tuple(row), default=str, separators=(",", ":")).encode("utf-8")
            )
            digest.update(b"\n")
        offset += len(rows)
        if len(rows) < _RESOURCE_DIGEST_BATCH_SIZE:
            break
    if row_count > _RESOURCE_DIGEST_MAX_ROWS:
        digest.update(f";truncated:{row_count}".encode("utf-8"))
    return digest.hexdigest()


def _resource_count(db: SessionDep, *, table: str, sevadar_id: str) -> int:
    return int(
        db.execute(
            text(
                f"SELECT COUNT(*) FROM (SELECT 1 FROM {table} "
                "WHERE sevadar_id = :sid LIMIT :lim) AS limited_rows"
            ),
            {"sid": sevadar_id, "lim": _RESOURCE_DIGEST_MAX_ROWS + 1},
        ).scalar()
        or 0
    )


# ---------------------------------------------------------------------------
# Response schema
# ---------------------------------------------------------------------------


def _blank_to_none(value: Optional[str]) -> Optional[str]:
    """Optional free-text fields: treat blank input as not provided."""
    if value is None:
        return None
    return value.strip() or None


class SevaAreaSummary(SQLModel):
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    seva_area_id: Optional[str] = None


class CatalogItem(SQLModel):
    id: str
    name: str


class LanguageCatalogItem(SQLModel):
    id: str
    code: str
    name: str


class CertItem(SQLModel):
    id: str
    certificate_type_id: str
    name: str
    id_number: Optional[str] = None
    expiry_date: Optional[str] = None  # ISO yyyy-mm-dd or null
    comment: Optional[str] = None
    status: str  # expiry status, or "NOT_SIGHTED" / "WAIVED" for review outcomes
    file_id: Optional[str] = None
    has_evidence: bool = False
    review_status: str = CertificateReviewStatus.NOT_SIGHTED.value
    waived_at: Optional[str] = None
    # Manual verification of the physical/scanned certificate (Not
    # Verified/Verified toggle), independent of review_status and check-in rules.
    manually_verified: bool = False
    manually_verified_at: Optional[str] = None


class EmergencyContactItem(SQLModel):
    """One emergency/parent contact (read shape)."""

    name: str
    phone: Optional[str] = None
    relationship: Optional[str] = None  # PARENT | SPOUSE | … | FAMILY | FRIEND | OTHER
    is_primary: bool = False
    notes: Optional[str] = None


class SevaHistoryItem(SQLModel):
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    role: Optional[str] = None
    status: str  # ACTIVE | CLOSED | INACTIVE
    start_date: Optional[str] = None  # ISO or null
    end_date: Optional[str] = None


class SevadarListItem(SQLModel):
    id: str
    human_ref: Optional[str] = None
    sangat_id: str
    sangat_human_ref: Optional[str] = None
    simsv1_sevadar_id: Optional[int] = None
    card_id: Optional[str] = None
    first_name: Optional[str]
    last_name: Optional[str]
    gender: Optional[GenderEnum]
    mobile: Optional[str] = None
    age: Optional[int] = None
    email: Optional[str] = None
    status: str
    role: Optional[str] = None
    centre_id: str
    seva_continuous_start_date: Optional[str] = None
    current_seva: Optional[SevaAreaSummary] = None
    photo_url: Optional[str] = None  # URL from sangat person's photo, else null


class SevadarListResponse(SQLModel):
    total: int
    items: list[SevadarListItem]


class SevadarDetail(SQLModel):
    id: str
    card_id: Optional[str] = None
    human_ref: Optional[str] = None
    sangat_id: str
    sangat_human_ref: Optional[str] = None
    simsv1_sevadar_id: Optional[int] = None
    profile_kind: str = "PERMANENT"
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    title: Optional[str] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    email: Optional[str] = None
    status: str
    role: Optional[str] = None
    centre_id: Optional[str] = None
    centre_name: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    state: Optional[str] = None
    birth_year: Optional[int] = None
    is_initiated: bool = False
    current_occupation: Optional[str] = None
    relevant_experience_yrs: Optional[Decimal] = Field(default=None, ge=0, le=999.9)
    previous_occupation: Optional[str] = None
    contact_preference: Optional[str] = None
    comments: Optional[str] = None
    induction_completed: bool = False
    on_waitlist: bool = False
    induction_completed_at: Optional[str] = None
    general_comments: Optional[str] = None
    seva_continuous_start_date: Optional[str] = None
    current_seva: Optional[SevaAreaSummary] = None
    languages: list[str] = []  # language names, sorted
    certificates: list[CertItem] = []
    emergency_contacts: list[EmergencyContactItem] = []
    seva_history: list[SevaHistoryItem] = []
    family_id: Optional[str] = None
    family_label: Optional[str] = None
    photo_url: Optional[str] = None  # URL from sangat person's photo, else null
    qr_credential_id: Optional[str] = None
    has_previous_qr_code: bool = False
    missing_required_documents: list[str] = []


class CertEdit(SQLModel):
    certificate_type_id: str = Field(max_length=36)
    id_number: Optional[str] = Field(default=None, max_length=100)
    expiry_date: Optional[date] = None
    comment: Optional[str] = Field(default=None, max_length=255)
    # Retained for storage/API compatibility; operator UI no longer edits this.
    review_status: CertificateReviewStatus = CertificateReviewStatus.SIGHTED
    # When set, drives the Verified/Not Verified toggle on create/replace.
    # None preserves existing verification by certificate identity.
    manually_verified: Optional[bool] = None


class EmergencyContactEdit(SQLModel):
    name: str = Field(max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    relationship: Optional[str] = Field(default=None, max_length=100)
    is_primary: bool = False
    notes: Optional[str] = Field(default=None, max_length=255)


def _validate_resource_collections(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    total = 0
    for field, _, _ in _SEVADAR_RESOURCE_SPECS:
        value = data.get(field)
        if value is None or not isinstance(value, list):
            continue
        total += len(value)
        if len(value) > _RESOURCE_DIGEST_MAX_ROWS:
            raise ValueError("Resource collection is too large to audit safely.")
        if field == "language_ids":
            if any(not isinstance(item, str) for item in value):
                raise ValueError("Resource references must be strings.")
            if len(set(value)) != len(value):
                raise ValueError("Resource references must be unique.")
        if field == "certificates":
            if any(not isinstance(item, dict) for item in value):
                raise ValueError("Certificate references must be objects.")
            certificate_ids = [item.get("certificate_type_id") for item in value]
            if any(not isinstance(item, str) for item in certificate_ids):
                raise ValueError("Certificate references must contain string identifiers.")
            if len(certificate_ids) != len(set(certificate_ids)):
                raise ValueError("Certificate references must be unique.")
        if field == "language_ids" and any(
            isinstance(item, str) and len(item) > 36 for item in value
        ):
            raise ValueError("Resource identifiers must not exceed 36 characters.")
    if total > _RESOURCE_DIGEST_TOTAL_MAX_ROWS:
        raise ValueError("Resource collections are too large to audit safely.")
    return data


def _validate_resource_references(db: SessionDep, *, centre_id: str, data: dict[str, Any]) -> None:
    resource_queries = (
        ("language_ids", "language", None),
        ("certificates", "certificate_type", centre_id),
    )
    for field, table, scoped_centre_id in resource_queries:
        values = data.get(field) or []
        if not values:
            continue
        if field == "certificates":
            values = [item["certificate_type_id"] for item in values]
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid {field} resource identifier.",
            )
        identifiers = sorted(set(values))
        placeholders = ", ".join(f":id_{index}" for index in range(len(identifiers)))
        scope_sql = " AND centre_id = :centre_id" if scoped_centre_id else ""
        rows = db.execute(
            text(f"SELECT id FROM {table} WHERE id IN ({placeholders}){scope_sql}"),
            {
                **{f"id_{index}": value for index, value in enumerate(identifiers)},
                **({"centre_id": scoped_centre_id} if scoped_centre_id else {}),
            },
        ).all()
        if {row[0] for row in rows} != set(identifiers):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"One or more {field} references are invalid for this centre.",
            )


class SevadarUpdate(SQLModel):
    """Editable fields across the whole sevadar profile.

    All optional — only fields present in the request are updated. The list
    fields (certificates), when present, REPLACE the sevadar's
    existing rows. Weekday availability is retired (Decision 028).
    """

    model_config = ConfigDict(extra="forbid")

    _blank_optional = field_validator("email", "current_occupation", "previous_occupation")(
        _blank_to_none
    )
    _check_first_name = field_validator("first_name")(require_text("First name"))
    _check_last_name = field_validator("last_name")(require_text("Family name"))
    _check_gender = field_validator("gender")(reject_null("Gender"))
    _check_status = field_validator("status")(reject_null("Status"))

    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    # The sevadar's centre is the linked sangat person's centre; this screen
    # edits that same field rather than one of its own.
    centre_id: Optional[str] = Field(default=None, max_length=36)
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    suburb: Optional[str] = None
    family_id: Optional[str] = Field(default=None, min_length=1)
    contact_preference: Optional[ContactPreference] = None
    comments: Optional[str] = None
    # sevadar details
    status: Optional[SevadarStatus] = None
    email: Optional[str] = None
    birth_year: Optional[int] = None
    is_initiated: Optional[bool] = None
    induction_completed: Optional[bool] = None
    induction_completed_at: Optional[date] = None
    on_waitlist: Optional[bool] = None
    current_occupation: Optional[str] = None
    relevant_experience_yrs: Optional[Decimal] = Field(default=None, ge=0, le=999.9)
    previous_occupation: Optional[str] = None
    general_comments: Optional[str] = None
    # sub-resources (replace-on-present)
    language_ids: Optional[list[str]] = None
    certificates: Optional[list[CertEdit]] = None
    emergency_contacts: Optional[list[EmergencyContactEdit]] = None

    @model_validator(mode="before")
    @classmethod
    def _reject_retired_availability(cls, data: Any) -> Any:
        data = reject_retired_skill_payload(data)
        return _validate_resource_collections(reject_retired_availability_payload(data))


class SevadarRegister(SQLModel):
    """Create a brand-new sangat person + sevadar in one step (Add sevadar form).

    Mirrors the editable surface of ``SevadarUpdate`` so the Add form reaches
    full parity with the Edit form. This path creates a sangat person, so it
    carries the same required identity fields as the Add sangat form:
    ``centre_id``, ``first_name``, ``last_name`` and ``gender``. Everything
    else (including the list sub-resources) is optional.

    When ``sangat_id`` is supplied the sevadar is created for that EXISTING
    sangat person (no new sangat row) — used by the "Create sevadar" action on a
    sangat profile; personal fields are updated from the pre-filled form.
    Weekday availability is retired (Decision 028).
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "anyOf": [
                            {"not": {"required": ["sangat_id"]}},
                            {"properties": {"sangat_id": {"type": "null"}}},
                        ]
                    },
                    "then": {
                        "oneOf": [
                            {
                                "required": ["family_id"],
                                "properties": {
                                    "family_id": {
                                        "type": "string",
                                        "minLength": 1,
                                        "pattern": r"^\S+$",
                                    }
                                },
                                "not": {"required": ["suburb"]},
                            },
                            {
                                "required": ["suburb"],
                                "properties": {"suburb": {"type": "string", "minLength": 1}},
                                "not": {"required": ["family_id"]},
                            },
                        ]
                    },
                }
            ]
        },
    )

    _blank_optional = field_validator("email", "current_occupation", "previous_occupation")(
        _blank_to_none
    )
    _check_first_name = field_validator("first_name")(require_text("First name"))
    _check_last_name = field_validator("last_name")(require_text("Family name"))

    sangat_id: Optional[str] = None
    centre_id: str
    first_name: str = Field(max_length=100)
    last_name: str = Field(max_length=255)
    title: Optional[TitleEnum] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: GenderEnum
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    suburb: Optional[str] = None
    family_id: Optional[str] = Field(
        default=None,
        min_length=1,
        regex=r"^\S+$",
        schema_extra={"pattern": r"^\S+$"},
    )
    contact_preference: Optional[ContactPreference] = None
    comments: Optional[str] = None
    email: Optional[str] = None
    birth_year: Optional[int] = None
    is_initiated: bool = False
    induction_completed: bool = False
    # Registration is often back-entry, so the date is taken rather than
    # assumed to be today. Today is stamped only when the flag arrives without
    # one, matching PATCH /sevadars/{id}.
    induction_completed_at: Optional[date] = None
    # The Satsang seva waitlist is held against the sangat person, so this is a
    # flag rather than a nested payload: birth year and occupation are already
    # fields on this request.
    on_waitlist: bool = False
    current_occupation: Optional[str] = None
    relevant_experience_yrs: Optional[Decimal] = Field(default=None, ge=0, le=999.9)
    previous_occupation: Optional[str] = None
    general_comments: Optional[str] = None
    status: SevadarStatus = SevadarStatus.ACTIVE
    duplicate_action: Literal["CREATE_SEPARATE", "USE_EXISTING"] | None = None
    duplicate_candidate_id: Optional[str] = None
    duplicate_score: Optional[int] = Field(default=None, ge=0, le=100)
    duplicate_field_decisions: dict[str, object] = Field(default_factory=dict)
    # sub-resources — inserted on create when provided
    language_ids: Optional[list[str]] = None
    certificates: Optional[list[CertEdit]] = None
    emergency_contacts: Optional[list[EmergencyContactEdit]] = None

    @model_validator(mode="before")
    @classmethod
    def _reject_retired_availability(cls, data: Any) -> Any:
        data = reject_retired_skill_payload(data)
        return _validate_resource_collections(reject_retired_availability_payload(data))

    @model_validator(mode="after")
    def _validate_duplicate_contact_decisions(self) -> "SevadarRegister":
        contact_decisions = self.duplicate_field_decisions.get("emergency_contacts")
        if isinstance(contact_decisions, list):
            for item in contact_decisions:
                if (
                    isinstance(item, dict)
                    and "decision" in item
                    and not isinstance(item["decision"], str)
                ):
                    raise ValueError("Emergency contact decisions must be strings")
        return self

    @model_validator(mode="after")
    def _validate_family_choice(self) -> "SevadarRegister":
        if self.sangat_id is not None:
            return self
        has_family_id = bool((self.family_id or "").strip())
        has_suburb = bool((self.suburb or "").strip())
        if has_family_id and has_suburb:
            raise ValueError("Provide family_id or suburb, not both.")
        if not has_family_id and not has_suburb:
            raise ValueError("family_id or suburb is required.")
        return self


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sevadar_centre_id(db, sevadar_id: str) -> str | None:
    """Resolve owning centre of sevadar via their sangat person for scoping."""
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    return row[0] if row else None


QR_RESET_ACTION = "Reset QR code"
QR_UNDO_ACTION = "Undo QR reset"


def _assert_qr_write_access(access: CurrentAccess, centre_id: str) -> None:
    assert_centre_access(access, centre_id)
    if "sevadar.write" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: sevadar.write",
        )


def _assert_qr_reset_access(access: CurrentAccess, centre_id: str, *, action: str) -> None:
    assert_centre_access(access, centre_id)
    if "qr_credential.reset" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=refusal(
                action,
                "your role does not allow resetting QR codes",
                "Ask the system administrator to let your role reset QR codes, then try again.",
            ),
        )


def _qr_sevadar_missing(action: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=refusal(action, "the sevadar no longer exists", "Refresh the page, then try again."),
    )


def _assert_sevadar_read_access(access: CurrentAccess, centre_id: str) -> None:
    assert_centre_access(access, centre_id)
    if "sevadar.read" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: sevadar.read",
        )


def _resolve_area_names(db, area_id: str | None) -> SevaAreaSummary:
    if area_id is None:
        return SevaAreaSummary()
    leaf = db.get(SevaArea, area_id)
    if leaf is None:
        return SevaAreaSummary(seva_area_id=area_id)
    if leaf.depth == 2:
        area_node = db.get(SevaArea, leaf.parent_id)
        category_node = db.get(SevaArea, area_node.parent_id) if area_node else None
        return SevaAreaSummary(
            category=category_node.name if category_node else None,
            area=area_node.name if area_node else None,
            sub_area=leaf.name,
            seva_area_id=area_id,
        )
    elif leaf.depth == 1:
        parent = db.get(SevaArea, leaf.parent_id)
        return SevaAreaSummary(
            category=parent.name if parent else None,
            area=leaf.name,
            seva_area_id=area_id,
        )
    return SevaAreaSummary(category=leaf.name, seva_area_id=area_id)


def _get_active_seva_for_sevadar(
    db,
    sevadar_id: str,
    category_root_ids: set[str] | None = None,
    exclude_event_type_ids: set[str] | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Return (seva_area_id, category_root_id, role) for the sevadar's most recent active seva.

    Skips administrative/non-operational seva (Attendance Register, Master Tour)
    so the resolved "current area" reflects real ongoing seva.
    """
    exclude_event_type_ids = exclude_event_type_ids or set()
    stmt = (
        select(Seva)
        .where(Seva.sevadar_id == sevadar_id, Seva.status == SevaStatus.ACTIVE)
        .order_by(Seva.start_date.desc())
    )
    sevas = db.exec(stmt).all()
    if not sevas:
        return None, None, None

    for seva in sevas:
        area_id = seva.seva_area_id
        node = db.get(SevaArea, area_id)
        if node is None:
            continue
        # Filter out administrative / master-tour noise
        if node.name in EXCLUDED_AREA_NAMES:
            continue
        if node.event_type_id in exclude_event_type_ids:
            continue
        # Walk up to find root category
        current = node
        while current.parent_id is not None:
            current = db.get(SevaArea, current.parent_id)
            if current is None:
                break
        root_id = current.id if current else None

        if category_root_ids is None or root_id in category_root_ids:
            return area_id, root_id, seva.role.value

    return None, None, None


def _get_languages_for_sevadar(db, sevadar_id: str) -> list[str]:
    """Return sorted list of language names for the given sevadar."""
    rows = db.execute(
        text(
            "SELECT l.name FROM sevadar_language sl "
            "JOIN language l ON l.id = sl.language_id "
            "WHERE sl.sevadar_id = :sid "
            "ORDER BY l.name"
        ),
        {"sid": sevadar_id},
    ).all()
    return [r[0] for r in rows]


def _get_emergency_contacts_for_sevadar(db, sevadar_id: str) -> list[EmergencyContactItem]:
    """Return emergency/parent contacts — primary first, then by name."""
    rows = db.execute(
        text(
            "SELECT name, phone, relationship, is_primary, notes "
            "FROM emergency_contact WHERE sevadar_id = :sid "
            "ORDER BY is_primary DESC, name"
        ),
        {"sid": sevadar_id},
    ).all()
    return [
        EmergencyContactItem(
            name=r[0], phone=r[1], relationship=r[2], is_primary=bool(r[3]), notes=r[4]
        )
        for r in rows
    ]


def _cert_status(expiry_date: Optional[date], today: date) -> str:
    """Derive certificate validity status relative to today."""
    if expiry_date is None:
        return "NONE"
    if expiry_date < today:
        return "EXPIRED"
    delta = (expiry_date - today).days
    if delta <= 30:
        return "EXPIRING"
    return "VALID"


def _cert_display_status(
    expiry: Optional[date],
    *,
    requires_expiry: bool,
    review_status: str | None,
    waived_at: Any,
    today: date,
) -> str:
    if waived_at is not None:
        return "WAIVED"
    # Operator UI uses manually_verified for Verified/Not Verified. Do not
    # surface NOT_SIGHTED/SIGHTED as a separate badge — expiry drives status.
    _ = review_status
    if requires_expiry and expiry is None:
        return "PENDING"
    return _cert_status(expiry, today)


def _utc_datetime_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Invalid certificate verification timestamp",
            )
    if isinstance(value, datetime):
        return as_utc(value).isoformat()
    return str(value)


def _certificate_identity(
    certificate_type_id: Any,
    id_number: Any,
    expiry_date: Any,
) -> tuple[str, str, str]:
    expiry = expiry_date.isoformat() if hasattr(expiry_date, "isoformat") else expiry_date
    return (
        str(certificate_type_id),
        str(id_number or "").strip(),
        str(expiry or ""),
    )


def _replace_sevadar_certificates(
    db,
    *,
    sevadar_id: str,
    certificates: list[dict[str, Any]],
    actor_id: str | None,
) -> None:
    """Replace certificate metadata rows while preserving protected evidence
    files and manual verification state. Verification follows a stable
    certificate identity; single-row edits retain legacy type-only behaviour."""
    type_ids = [str(c["certificate_type_id"]) for c in certificates]
    if len(type_ids) != len(set(type_ids)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Each certificate type can be recorded only once.",
        )
    existing_rows = db.execute(
        text(
            "SELECT certificate_type_id, id_number, expiry_date, file_id, "
            "manually_verified, manually_verified_at, manually_verified_by "
            "FROM sevadar_certificate WHERE sevadar_id = :sid"
        ),
        {"sid": sevadar_id},
    ).all()
    preserved: dict[str, str] = {}
    verification_by_key: dict[tuple[str, str, str], tuple | None] = {}
    ambiguous_keys: set[tuple[str, str, str]] = set()
    keys_by_type: dict[str, list[tuple[str, str, str]]] = {}
    for row in existing_rows:
        (
            type_id,
            id_number,
            expiry_date,
            file_id,
            manually_verified,
            manually_verified_at,
            manually_verified_by,
        ) = row
        identity = _certificate_identity(type_id, id_number, expiry_date)
        keys_by_type.setdefault(identity[0], []).append(identity)
        if identity in verification_by_key:
            ambiguous_keys.add(identity)
            verification_by_key.pop(identity, None)
        elif identity not in ambiguous_keys:
            verification_by_key[identity] = (
                (manually_verified_at, manually_verified_by) if manually_verified else None
            )
        if file_id and type_id not in preserved:
            preserved[type_id] = file_id

    keep_types = {
        str(c["certificate_type_id"]) for c in certificates if c.get("certificate_type_id")
    }
    for type_id, file_id in list(preserved.items()):
        if type_id not in keep_types:
            soft_delete_file(db, file_id, actor_id)
            preserved.pop(type_id, None)

    db.execute(text("DELETE FROM sevadar_certificate WHERE sevadar_id = :sid"), {"sid": sevadar_id})
    incoming_counts: dict[str, int] = {}
    for certificate in certificates:
        type_id = str(certificate["certificate_type_id"])
        incoming_counts[type_id] = incoming_counts.get(type_id, 0) + 1
    for c in certificates:
        type_id = str(c["certificate_type_id"])
        identity = _certificate_identity(type_id, c.get("id_number"), c.get("expiry_date"))
        verification = None
        if identity not in ambiguous_keys and identity in verification_by_key:
            verification = verification_by_key[identity]
        elif len(keys_by_type.get(type_id, [])) == 1 and incoming_counts[type_id] == 1:
            verification = verification_by_key.get(keys_by_type[type_id][0])
        requested_verified = c.get("manually_verified")
        if requested_verified is True:
            if verification is None:
                verification = (utc_now(), actor_id)
        elif requested_verified is False:
            verification = None
        db.execute(
            text(
                "INSERT INTO sevadar_certificate (id, sevadar_id, "
                "certificate_type_id, id_number, expiry_date, comment, file_id, "
                "review_status, waived_at, waiver_note, manually_verified, manually_verified_at, "
                "manually_verified_by, created_at, updated_at) "
                "VALUES (:id, :sid, :ctid, :idn, :exp, :comment, :fid, :review_status, NULL, NULL, "
                ":manually_verified, :manually_verified_at, :manually_verified_by, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "id": new_uuid(),
                "sid": sevadar_id,
                "ctid": type_id,
                "idn": c.get("id_number") or None,
                "exp": c.get("expiry_date") or None,
                "comment": (c.get("comment") or "").strip() or None,
                "fid": preserved.get(type_id),
                "review_status": (
                    c.get("review_status").value
                    if hasattr(c.get("review_status"), "value")
                    else normalise_certificate_review_status(
                        c.get("review_status", CertificateReviewStatus.NOT_SIGHTED.value)
                    )
                ),
                "manually_verified": verification is not None,
                "manually_verified_at": verification[0] if verification else None,
                "manually_verified_by": verification[1] if verification else None,
            },
        )


def _get_certificates_for_sevadar(db, sevadar_id: str) -> list[CertItem]:
    """Return certificates for the sevadar (one row per certificate type, latest expiry)."""
    rows = db.execute(
        text(
            "SELECT sc.id, sc.certificate_type_id, ct.name, sc.id_number, sc.expiry_date, "
            "sc.file_id, f.deleted_at, sc.review_status, sc.waived_at, ct.requires_expiry, "
            "sc.manually_verified, sc.manually_verified_at, sc.comment "
            "FROM sevadar_certificate sc "
            "JOIN certificate_type ct ON ct.id = sc.certificate_type_id "
            "LEFT JOIN file f ON f.id = sc.file_id "
            "WHERE sc.sevadar_id = :sid"
        ),
        {"sid": sevadar_id},
    ).all()

    # De-dupe by type id: keep the row with the latest expiry_date.
    best: dict[str, tuple] = {}
    for row in rows:
        (
            cert_id,
            type_id,
            cert_name,
            id_number,
            expiry_raw,
            file_id,
            file_deleted,
            review_status,
            waived_at,
            requires_expiry,
            manually_verified,
            manually_verified_at,
            comment,
        ) = row
        expiry: Optional[date] = None
        if expiry_raw:
            try:
                expiry = date.fromisoformat(str(expiry_raw)[:10])
            except ValueError:
                expiry = None
        active_file = file_id if file_id and file_deleted is None else None
        candidate = (
            cert_id,
            type_id,
            cert_name,
            id_number,
            expiry,
            active_file,
            review_status,
            waived_at,
            requires_expiry,
            manually_verified,
            manually_verified_at,
            comment,
        )
        if type_id not in best:
            best[type_id] = candidate
        else:
            existing_expiry = best[type_id][4]
            if expiry is not None and (existing_expiry is None or expiry > existing_expiry):
                best[type_id] = candidate

    result: list[CertItem] = []
    today = database_today(db)
    for type_id in sorted(best, key=lambda tid: best[tid][2]):
        (
            cert_id,
            type_id,
            cert_name,
            id_number,
            expiry,
            active_file,
            review_status,
            waived_at,
            requires_expiry,
            manually_verified,
            manually_verified_at,
            comment,
        ) = best[type_id]
        result.append(
            CertItem(
                id=cert_id,
                certificate_type_id=type_id,
                name=cert_name,
                id_number=id_number or None,
                expiry_date=expiry.isoformat() if expiry else None,
                comment=comment or None,
                status=_cert_display_status(
                    expiry,
                    requires_expiry=bool(requires_expiry),
                    review_status=review_status,
                    waived_at=waived_at,
                    today=today,
                ),
                file_id=active_file,
                has_evidence=active_file is not None,
                review_status=normalise_certificate_review_status(review_status),
                waived_at=(waived_at.isoformat() if hasattr(waived_at, "isoformat") else waived_at),
                manually_verified=bool(manually_verified),
                manually_verified_at=_utc_datetime_iso(manually_verified_at),
            )
        )
    return result


def _get_seva_history_for_sevadar(db, sevadar_id: str) -> list["SevaHistoryItem"]:
    """All seva for the sevadar (active + past), newest first.

    Excludes the Attendance Register admin artifact; everything else (including
    closed/past seva and Pool) is real history worth showing.
    """
    sevas = db.exec(
        select(Seva)
        .where(Seva.sevadar_id == sevadar_id, Seva.deleted_at.is_(None))
        .order_by(Seva.start_date.desc())
    ).all()
    items: list[SevaHistoryItem] = []
    for seva in sevas:
        node = db.get(SevaArea, seva.seva_area_id)
        if node is not None and node.name in EXCLUDED_AREA_NAMES:
            continue
        area = _resolve_area_names(db, seva.seva_area_id)
        items.append(
            SevaHistoryItem(
                category=area.category,
                area=area.area,
                sub_area=area.sub_area,
                role=seva.role.value,
                status=seva.status.value,
                start_date=seva.start_date.isoformat() if seva.start_date else None,
                end_date=seva.end_date.isoformat() if seva.end_date else None,
            )
        )
    return items


def _detail_to_profile_pdf_input(
    detail: SevadarDetail,
    *,
    reference_year: int,
    relevant_experience_yrs: Any = None,
    photo_bytes: bytes | None = None,
    photo_suffix: str = ".jpg",
) -> SevadarProfilePdfInput:
    public_reference = detail.human_ref or (
        f"#{detail.simsv1_sevadar_id}" if detail.simsv1_sevadar_id is not None else "Unavailable"
    )
    return SevadarProfilePdfInput(
        sevadar_id=public_reference,
        first_name=detail.first_name,
        last_name=detail.last_name,
        mobile=detail.mobile,
        email=detail.email,
        suburb=detail.suburb,
        state=detail.state,
        centre_name=detail.centre_name,
        birth_year=detail.birth_year,
        languages=list(detail.languages),
        certificates=[
            ProfileCertItem(
                name=c.name,
                status=c.status.title(),
                expiry_date=c.expiry_date,
            )
            for c in detail.certificates
        ],
        emergency_contacts=[
            ProfileEmergencyContact(
                name=c.name,
                phone=c.phone,
                is_primary=c.is_primary,
            )
            for c in detail.emergency_contacts
        ],
        current_occupation=detail.current_occupation,
        relevant_experience_yrs=relevant_experience_yrs,
        seva_history=[
            ProfileSevaHistoryItem(
                category=h.category,
                area=h.area,
                role=h.role,
                status=h.status,
                start_date=h.start_date,
                end_date=h.end_date,
            )
            for h in detail.seva_history
        ],
        reference_year=reference_year,
        photo_bytes=photo_bytes,
        photo_suffix=photo_suffix,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _age_from_birth_year(birth_year: int | None, *, as_of_year: int) -> int | None:
    if birth_year is None:
        return None
    return as_of_year - int(birth_year)


def _validate_age_filters(min_age: int | None, max_age: int | None) -> None:
    if min_age is not None and min_age < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="min_age must be >= 0",
        )
    if max_age is not None and max_age < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="max_age must be >= 0",
        )
    if min_age is not None and max_age is not None and min_age > max_age:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="min_age must be <= max_age",
        )


def _apply_age_filters(stmt, *, min_age: int | None, max_age: int | None, as_of_year: int):
    """Filter by age derived from sevadar.birth_year (excludes unknown ages)."""
    if min_age is None and max_age is None:
        return stmt
    stmt = stmt.where(Sevadar.birth_year.is_not(None))
    if min_age is not None:
        stmt = stmt.where(Sevadar.birth_year <= as_of_year - min_age)
    if max_age is not None:
        stmt = stmt.where(Sevadar.birth_year >= as_of_year - max_age)
    return stmt


@router.get(
    "",
    response_model=SevadarListResponse,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_sevadars(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    category: str | None = Query(default=None, description="Category name e.g. 'Satsang'"),
    status_filter: str | None = Query(default=None, alias="status"),
    gender: str | None = Query(default=None, description="MALE | FEMALE"),
    initiated: bool | None = Query(default=None, description="Filter on is_initiated"),
    seva_area_id: str | None = Query(
        default=None, description="Filter to sevadars with an active seva in this seva area"
    ),
    min_age: int | None = Query(default=None, ge=0, description="Minimum age (inclusive)"),
    max_age: int | None = Query(default=None, ge=0, description="Maximum age (inclusive)"),
    search: str | None = Query(
        default=None, max_length=100, description="Search by name or phone (digits)"
    ),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> SevadarListResponse:
    """List sevadars, enriched with sangat name/gender and current active seva area.

    Supports filtering by centre_id, category (root seva area name), sevadar
    status, gender, initiated flags, age range, and a search on sangat name or
    phone number.
    """
    _validate_age_filters(min_age, max_age)
    as_of_year = database_today(db).year

    # Event types to exclude from "current area" resolution (Master Tour)
    exclude_event_type_ids = {
        et.id
        for et in db.exec(
            select(EventType).where(EventType.code.in_(EXCLUDED_EVENT_TYPE_CODES))
        ).all()
    }

    # Resolve category to ALL its root SevaArea ids (a category name can have
    # one node per event type, e.g. Administration under Regular Seva AND Master
    # Tour) so filtering aggregates across every matching node.
    category_root_ids: set[str] | None = None
    category_leaf_ids: set[str] | None = None

    if category is not None:
        roots = db.exec(
            select(SevaArea.id).where(SevaArea.name == category, SevaArea.depth == 0)
        ).all()
        if not roots:
            return SevadarListResponse(total=0, items=[])
        category_root_ids = set(roots)
        # Gather all leaf ids under any matching root (depth1 areas + depth2 leaves)
        area_ids = db.exec(
            select(SevaArea.id).where(SevaArea.parent_id.in_(list(category_root_ids)))
        ).all()
        leaf_ids_list = (
            db.exec(select(SevaArea.id).where(SevaArea.parent_id.in_(area_ids))).all()
            if area_ids
            else []
        )
        category_leaf_ids = set(leaf_ids_list) | set(area_ids)

    # Build base sevadar query
    stmt = select(Sevadar).join(Sangat, Sangat.id == Sevadar.sangat_id)

    # Centre scoping (via the sevadar's sangat person): national users see all.
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return SevadarListResponse(total=0, items=[])
        stmt = stmt.where(Sangat.centre_id.in_(scoped_ids))

    if status_filter is not None:
        stmt = stmt.where(Sevadar.status == status_filter)

    if gender is not None:
        stmt = stmt.where(Sangat.gender == gender)

    if initiated is not None:
        stmt = stmt.where(Sevadar.is_initiated == initiated)

    stmt = _apply_age_filters(stmt, min_age=min_age, max_age=max_age, as_of_year=as_of_year)

    # Name + phone search — identical semantics across all three list endpoints
    # (see app.services.people_search). Sangat is already joined above. A
    # historical SIMS v1 Sevadar ID and card ID.
    stmt = apply_search(
        stmt,
        search,
        phone_cols=["mobile", "alt_phone"],
        numeric_id_cols=["sevadar.simsv1_sevadar_id", "sevadar.card_id"],
    )

    if category_leaf_ids is not None:
        # Only include sevadars who have an active seva in this category. Use a
        # correlated EXISTS rather than a JOIN: a JOIN returns the sevadar once
        # per matching active seva, so anyone with 2+ sevas in the category was
        # duplicated in the list (duplicate React keys) and double-counted in total.
        stmt = stmt.where(
            select(Seva.id)
            .where(Seva.sevadar_id == Sevadar.id)
            .where(Seva.status == SevaStatus.ACTIVE)
            .where(Seva.seva_area_id.in_(list(category_leaf_ids)))
            .exists()
        )

    if seva_area_id:
        # Only sevadars with an active seva in this specific area.
        stmt = stmt.where(
            select(Seva.id)
            .where(Seva.sevadar_id == Sevadar.id)
            .where(Seva.status == SevaStatus.ACTIVE)
            .where(Seva.seva_area_id == seva_area_id)
            .exists()
        )

    # Count total
    from sqlmodel import func

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.exec(count_stmt).one()

    # Paginate (order by the displayed name — first then last)
    stmt = stmt.order_by(Sangat.first_name, Sangat.last_name).offset(offset).limit(limit)
    sevadars = db.exec(stmt).all()
    sevadar_refs = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[sd.id for sd in sevadars],
    )

    # Build lookup of sangat_id -> (first_name, last_name, gender, centre_id)
    # Use raw SQL to avoid enum deserialization issues with legacy 'title' values.
    sangat_ids = [sd.sangat_id for sd in sevadars]
    sangat_refs = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=sangat_ids,
    )
    sangat_info: dict[str, tuple] = {}
    if sangat_ids:
        placeholders = ",".join(f"'{sid}'" for sid in sangat_ids)
        rows = db.execute(
            text(
                f"SELECT m.id, m.first_name, m.last_name, m.gender, m.centre_id, m.mobile, "
                f"sd.photo_file_id FROM sangat m "
                f"JOIN sevadar sd ON sd.sangat_id = m.id "
                f"WHERE m.id IN ({placeholders})"
            )
        ).all()
        for row in rows:
            sangat_info[row[0]] = (row[1], row[2], row[3], row[4], row[5], row[6])

    items: list[SevadarListItem] = []
    for sd in sevadars:
        minfo = sangat_info.get(sd.sangat_id)
        if minfo is None:
            continue
        first_name, last_name, gender_raw, centre_id, mobile, photo_file_id = minfo

        try:
            gender = GenderEnum(gender_raw) if gender_raw else None
        except ValueError:
            gender = None

        # Get active seva area (skipping Attendance Register / Master Tour)
        area_id, _, role = _get_active_seva_for_sevadar(
            db, sd.id, category_root_ids, exclude_event_type_ids
        )
        current_seva = _resolve_area_names(db, area_id) if area_id else None

        items.append(
            SevadarListItem(
                id=sd.id,
                human_ref=sevadar_refs.get(sd.id),
                sangat_id=sd.sangat_id,
                sangat_human_ref=sangat_refs.get(sd.sangat_id),
                simsv1_sevadar_id=sd.simsv1_sevadar_id,
                card_id=sd.card_id,
                first_name=first_name,
                last_name=last_name,
                gender=gender,
                mobile=mobile,
                age=_age_from_birth_year(sd.birth_year, as_of_year=as_of_year),
                email=sd.email,
                status=sd.status.value,
                role=role,
                centre_id=centre_id,
                seva_continuous_start_date=(
                    sd.seva_continuous_start_date.isoformat()
                    if sd.seva_continuous_start_date
                    else None
                ),
                current_seva=current_seva,
                photo_url=_photo_url(photo_file_id, "thumbnail"),
            )
        )

    return SevadarListResponse(total=total, items=items)


@router.get(
    "/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV sevadar list export",
        }
    },
)
def export_sevadars_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    centre_id: str | None = Query(default=None),
    category: str | None = Query(default=None, description="Category name e.g. 'Satsang'"),
    status_filter: str | None = Query(default=None, alias="status"),
    gender: str | None = Query(default=None, description="MALE | FEMALE"),
    initiated: bool | None = Query(default=None, description="Filter on is_initiated"),
    seva_area_id: str | None = Query(
        default=None, description="Filter to sevadars with an active seva in this seva area"
    ),
    min_age: int | None = Query(default=None, ge=0, description="Minimum age (inclusive)"),
    max_age: int | None = Query(default=None, ge=0, description="Maximum age (inclusive)"),
    search: str | None = Query(
        default=None, max_length=100, description="Search by name or phone (digits)"
    ),
    limit: int = Query(default=10000, ge=1, le=10000),
) -> Response:
    """Export sevadars matching the list filters (Spec 10 EXP-01)."""
    _validate_age_filters(min_age, max_age)
    filter_kwargs = {
        "centre_id": centre_id,
        "category": category,
        "status": status_filter,
        "gender": gender,
        "initiated": initiated,
        "seva_area_id": seva_area_id,
        "min_age": min_age,
        "max_age": max_age,
        "search": search,
        "limit": limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "sevadar.export", centre_id)
    except HTTPException:
        audit_centres = (
            {centre_id}
            if centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_sevadar_list_export_denied(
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
            reason="sevadar.export",
        )
        raise

    if centre_id is not None and db.get(Centre, centre_id) is None:
        record_sevadar_list_export_denied(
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
        record_sevadar_list_export_denied(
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
        permission="sevadar.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_sevadar_list_export(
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
        headers={
            **public_export_headers(result),
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.post(
    "",
    response_model=SevdarRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def create_sevadar(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SevdarCreate,
    response: Response,
) -> SevdarRead:
    # Scope to the sangat person's centre — cannot enrol a sevadar in another centre.
    mrow = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"),
        {"sid": body.sangat_id},
    ).first()
    if mrow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    _assert_qr_write_access(access, mrow[0])
    if body.status == SevadarStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Active Sevadars require the full registration route.",
        )
    existing = db.exec(select(Sevadar).where(Sevadar.sangat_id == body.sangat_id)).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sevadar record already exists for this sangat person.",
        )
    sd = Sevadar(
        **body.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(sd)
    db.flush()
    centre_id = mrow[0]
    try:
        issued = issue_qr_credential(
            db,
            sevadar_id=sd.id,
            centre_id=centre_id,
            actor_id=current_user.id,
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=refusal(
                "Create sevadar",
                "another change was saved at the same moment while the QR code was being made",
                "Try again.",
            ),
        ) from exc
    allocate_human_reference_for_request(
        db,
        entity_type="sevadar",
        entity_uuid=sd.id,
        centre_id=centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )
    assign_card_id_for_request(db, sevadar=sd)
    create_initial_card(
        db,
        sevadar=sd,
        centre_id=centre_id,
        actor_id=current_user.id,
        source=IdCardEventSource.API,
    )
    audit_service.record_registered(
        db,
        action="sevadar.create",
        entity_type="sevadar",
        entity_id=sd.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="sangat_id",
        old_value=None,
        new_value=body.sangat_id,
    )
    db.commit()
    db.refresh(sd)
    result = SevdarRead.model_validate(sd, from_attributes=True)
    result.human_ref = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[sd.id],
    ).get(sd.id)
    result.sangat_human_ref = current_human_references(
        db,
        entity_type="sangat",
        entity_uuids=[sd.sangat_id],
    ).get(sd.sangat_id)
    result.qr_credential_id = issued.credential.id
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/language-catalog",
    response_model=list[LanguageCatalogItem],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def language_catalog(*, db: SessionDep, current_user: CurrentUser) -> list[LanguageCatalogItem]:
    """All active languages, for the edit-form picker."""
    rows = db.execute(
        text("SELECT id, code, name FROM language WHERE is_active = 1 ORDER BY name")
    ).all()
    return [LanguageCatalogItem(id=row[0], code=row[1], name=row[2]) for row in rows]


@router.get(
    "/cert-type-catalog",
    response_model=list[CatalogItem],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def cert_type_catalog(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, centre_id: str
) -> list[CatalogItem]:
    """A centre's active certificate types, for the edit-form picker."""
    _assert_sevadar_read_access(access, centre_id)
    rows = db.execute(
        text(
            "SELECT id, name FROM certificate_type "
            "WHERE is_active = 1 AND centre_id = :cid ORDER BY name"
        ),
        {"cid": centre_id},
    ).all()
    return [CatalogItem(id=r[0], name=r[1]) for r in rows]


def _missing_required_documents(db, sevadar_id: str, centre_id: str) -> list[str]:
    """Names of active required types with no current upload or waiver."""
    rows = db.execute(
        text(
            "SELECT dt.name FROM sevadar_document_type dt "
            "WHERE dt.is_required = 1 AND dt.is_active = 1 AND dt.centre_id = :cid "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM sevadar_document sd "
            "  LEFT JOIN file f ON f.id = sd.file_id "
            "  WHERE sd.document_type_id = dt.id AND sd.sevadar_id = :sid "
            "  AND sd.superseded_at IS NULL "
            "  AND (sd.waived_at IS NOT NULL OR (sd.file_id IS NOT NULL AND f.deleted_at IS NULL))"
            ") ORDER BY dt.name"
        ),
        {"sid": sevadar_id, "cid": centre_id},
    ).all()
    return [r[0] for r in rows]


def _sevadar_photo_row(db, sevadar_id: str):
    return db.execute(
        text(
            "SELECT s.id, m.centre_id, s.photo_file_id "
            "FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()


@router.post(
    "/{sevadar_id}/photo",
    response_model=SevadarDetail,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def upload_sevadar_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    file: UploadFile = File(...),
    crop: Annotated[HeadshotCrop, Depends(headshot_crop_from_form)],
) -> SevadarDetail:
    """Set or replace photo for a Sevadar's linked person record."""
    row = _sevadar_photo_row(db, sevadar_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    owner_id, centre_id, old_file_id = row
    assert_centre_permission(access, "sevadar.write", centre_id)
    assert_centre_permission(access, "sevadar.read", centre_id)
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — max {settings.MAX_UPLOAD_MB} MB.",
        )
    try:
        set_sevadar_photo(
            db,
            owner_id,
            raw,
            file.filename,
            current_user.id,
            x=crop.x,
            y=crop.y,
            width=crop.width,
            height=crop.height,
            expected_old_id=old_file_id,
            require_expected_old=True,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=409, detail="Photo changed; refresh and try again."
        ) from exc
    audit_service.record_registered(
        db,
        action="sevadar.photo_set",
        entity_type="sevadar",
        entity_id=sevadar_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="photo_file_id",
        old_value="set" if old_file_id else None,
        new_value="set",
    )
    db.commit()
    return get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)


@router.delete(
    "/{sevadar_id}/photo",
    response_model=SevadarDetail,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def delete_sevadar_photo(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
) -> SevadarDetail:
    """Remove a Sevadar photo and return the updated profile."""
    row = _sevadar_photo_row(db, sevadar_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    owner_id, centre_id, old_file_id = row
    assert_centre_permission(access, "sevadar.write", centre_id)
    assert_centre_permission(access, "sevadar.read", centre_id)
    try:
        clear_sevadar_photo(
            db,
            owner_id,
            current_user.id,
            expected_old_id=old_file_id,
            require_expected_old=True,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=409, detail="Photo changed; refresh and try again."
        ) from exc
    audit_service.record_registered(
        db,
        action="sevadar.photo_clear",
        entity_type="sevadar",
        entity_id=sevadar_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="photo_file_id",
        old_value="set" if old_file_id else None,
        new_value=None,
    )
    db.commit()
    return get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)


@router.get(
    "/{sevadar_id}/profile/export",
    responses={
        200: {
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
            "description": "Sevadar profile PDF export",
        }
    },
)
def export_sevadar_profile_pdf(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    sevadar_id: str,
) -> Response:
    """Export a sevadar profile sheet as PDF (Spec 10 RPT-07)."""
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")

    centre_id = _sevadar_centre_id(db, sevadar_id)
    filter_scope = freeze_profile_filter_scope(sevadar_id=sevadar_id)
    try:
        allowed_centre_ids_for_permission(access, "sevadar.profile.export", centre_id)
    except HTTPException:
        record_profile_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=centre_id,
            filter_scope=filter_scope,
            reason="sevadar.profile.export",
        )
        raise

    def record_totp_denial() -> None:
        record_profile_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=centre_id,
            filter_scope=filter_scope,
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="sevadar.profile.export",
        on_denied=record_totp_denial,
    )

    detail = get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)
    assert centre_id is not None
    photo_file_id = db.execute(
        text("SELECT photo_file_id FROM sevadar WHERE id = :sid"),
        {"sid": sevadar_id},
    ).scalar()
    photo_bytes, photo_suffix = load_profile_photo_bytes(db, photo_file_id)
    profile = _detail_to_profile_pdf_input(
        detail,
        reference_year=centre_today(db, centre_id).year,
        relevant_experience_yrs=sd.relevant_experience_yrs,
        photo_bytes=photo_bytes,
        photo_suffix=photo_suffix,
    )
    display_tz = database_time_zone(db)
    try:
        result = build_sevadar_profile_export(
            db,
            actor_id=current_user.id,
            profile=profile,
            centre_id_for_audit=centre_id,
            display_timezone=display_tz,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return Response(
        content=result.body,
        media_type="application/pdf",
        headers={
            **public_export_headers(result),
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/{sevadar_id}",
    response_model=SevadarDetail,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def get_sevadar(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> SevadarDetail:
    """Get one sevadar, enriched with sangat contact, centre, and current area.

    Loaded by ID, then access-checked against the sevadar's sangat centre so a
    centre-scoped user can't pull a profile from another centre.
    """
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    sangat_row = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"),
        {"sid": sd.sangat_id},
    ).first()
    if sangat_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, _sevadar_centre_id(db, sevadar_id))

    # Sangat projection via raw SQL (legacy mixed-case title enum breaks ORM load)
    row = db.execute(
        text(
            "SELECT first_name, last_name, title, middle_name, preferred_name, "
            "gender, mobile, alt_phone, centre_id, contact_preference, comments "
            "FROM sangat WHERE id = :sid"
        ),
        {"sid": sd.sangat_id},
    ).first()
    first_name = last_name = title = middle_name = gender_raw = mobile = alt_phone = None
    preferred_name = None
    centre_id = contact_preference = comments = None
    photo_file_id = sd.photo_file_id
    if row is not None:
        (
            first_name,
            last_name,
            title,
            middle_name,
            preferred_name,
            gender_raw,
            mobile,
            alt_phone,
            centre_id,
            contact_preference,
            comments,
        ) = row
    # The Satsang seva waitlist is held against the sangat person.
    on_waitlist = (
        db.execute(
            text(
                "SELECT 1 FROM waitlist_entry we "
                "JOIN waitlist_type wt ON wt.id = we.waitlist_type_id "
                "WHERE we.sangat_id = :sid AND wt.code = 'SATSANG' "
                "AND we.deleted_at IS NULL AND we.status <> 'REMOVED' LIMIT 1"
            ),
            {"sid": sd.sangat_id},
        ).first()
        is not None
    )
    gender = gender_raw
    email = sd.email
    m_birth_year = sd.birth_year
    m_current_occupation = sd.current_occupation

    centre_name = None
    if centre_id is not None:
        crow = db.execute(
            text("SELECT name FROM centre WHERE id = :cid"), {"cid": centre_id}
        ).first()
        centre_name = crow[0] if crow else None

    suburb = family_suburb_for_sangat(db, sd.sangat_id)
    postcode = family_postcode_for_sangat(db, sd.sangat_id)
    state = family_state_for_sangat(db, sd.sangat_id)

    person_family_row = db.execute(
        text("SELECT family_id FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
        {"sid": sd.sangat_id},
    ).first()
    person_family_id = person_family_row[0] if person_family_row else None
    person_family_label = (
        current_human_references(db, entity_type="family", entity_uuids=[person_family_id]).get(
            person_family_id
        )
        if person_family_id
        else None
    )

    exclude_event_type_ids = {
        et.id
        for et in db.exec(
            select(EventType).where(EventType.code.in_(EXCLUDED_EVENT_TYPE_CODES))
        ).all()
    }
    area_id, _, role = _get_active_seva_for_sevadar(db, sd.id, None, exclude_event_type_ids)
    current_seva = _resolve_area_names(db, area_id) if area_id else None

    languages = _get_languages_for_sevadar(db, sd.id)
    certificates = _get_certificates_for_sevadar(db, sd.id)
    active_credential = active_qr_credential(db, sd.id)

    return SevadarDetail(
        id=sd.id,
        card_id=sd.card_id,
        human_ref=current_human_references(
            db,
            entity_type="sevadar",
            entity_uuids=[sd.id],
        ).get(sd.id),
        sangat_id=sd.sangat_id,
        sangat_human_ref=current_human_references(
            db,
            entity_type="sangat",
            entity_uuids=[sd.sangat_id],
        ).get(sd.sangat_id),
        simsv1_sevadar_id=sd.simsv1_sevadar_id,
        profile_kind=getattr(sd, "profile_kind", None) or "PERMANENT",
        first_name=first_name,
        last_name=last_name,
        title=title,
        middle_name=middle_name,
        preferred_name=preferred_name,
        gender=gender,
        mobile=mobile,
        alt_phone=alt_phone,
        email=email,
        status=sd.status.value,
        centre_id=centre_id,
        centre_name=centre_name,
        role=role,
        suburb=suburb,
        postcode=postcode,
        state=state,
        birth_year=m_birth_year,
        is_initiated=sd.is_initiated,
        current_occupation=m_current_occupation,
        relevant_experience_yrs=sd.relevant_experience_yrs,
        previous_occupation=sd.previous_occupation,
        contact_preference=contact_preference,
        comments=comments,
        induction_completed=sd.induction_completed,
        on_waitlist=on_waitlist,
        induction_completed_at=(
            sd.induction_completed_at.isoformat() if sd.induction_completed_at else None
        ),
        general_comments=sd.general_comments,
        seva_continuous_start_date=(
            sd.seva_continuous_start_date.isoformat() if sd.seva_continuous_start_date else None
        ),
        current_seva=current_seva,
        languages=languages,
        certificates=certificates,
        emergency_contacts=_get_emergency_contacts_for_sevadar(db, sd.id),
        seva_history=_get_seva_history_for_sevadar(db, sd.id),
        family_id=person_family_id,
        family_label=person_family_label,
        photo_url=_photo_url(photo_file_id, "profile"),
        qr_credential_id=active_credential.id if active_credential is not None else None,
        has_previous_qr_code=has_revertible_qr_credential(db, sd.id),
        missing_required_documents=(
            _missing_required_documents(db, sd.id, centre_id) if centre_id else []
        ),
    )


def _apply_sevadar_waitlist(
    db,
    *,
    sangat_id: str,
    centre_id: str,
    on_waitlist: bool,
    actor_id: str,
) -> None:
    """Apply the Satsang seva waitlist for this sevadar's sangat person.

    The waitlist belongs to the sangat record, and the service converts a
    sevadar with no active seva to Pipeline, so this is not a cosmetic flag.
    """
    try:
        apply_waitlist_checkbox(db, sangat_id, centre_id, on_waitlist, None, actor_id)
    except BlockedSevadarError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (MissingPipelineFieldsError, PipelineError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.patch(
    "/{sevadar_id}",
    response_model=SevadarDetail,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def update_sevadar(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: SevadarUpdate,
) -> SevadarDetail:
    """Update a sevadar's editable sangat-contact and sevadar fields."""
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    centre_id = _sevadar_centre_id(db, sevadar_id)
    _assert_qr_write_access(access, centre_id)

    data = body.model_dump(exclude_unset=True)
    requested_status = data.get("status")
    explicit_active = (
        requested_status is SevadarStatus.ACTIVE or requested_status == SevadarStatus.ACTIVE.value
    )
    if requested_status is not None:
        try:
            target_status = SevadarStatus(requested_status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid status: {requested_status}",
            )
        # Keep this guard at the route-level operator boundary: bulk imports
        # and fixture loads must write historical status and attendance rows.
        seva_service.assert_no_open_attendance_before_status_change(db, sevadar_id, target_status)
        seva_service.assert_no_active_seva_before_status_change(db, sevadar_id, target_status)
    _validate_resource_references(db, centre_id=centre_id, data=data)

    # Snapshot the "before" value of every scalar field this request touches,
    # so we can log a clean before/after audit row per changed field once the
    # mutations below have applied.
    _SANGAT_AUDIT_FIELDS = (
        "first_name",
        "last_name",
        "title",
        "middle_name",
        "preferred_name",
        "gender",
        "mobile",
        "alt_phone",
        "contact_preference",
        "comments",
    )
    _SEVADAR_AUDIT_FIELDS = (
        "status",
        "email",
        "birth_year",
        "relevant_experience_yrs",
        "is_initiated",
        "induction_completed",
        "induction_completed_at",
        "current_occupation",
        "previous_occupation",
        "general_comments",
    )
    audit_before: dict[str, object] = {}
    audit_after: dict[str, object] = {}
    sangat_audit_keys = [k for k in _SANGAT_AUDIT_FIELDS if k in data]
    if sangat_audit_keys:
        cols = ", ".join(sangat_audit_keys)
        mrow = db.execute(
            text(f"SELECT {cols} FROM sangat WHERE id = :sid"), {"sid": sd.sangat_id}
        ).first()
        for k in sangat_audit_keys:
            audit_before[k] = getattr(mrow, k)
            v = data[k]
            audit_after[k] = v.value if hasattr(v, "value") else v
    for k in _SEVADAR_AUDIT_FIELDS:
        if k in data:
            audit_before[k] = getattr(sd, k)
            audit_after[k] = data[k]
    # induction_completed_at may change even when not itself in `data` (it gets
    # auto-stamped/cleared alongside induction_completed below) — snapshot its
    # before-value now so that implicit change still shows up in the audit log.
    induction_at_implicit = "induction_completed" in data and "induction_completed_at" not in data
    if induction_at_implicit:
        audit_before["induction_completed_at"] = sd.induction_completed_at

    # Sangat fields via raw SQL (avoid the legacy mixed-case title enum ORM issue).
    sangat_cols: dict[str, object] = {}
    for k in (
        "first_name",
        "last_name",
        "title",
        "middle_name",
        "preferred_name",
        "gender",
        "mobile",
        "alt_phone",
        "contact_preference",
        "comments",
    ):
        if k in data:
            v = data[k]
            sangat_cols[k] = v.value if hasattr(v, "value") else v
    if sangat_cols:
        sets = ", ".join(f"{c} = :{c}" for c in sangat_cols)
        params = dict(sangat_cols)
        params["sid"] = sd.sangat_id
        db.execute(text(f"UPDATE sangat SET {sets} WHERE id = :sid"), params)

    # After the column writes, so the move's duplicate check compares the names
    # the person ends up with.
    destination_centre_id = move_sangat_centre(
        db,
        sangat_id=sd.sangat_id,
        destination_centre_id=data.get("centre_id"),
        access=access,
        actor_id=current_user.id,
    )
    # The audit trail stays with the centre that held the record when the edit
    # was made, matching PATCH /sangat/{id}.
    audit_centre_id = centre_id
    if destination_centre_id is not None:
        audit_before["centre_id"] = centre_id
        audit_after["centre_id"] = destination_centre_id
        # Everything below acts on the person as they now are; the centre just
        # left would make the helpers that check it reject the save.
        centre_id = destination_centre_id

    # Suburb -> family household address (Decision 031)
    if "suburb" in data and data["suburb"] is not None and str(data["suburb"]).strip():
        set_family_suburb_for_sangat(
            db,
            sangat_id=sd.sangat_id,
            centre_id=centre_id,
            suburb=str(data["suburb"]),
            actor_id=current_user.id,
        )

    if "family_id" in data and data["family_id"] is not None:
        new_family_id = str(data["family_id"]).strip()
        if new_family_id:
            fam_check = db.execute(
                text("SELECT id FROM family WHERE id = :fid AND centre_id = :cid"),
                {"fid": new_family_id, "cid": centre_id},
            ).first()
            if fam_check is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="family_id must reference a family in the sevadar's centre.",
                )
            old_family_id = link_sangat_to_family(
                db,
                sangat_id=sd.sangat_id,
                family_id=new_family_id,
                actor_id=current_user.id,
                centre_id=centre_id,
            )
            audit_before["family_id"] = old_family_id
            audit_after["family_id"] = new_family_id

    resource_before: dict[str, tuple[int, str]] = {}
    for field, table, columns in _SEVADAR_RESOURCE_SPECS:
        if data.get(field) is not None:
            count = _resource_count(db, table=table, sevadar_id=sd.id)
            if count > _RESOURCE_DIGEST_MAX_ROWS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Resource collection is too large to audit safely.",
                )
            resource_before[field] = (
                count,
                _resource_digest(
                    db,
                    table=table,
                    columns=columns,
                    sevadar_id=sd.id,
                    row_count=count,
                ),
            )

    for k in (
        "email",
        "birth_year",
        "relevant_experience_yrs",
        "is_initiated",
        "induction_completed",
        "induction_completed_at",
        "current_occupation",
        "previous_occupation",
        "general_comments",
    ):
        if k in data:
            setattr(sd, k, data[k])
    # Stamp today when induction flips on without an explicit date; clear it
    # when un-marking so a re-completion later gets a fresh date.
    if "induction_completed" in data:
        if data["induction_completed"] and "induction_completed_at" not in data:
            sd.induction_completed_at = database_today(db)
        elif not data["induction_completed"]:
            sd.induction_completed_at = None
        if induction_at_implicit:
            audit_after["induction_completed_at"] = sd.induction_completed_at
    sd.updated_by = current_user.id
    db.add(sd)

    # Sub-resources — when present, REPLACE existing rows
    if data.get("language_ids") is not None:
        db.execute(text("DELETE FROM sevadar_language WHERE sevadar_id = :sid"), {"sid": sd.id})
        for lid in data["language_ids"]:
            db.execute(
                text(
                    "INSERT INTO sevadar_language (id, sevadar_id, language_id, "
                    "created_at, updated_at) VALUES (:id, :sid, :lid, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"id": new_uuid(), "sid": sd.id, "lid": lid},
            )

    if data.get("certificates") is not None:
        _replace_sevadar_certificates(
            db,
            sevadar_id=sd.id,
            certificates=list(data["certificates"]),
            actor_id=current_user.id,
        )

    if data.get("emergency_contacts") is not None:
        db.execute(text("DELETE FROM emergency_contact WHERE sevadar_id = :sid"), {"sid": sd.id})
        for ec in data["emergency_contacts"]:
            db.execute(
                text(
                    "INSERT INTO emergency_contact (id, sevadar_id, name, phone, "
                    "relationship, is_primary, notes, created_at, updated_at) "
                    "VALUES (:id, :sid, :name, :phone, :rel, :pri, :notes, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {
                    "id": new_uuid(),
                    "sid": sd.id,
                    "name": ec["name"],
                    "phone": ec.get("phone") or None,
                    "rel": ec.get("relationship") or None,
                    "pri": 1 if ec.get("is_primary") else 0,
                    "notes": ec.get("notes") or None,
                },
            )
        audit_service.record_registered(
            db,
            action="sevadar.subresource_update",
            entity_type="sevadar",
            entity_id=sd.id,
            actor_id=current_user.id,
            centre_id=centre_id,
            field="emergency_contacts",
            old_value="replaced",
            new_value=len(data["emergency_contacts"]),
        )

    if data.get("language_ids") is not None:
        audit_service.record_registered(
            db,
            action="sevadar.subresource_update",
            entity_type="sevadar",
            entity_id=sd.id,
            actor_id=current_user.id,
            centre_id=centre_id,
            field="language_ids",
            old_value="replaced",
            new_value=len(data["language_ids"]),
        )

    if data.get("certificates") is not None:
        audit_service.record_registered(
            db,
            action="sevadar.subresource_update",
            entity_type="sevadar",
            entity_id=sd.id,
            actor_id=current_user.id,
            centre_id=centre_id,
            field="certificates",
            old_value="replaced",
            new_value=len(data["certificates"]),
        )

    if "suburb" in data:
        audit_service.record_registered(
            db,
            action="sevadar.subresource_update",
            entity_type="sevadar",
            entity_id=sd.id,
            actor_id=current_user.id,
            centre_id=centre_id,
            field="suburb",
            old_value=None,
            new_value=data["suburb"],
        )

    for field, table, columns in _SEVADAR_RESOURCE_SPECS:
        if field in resource_before:
            after_count = _resource_count(db, table=table, sevadar_id=sd.id)
            if after_count > _RESOURCE_DIGEST_MAX_ROWS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Resource collection is too large to audit safely.",
                )
            after_digest = _resource_digest(
                db,
                table=table,
                columns=columns,
                sevadar_id=sd.id,
                row_count=after_count,
            )
            before_count, before_digest = resource_before[field]
            if (
                before_count == after_count
                and before_digest == after_digest
                and before_count <= _RESOURCE_DIGEST_MAX_ROWS
            ):
                continue
            audit_service.record_registered(
                db,
                action="sevadar.update",
                entity_type="sevadar",
                entity_id=sd.id,
                actor_id=current_user.id,
                centre_id=centre_id,
                field=field,
                old_value=f"count:{before_count};digest:{before_digest}",
                new_value=f"count:{after_count};digest:{after_digest}",
            )
    if explicit_active:
        db.flush()
        missing = missing_application_fields(db, sd.id)
        if missing:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Complete these fields before setting status to Active: "
                    + ", ".join(missing)
                    + "."
                ),
            )
    if requested_status is not None:
        try:
            sd.status = SevadarStatus(requested_status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid status: {requested_status}",
            )
        db.add(sd)
        db.flush()
    # Applied last, and after the centre move so the entry is written against
    # the centre the person now belongs to. The edit form always submits its
    # status dropdown, so applying the waitlist any earlier let that status
    # overwrite the Pipeline conversion the tick had just made.
    waitlist_requested = "on_waitlist" in data and data["on_waitlist"] is not None
    waitlist_turned_on = waitlist_requested and bool(data["on_waitlist"])
    if waitlist_requested:
        status_before_waitlist = sd.status
        _apply_sevadar_waitlist(
            db,
            sangat_id=sd.sangat_id,
            centre_id=centre_id,
            on_waitlist=bool(data["on_waitlist"]),
            actor_id=current_user.id,
        )
        db.refresh(sd)
        if sd.status is not status_before_waitlist:
            audit_before.setdefault("status", status_before_waitlist.value)
            audit_after["status"] = sd.status.value
    # Joining the waitlist always keeps Pipeline, even when the application
    # fields are complete, so promotion is skipped on a request that ticks it.
    promoted = not waitlist_turned_on and promote_pipeline_if_complete(db, sd.id, current_user.id)
    if promoted:
        audit_before["status"] = SevadarStatus.PIPELINE.value
        audit_after["status"] = SevadarStatus.ACTIVE.value

    audit_service.record_field_changes(
        db,
        entity_type="sevadar",
        entity_id=sd.id,
        actor_id=current_user.id,
        centre_id=audit_centre_id,
        before=audit_before,
        after=audit_after,
        action="sevadar.update",
    )

    db.commit()
    return get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)


@router.post(
    "/{sevadar_id}/qr-code/regenerate",
    response_model=SevadarDetail,
    dependencies=[Depends(require_privileged_permission("qr_credential.reset"))],
)
def regenerate_qr_code(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: QrResetRequest,
    response: Response,
) -> SevadarDetail:
    """Make a new QR code for a stated reason; the card row closes and a new one starts."""
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise _qr_sevadar_missing(QR_RESET_ACTION)
    centre_id = _sevadar_centre_id(db, sevadar_id)
    _assert_qr_reset_access(access, centre_id, action=QR_RESET_ACTION)

    try:
        issued = reset_card_qr(db, sevadar_id=sd.id, body=body, actor_id=current_user.id)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=refusal(
                QR_RESET_ACTION,
                f"another change to {card_subject(db, sevadar_id).label} was saved at the "
                "same moment",
                "Try again.",
            ),
        ) from exc

    db.commit()
    detail = get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)
    detail.qr_credential_id = issued.credential.id
    response.headers["Cache-Control"] = "no-store"
    return detail


@router.post(
    "/{sevadar_id}/qr-code/revert",
    response_model=SevadarDetail,
    dependencies=[Depends(require_privileged_permission("qr_credential.reset"))],
)
def revert_qr_code(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: QrResetUndoRequest | None = None,
) -> SevadarDetail:
    """Put the previous QR code and card row back, without returning its raw token."""
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise _qr_sevadar_missing(QR_UNDO_ACTION)
    centre_id = _sevadar_centre_id(db, sevadar_id)
    _assert_qr_reset_access(access, centre_id, action=QR_UNDO_ACTION)

    undo_card_qr_reset(
        db,
        sevadar_id=sd.id,
        body=body or QrResetUndoRequest(),
        actor_id=current_user.id,
    )

    db.commit()
    return get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sevadar_id)


@router.post(
    "/register",
    response_model=SevadarDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def register_sevadar(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SevadarRegister,
    response: Response,
) -> SevadarDetail:
    """Create a sevadar — for a brand-new sangat person, or (when body.sangat_id
    is set) for an existing person, in one step."""
    duplicate_candidates: list = []
    selected_duplicate = None
    selected_updates: dict[str, object] = {}
    emergency_contacts_for_insert: list[dict[str, object]] | None = None
    selected_family_id = body.family_id
    selected_family_suburb = body.suburb
    if body.sangat_id is None:
        _assert_qr_write_access(access, body.centre_id)
    if body.sangat_id is None and selected_family_id:
        family_row = db.execute(
            text("SELECT suburb FROM family WHERE id = :family_id AND centre_id = :centre_id"),
            {"family_id": selected_family_id, "centre_id": body.centre_id},
        ).first()
        if family_row is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="family_id must reference a family in the selected centre.",
            )
        selected_family_suburb = family_row[0]
    if body.sangat_id is None:
        duplicate_candidates = find_duplicate_candidates(
            db,
            {
                "first_name": body.first_name,
                "last_name": body.last_name,
                "mobile": body.mobile,
                "email": body.email,
                "suburb": selected_family_suburb,
                "emergency_contacts": [
                    item.model_dump() for item in (body.emergency_contacts or [])
                ],
            },
        )
        threshold = effective_duplicate_threshold(db, body.centre_id)
        likely = [
            candidate
            for candidate in duplicate_candidates
            if candidate.score >= threshold
            and any(reason.startswith("name_") for reason in candidate.reasons)
            and any(reason in {"mobile_exact", "email_exact"} for reason in candidate.reasons)
        ]
        if likely and body.duplicate_action not in {"CREATE_SEPARATE", "USE_EXISTING"}:
            audit_service.record_registered(
                db,
                action="sevadar.duplicate_candidates.blocked",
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
                    "message": "Review likely duplicate profiles before registration.",
                    "candidates": [
                        duplicate_candidate_payload(
                            item,
                            redact_personal=(
                                not access.is_national and item.centre_id != body.centre_id
                            ),
                        )
                        for item in duplicate_candidates
                    ],
                },
            )
        if body.duplicate_action == "USE_EXISTING":
            selected_duplicate = next(
                (item for item in likely if item.candidate_id == body.duplicate_candidate_id),
                None,
            )
            if selected_duplicate is None or (
                body.duplicate_score is not None
                and body.duplicate_score != selected_duplicate.score
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "DUPLICATE_CANDIDATE_CHANGED",
                        "message": "Candidate changed; review again.",
                    },
                )
            selected_updates["sangat_id"] = selected_duplicate.candidate_id
            decisions = body.duplicate_field_decisions
            if decisions.get("name") in {"KEEP_EXISTING", "USE_SUBMITTED", "LEAVE_UNCHANGED"}:
                decisions = {
                    **decisions,
                    "first_name": decisions.get("first_name", decisions["name"]),
                    "last_name": decisions.get("last_name", decisions["name"]),
                }
            if decisions.get("first_name") == "KEEP_EXISTING":
                selected_updates["first_name"] = selected_duplicate.first_name
            if decisions.get("last_name") == "KEEP_EXISTING":
                selected_updates["last_name"] = selected_duplicate.last_name
            if decisions.get("mobile") == "KEEP_EXISTING":
                selected_updates["mobile"] = selected_duplicate.mobile
            if decisions.get("email") in {"KEEP_EXISTING", "LEAVE_UNCHANGED"}:
                selected_updates["email"] = selected_duplicate.email
            if decisions.get("suburb") == "KEEP_EXISTING":
                selected_updates["suburb"] = selected_duplicate.suburb
            submitted_contacts = [item.model_dump() for item in (body.emergency_contacts or [])]
            candidate_contacts = [dict(item) for item in selected_duplicate.emergency_contacts]
            merged_contacts: list[dict[str, object]] = []
            for contact in [*candidate_contacts, *submitted_contacts]:
                key = normalise_emergency_contact_key(contact)
                if not any(
                    normalise_emergency_contact_key(existing) == key for existing in merged_contacts
                ):
                    merged_contacts.append(contact)
            contact_decisions = decisions.get("emergency_contacts", [])
            emergency_contacts_for_insert = []
            for contact in merged_contacts:
                key = normalise_emergency_contact_key(contact)
                decision = emergency_contact_decision(contact_decisions, contact)
                existing = next(
                    (
                        item
                        for item in candidate_contacts
                        if normalise_emergency_contact_key(item) == key
                    ),
                    None,
                )
                submitted = next(
                    (
                        item
                        for item in submitted_contacts
                        if normalise_emergency_contact_key(item) == key
                    ),
                    None,
                )
                chosen = submitted if decision == "USE_SUBMITTED" else existing
                if chosen is not None:
                    emergency_contacts_for_insert.append(chosen)
            body = body.model_copy(update=selected_updates)
    if body.sangat_id:
        # Link to existing sangat person rather than creating duplicate.
        mrow = db.execute(
            text("SELECT id, centre_id FROM sangat WHERE id = :sid"),
            {"sid": body.sangat_id},
        ).first()
        if mrow is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found"
            )
        _assert_qr_write_access(access, mrow[1])
        sangat_centre_id = mrow[1]
        if db.exec(select(Sevadar).where(Sevadar.sangat_id == body.sangat_id)).first() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A sevadar record already exists for this sangat person.",
            )
        sangat_id = body.sangat_id
        # Persist edits from pre-filled wizard back onto sangat record.
        sangat_cols: dict[str, object] = {}
        for k in (
            "first_name",
            "last_name",
            "title",
            "middle_name",
            "preferred_name",
            "gender",
            "mobile",
            "alt_phone",
            "contact_preference",
            "comments",
        ):
            if selected_duplicate is not None and decisions.get(k) in {"LEAVE", "LEAVE_UNCHANGED"}:
                continue
            if selected_duplicate is not None and decisions.get(k) not in {
                "USE_SUBMITTED",
                "KEEP_EXISTING",
            }:
                continue
            if k in body.model_fields_set:
                v = getattr(body, k)
                sangat_cols[k] = v.value if hasattr(v, "value") else v
        if sangat_cols:
            sangat_cols["updated_by"] = current_user.id
            sets = ", ".join(f"{c}=:{c}" for c in sangat_cols)
            params = dict(sangat_cols)
            params["sid"] = sangat_id
            db.execute(
                text(f"UPDATE sangat SET {sets}, updated_at=CURRENT_TIMESTAMP WHERE id=:sid"),
                params,
            )
        if (
            body.suburb is not None
            and str(body.suburb).strip()
            and (
                selected_duplicate is None
                or body.duplicate_field_decisions.get("suburb") == "USE_SUBMITTED"
            )
        ):
            set_family_suburb_for_sangat(
                db,
                sangat_id=sangat_id,
                centre_id=sangat_centre_id,
                suburb=str(body.suburb),
                actor_id=current_user.id,
            )
        else:
            # Existing person must already have a family after Decision 031 backfill;
            # if still orphan, require suburb on this request.
            has_family = db.execute(
                text("SELECT 1 FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
                {"sid": sangat_id},
            ).first()
            if has_family is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="suburb is required to create a household for this sangat person.",
                )
    else:
        _assert_qr_write_access(access, body.centre_id)
        if not selected_family_id and (not body.suburb or not str(body.suburb).strip()):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="suburb is required when creating a new sangat person (household address).",
            )
        sangat_centre_id = body.centre_id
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
        sangat_id = sangat.id
        if body.title is not None:
            db.execute(
                text("UPDATE sangat SET title = :title WHERE id = :sid"),
                {"title": body.title.value, "sid": sangat_id},
            )
        allocate_human_reference_for_request(
            db,
            entity_type="sangat",
            entity_uuid=sangat_id,
            centre_id=sangat_centre_id,
            writer_id=f"api:{current_user.id}",
            created_by=current_user.id,
        )
        if selected_family_id:
            family_id = selected_family_id
        else:
            family_id = create_family(
                db,
                centre_id=sangat_centre_id,
                suburb=str(body.suburb),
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

    _validate_resource_references(
        db,
        centre_id=sangat_centre_id,
        data=body.model_dump(exclude_unset=True),
    )

    requested_status = body.status
    sd_status = requested_status
    sd = Sevadar(
        sangat_id=sangat_id,
        email=body.email,
        status=sd_status,
        birth_year=body.birth_year,
        is_initiated=body.is_initiated,
        current_occupation=body.current_occupation,
        relevant_experience_yrs=body.relevant_experience_yrs,
        induction_completed=body.induction_completed,
        induction_completed_at=(
            (body.induction_completed_at or database_today(db))
            if body.induction_completed
            else None
        ),
        previous_occupation=body.previous_occupation,
        general_comments=body.general_comments,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(sd)
    db.flush()
    if body.on_waitlist:
        _apply_sevadar_waitlist(
            db,
            sangat_id=sangat_id,
            centre_id=sangat_centre_id,
            on_waitlist=True,
            actor_id=current_user.id,
        )
    issued = issue_qr_credential(
        db,
        sevadar_id=sd.id,
        centre_id=sangat_centre_id,
        actor_id=current_user.id,
    )
    allocate_human_reference_for_request(
        db,
        entity_type="sevadar",
        entity_uuid=sd.id,
        centre_id=sangat_centre_id,
        writer_id=f"api:{current_user.id}",
        created_by=current_user.id,
    )
    assign_card_id_for_request(db, sevadar=sd)
    create_initial_card(
        db,
        sevadar=sd,
        centre_id=sangat_centre_id,
        actor_id=current_user.id,
        source=IdCardEventSource.API,
    )
    db.refresh(sd)

    if body.duplicate_action in {"USE_EXISTING", "CREATE_SEPARATE"} and duplicate_candidates:
        review = record_duplicate_review(
            db,
            {
                "centre_id": sangat_centre_id,
                "candidate_scores": {
                    item.candidate_id: item.score for item in duplicate_candidates
                },
                "candidate_ids": [item.candidate_id for item in duplicate_candidates],
                "score": selected_duplicate.score
                if selected_duplicate is not None
                else max(item.score for item in duplicate_candidates),
                "action": body.duplicate_action,
                "field_decisions": body.duplicate_field_decisions,
                "result_sangat_id": selected_duplicate.candidate_id
                if selected_duplicate is not None
                else sangat_id,
                "linked_sangat_id": selected_duplicate.candidate_id
                if selected_duplicate is not None
                else sangat_id,
            },
            actor_id=current_user.id,
        )
        audit_service.record_duplicate_review_event(
            db,
            review_id=review.id,
            actor_id=current_user.id,
            centre_id=sangat_centre_id,
            action=body.duplicate_action,
        )

    if body.language_ids:
        for lid in body.language_ids:
            db.execute(
                text(
                    "INSERT INTO sevadar_language (id, sevadar_id, language_id, "
                    "created_at, updated_at) VALUES (:id, :sid, :lid, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"id": new_uuid(), "sid": sd.id, "lid": lid},
            )

    if body.certificates:
        _replace_sevadar_certificates(
            db,
            sevadar_id=sd.id,
            certificates=[c.model_dump() for c in body.certificates],
            actor_id=current_user.id,
        )

    contacts_to_insert = (
        emergency_contacts_for_insert
        if emergency_contacts_for_insert is not None
        else [item.model_dump() for item in (body.emergency_contacts or [])]
    )
    for ec in contacts_to_insert:
        db.execute(
            text(
                "INSERT INTO emergency_contact (id, sevadar_id, name, phone, "
                "relationship, is_primary, notes, created_at, updated_at) "
                "VALUES (:id, :sid, :name, :phone, :rel, :pri, :notes, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "id": new_uuid(),
                "sid": sd.id,
                "name": ec.get("name"),
                "phone": ec.get("phone") or None,
                "rel": ec.get("relationship") or None,
                "pri": 1 if ec.get("is_primary") else 0,
                "notes": ec.get("notes") or None,
            },
        )
    if requested_status is SevadarStatus.ACTIVE:
        db.flush()
        missing = missing_application_fields(db, sd.id)
        if missing:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Complete these fields before creating an Active Sevadar: "
                    + ", ".join(missing)
                    + "."
                ),
            )

    audit_service.record_registered(
        db,
        action="sevadar.register",
        entity_type="sevadar",
        entity_id=sd.id,
        actor_id=current_user.id,
        centre_id=sangat_centre_id,
        field="sangat_id",
        old_value=None,
        new_value=sangat_id,
    )
    db.commit()

    detail = get_sevadar(db=db, current_user=current_user, access=access, sevadar_id=sd.id)
    detail.qr_credential_id = issued.credential.id
    response.headers["Cache-Control"] = "no-store"
    return detail


# ---------------------------------------------------------------------------
# Seva management (nested under a sevadar) — logic lives in seva_service.
# ---------------------------------------------------------------------------


@router.get(
    "/{sevadar_id}/seva",
    response_model=list[SevaRecord],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_sevadar_seva(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> list[SevaRecord]:
    """List the sevadar's seva (active + past), newest first.

    Each row carries its id (for edit/finish), resolved category/area/sub_area,
    role, status, dates and the event name.  Attendance Register rows are
    excluded (same as the seva-history view).
    """
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, _sevadar_centre_id(db, sevadar_id))
    return seva_service.list_seva_for_sevadar(db, sevadar_id)


@router.post(
    "/{sevadar_id}/seva",
    response_model=SevaRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def create_sevadar_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: SevaCreateBody,
) -> SevaRecord:
    """Create an ACTIVE seva for the sevadar.

    Body requires ``event_id`` and ``seva_area_id``. The event must be active,
    at the sevadar's centre, and share the leaf's event type (Spec 06 —
    no auto-select of the first matching event by name).
    """
    sd = db.get(Sevadar, sevadar_id)
    if sd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    seva_service.assert_sevadar_active_for_seva(db, sevadar_id)
    home_centre = _sevadar_centre_id(db, sevadar_id)
    if home_centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    event = db.get(Event, body.event_id) if body.event_id else None
    ops_centre = event.centre_id if event is not None else home_centre
    national_write = access.is_national and "sevadar.write" in access.national_permissions
    home_write = national_write or "sevadar.write" in access.permissions_for(home_centre)
    ops_write = national_write or "sevadar.write" in access.permissions_for(ops_centre)
    if not (home_write or ops_write):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: sevadar.write",
        )
    # Home writers may manage the profile; placement writers act at the event centre.
    assert_centre_access(access, home_centre if home_write else ops_centre)
    return seva_service.create_seva_for_sevadar(db, sevadar_id, body, current_user.id)


class CertificateEvidenceRead(SQLModel):
    certificate_id: str
    file_id: str
    original_filename: Optional[str] = None
    size_bytes: Optional[int] = None


@router.post(
    "/{sevadar_id}/certificates/{certificate_id}/evidence",
    response_model=CertificateEvidenceRead,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def upload_certificate_evidence(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    certificate_id: str,
    file: UploadFile = File(...),
) -> CertificateEvidenceRead:
    """Upload or replace a protected certificate scan (Plan 09b Package 2)."""
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    cert = db.get(SevadarCertificate, certificate_id)
    if cert is None or cert.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found")

    type_row = db.execute(
        text("SELECT name FROM certificate_type WHERE id = :id"),
        {"id": cert.certificate_type_id},
    ).first()
    if type_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certificate type not found"
        )

    raw = file.file.read()
    stored = ingest_document(
        db,
        entity_type="sevadar",
        entity_id=sevadar_id,
        document_type="certificate",
        raw=raw,
        original_filename=file.filename,
        created_by=current_user.id,
    )
    old_file_id = cert.file_id
    replaced = bool(old_file_id)
    cert.file_id = stored.id
    cert.updated_by = current_user.id
    db.add(cert)
    audit_service.record_registered(
        db,
        action=(
            "sevadar.certificate_evidence_replace"
            if replaced
            else "sevadar.certificate_evidence_upload"
        ),
        entity_type="sevadar_certificate",
        entity_id=cert.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="file_id",
        old_value=old_file_id,
        new_value=stored.id,
    )
    db.commit()
    db.refresh(cert)
    if old_file_id and old_file_id != stored.id:
        soft_delete_file(db, old_file_id, current_user.id)

    return CertificateEvidenceRead(
        certificate_id=cert.id,
        file_id=stored.id,
        original_filename=stored.original_filename,
        size_bytes=stored.size_bytes,
    )


@router.delete(
    "/{sevadar_id}/certificates/{certificate_id}/evidence",
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def delete_certificate_evidence(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    certificate_id: str,
) -> dict:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    cert = db.get(SevadarCertificate, certificate_id)
    if cert is None or cert.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found")
    if not cert.file_id:
        return {"deleted": False}

    old_file_id = cert.file_id
    cert.file_id = None
    cert.updated_by = current_user.id
    db.add(cert)
    audit_service.record_registered(
        db,
        action="sevadar.certificate_evidence_delete",
        entity_type="sevadar_certificate",
        entity_id=cert.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="file_id",
        old_value=old_file_id,
        new_value=None,
    )
    db.commit()
    soft_delete_file(db, old_file_id, current_user.id)
    return {"deleted": True}


@router.post(
    "/{sevadar_id}/certificates/{certificate_id}/waive",
    response_model=CertificateWaiverRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def waive_certificate_requirement(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    certificate_id: str,
    body: CertificateWaiverCreate,
) -> CertificateWaiverRead:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_permission(access, "sevadar.write", centre_id)
    certificate = db.get(SevadarCertificate, certificate_id)
    if certificate is None or certificate.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found")
    certificate_type = db.get(CertificateType, certificate.certificate_type_id)
    if certificate_type is None or certificate_type.centre_id != centre_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certificate type not found"
        )
    note = body.waiver_note.strip()
    if not note:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="waiver_note is required",
        )
    waived_at = utc_now()
    certificate.waived_at = waived_at
    certificate.waiver_note = note
    certificate.review_status = CertificateReviewStatus.SIGHTED
    certificate.updated_by = current_user.id
    db.add(certificate)
    audit_service.record_registered(
        db,
        action="sevadar.certificate_waive",
        entity_type="sevadar_certificate",
        entity_id=certificate.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="waived_at",
        old_value=None,
        new_value=waived_at,
        reason=note,
    )
    db.commit()
    return CertificateWaiverRead(
        certificate_id=certificate.id,
        waived_at=waived_at,
        waiver_note=note,
    )


def _load_certificate_for_write(
    db: SessionDep, access: CurrentAccess, sevadar_id: str, certificate_id: str
) -> tuple[SevadarCertificate, str]:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_permission(access, "sevadar.write", centre_id)
    certificate = db.get(SevadarCertificate, certificate_id)
    if certificate is None or certificate.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found")
    certificate_type = db.get(CertificateType, certificate.certificate_type_id)
    if certificate_type is None or certificate_type.centre_id != centre_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certificate type not found"
        )
    return certificate, centre_id


@router.post(
    "/{sevadar_id}/certificates/{certificate_id}/verify",
    response_model=CertificateVerificationRead,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def verify_sevadar_certificate(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    certificate_id: str,
) -> CertificateVerificationRead:
    """Mark a certificate as manually verified — a human has checked the
    physical/scanned copy against the record. Independent of the expiry/
    waiver and check-in rule evaluation."""
    certificate, centre_id = _load_certificate_for_write(db, access, sevadar_id, certificate_id)
    if certificate.manually_verified:
        return CertificateVerificationRead(
            certificate_id=certificate.id,
            manually_verified=True,
            manually_verified_at=certificate.manually_verified_at,
        )
    verified_at = utc_now()
    try:
        result = db.execute(
            update(SevadarCertificate)
            .where(
                SevadarCertificate.id == certificate.id,
                SevadarCertificate.manually_verified.is_(False),
            )
            .values(
                manually_verified=True,
                manually_verified_at=verified_at,
                manually_verified_by=current_user.id,
                updated_by=current_user.id,
            )
        )
    except OperationalError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Certificate verification is busy; retry",
        ) from exc
    if result.rowcount != 1:
        db.rollback()
        certificate, _ = _load_certificate_for_write(db, access, sevadar_id, certificate_id)
        return CertificateVerificationRead(
            certificate_id=certificate.id,
            manually_verified=certificate.manually_verified,
            manually_verified_at=certificate.manually_verified_at,
        )
    audit_service.record_registered(
        db,
        action="sevadar.certificate_verify",
        entity_type="sevadar_certificate",
        entity_id=certificate.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="manually_verified",
        old_value=False,
        new_value=True,
    )
    db.commit()
    return CertificateVerificationRead(
        certificate_id=certificate.id,
        manually_verified=True,
        manually_verified_at=verified_at,
    )


@router.delete(
    "/{sevadar_id}/certificates/{certificate_id}/verify",
    response_model=CertificateVerificationRead,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def unverify_sevadar_certificate(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    certificate_id: str,
) -> CertificateVerificationRead:
    """Clear manual verification, moving the certificate back to Not Verified."""
    certificate, centre_id = _load_certificate_for_write(db, access, sevadar_id, certificate_id)
    if not certificate.manually_verified:
        return CertificateVerificationRead(
            certificate_id=certificate.id,
            manually_verified=False,
            manually_verified_at=None,
        )
    try:
        result = db.execute(
            update(SevadarCertificate)
            .where(
                SevadarCertificate.id == certificate.id,
                SevadarCertificate.manually_verified.is_(True),
            )
            .values(
                manually_verified=False,
                manually_verified_at=None,
                manually_verified_by=None,
                updated_by=current_user.id,
            )
        )
    except OperationalError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Certificate verification is busy; retry",
        ) from exc
    if result.rowcount != 1:
        db.rollback()
        certificate, _ = _load_certificate_for_write(db, access, sevadar_id, certificate_id)
        return CertificateVerificationRead(
            certificate_id=certificate.id,
            manually_verified=certificate.manually_verified,
            manually_verified_at=certificate.manually_verified_at,
        )
    audit_service.record_registered(
        db,
        action="sevadar.certificate_unverify",
        entity_type="sevadar_certificate",
        entity_id=certificate.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="manually_verified",
        old_value=True,
        new_value=False,
    )
    db.commit()
    return CertificateVerificationRead(
        certificate_id=certificate.id,
        manually_verified=False,
        manually_verified_at=None,
    )


# ---------------------------------------------------------------------------
# Operational placements (Plan 07)
# ---------------------------------------------------------------------------


def _assert_placement_read_access(db: SessionDep, access: CurrentAccess, sevadar_id: str) -> str:
    """Allow read when actor can access home or any active placement centre."""
    home = _sevadar_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    if access.can_access_centre(home) and "sevadar.read" in access.permissions_for(home):
        return home
    rows = db.execute(
        text(
            "SELECT centre_id FROM sevadar_operational_placement "
            "WHERE sevadar_id = :sid AND status = 'ACTIVE'"
        ),
        {"sid": sevadar_id},
    ).all()
    for (centre_id,) in rows:
        if access.can_access_centre(centre_id) and "sevadar.read" in access.permissions_for(
            centre_id
        ):
            return home
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre access denied")


def _assert_national_placement_write(access: CurrentAccess) -> None:
    """Cross-centre operational placements are national-administrator actions."""
    if access.is_national and "sevadar.write" in access.national_permissions:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Cross-centre operational placements require national administrator access",
    )


def _can_end_operational_placement(
    access: CurrentAccess, *, home_centre_id: str, ops_centre_id: str
) -> bool:
    if access.is_national and "sevadar.write" in access.national_permissions:
        return True
    return "sevadar.write" in access.permissions_for(
        home_centre_id
    ) or "sevadar.write" in access.permissions_for(ops_centre_id)


@router.get(
    "/{sevadar_id}/placements/eligible-centres",
    response_model=list[PlacementCentreOption],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_eligible_placement_centres(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> list[PlacementCentreOption]:
    """Peer centres that may receive an operational placement for this sevadar."""
    home = _assert_placement_read_access(db, access, sevadar_id)
    _assert_national_placement_write(access)
    active = db.exec(
        select(Centre).where(Centre.is_active == True, Centre.id != home).order_by(Centre.name)  # noqa: E712
    ).all()
    return [PlacementCentreOption(id=c.id, name=c.name) for c in active]


@router.get(
    "/{sevadar_id}/placements",
    response_model=PlacementListResponse,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_sevadar_placements(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> PlacementListResponse:
    """List operational placements for a sevadar (newest first)."""
    if db.get(Sevadar, sevadar_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    _assert_placement_read_access(db, access, sevadar_id)
    return placement_service.list_placements(db, sevadar_id)


@router.post(
    "/{sevadar_id}/placements",
    response_model=PlacementRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def create_sevadar_placement(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: PlacementCreate,
) -> PlacementRecord:
    """Create an ACTIVE operational placement at a peer centre.

    Cross-centre guest placements are recorded by national administrators only.
    Centre-scoped admins may view placements and end them at home or the ops centre.
    """
    home = _sevadar_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, home)
    _assert_national_placement_write(access)
    return placement_service.create_placement(
        db, sevadar_id=sevadar_id, body=body, actor_id=current_user.id
    )


@router.post(
    "/{sevadar_id}/placements/{placement_id}/end",
    response_model=PlacementRecord,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def end_sevadar_placement(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    placement_id: str,
) -> PlacementRecord:
    """End an ACTIVE operational placement."""
    home = _sevadar_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    row = db.get(SevadarOperationalPlacement, placement_id)
    if row is None or row.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement not found")
    assert_centre_access(access, home)
    if not _can_end_operational_placement(access, home_centre_id=home, ops_centre_id=row.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Requires permission: sevadar.write at home, placement centre, or national scope"
            ),
        )
    return placement_service.end_placement(
        db, sevadar_id=sevadar_id, placement_id=placement_id, actor_id=current_user.id
    )


@router.post(
    "/{sevadar_id}/placements/{placement_id}/handoff",
    response_model=GuestHandoffExportResponse,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def export_placement_handoff(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    placement_id: str,
) -> GuestHandoffExportResponse:
    """Export a portable guest handoff packet for the ops centre deployment.

    When each centre runs a separate SIMS instance, the home centre records the
    placement here and transfers the returned packet (file or secure channel)
    to the ops centre administrator, who imports it locally.
    """
    from app.services import guest_handoff as guest_handoff_service

    _assert_placement_read_access(db, access, sevadar_id)
    _assert_national_placement_write(access)
    return guest_handoff_service.export_placement_handoff(
        db, sevadar_id=sevadar_id, placement_id=placement_id
    )
