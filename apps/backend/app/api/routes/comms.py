"""Comms Management audience, list entry and preview API."""

import json
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError, field_validator
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, col, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_permission,
    require_permission,
)
from app.core.time import centre_today, utc_now
from app.models.comms import (
    DEFAULT_DAY_RULES,
    MAX_IGNORED_AREAS,
    CommsAudience,
    CommsAudienceCreate,
    CommsAudienceFields,
    CommsAudienceRead,
    CommsAudienceUpdate,
    CommsListEntry,
    CommsListEntryCreate,
    CommsListEntryRead,
    DayRule,
    ListKind,
    TargetKind,
)
from app.models.sangat import Sangat
from app.models.seva_area import SevaArea
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services.auth import EffectiveAccess
from app.services.catalogue_scope import resolve_catalogue_centre
from app.services.comms_phone import PhoneKind, normalise_phone
from app.services.comms_selection import (
    AttendanceWindowError,
    SelectionResult,
    evaluate_audience,
)

router = APIRouter(prefix="/comms", tags=["comms"])

MAX_AUDIENCES = 500
MAX_ENTRIES_PER_AUDIENCE = 2000
MAX_AREA_DEPTH = 32
EARLIEST_AS_OF = date(2000, 1, 1)
MAX_AS_OF_DAYS_AHEAD = 366
ATTENDANCE_REGISTER_NAME = "attendance register"

STALE_REVISION = "This audience was changed by someone else. Reload and try again."
DUPLICATE_AUDIENCE = "An audience with this name already exists for this centre."
DUPLICATE_ENTRY = "This target is already on this list."
ON_OTHER_LIST = "This target is already on the other list. Remove it there first."
ENTRY_LIMIT = "This audience already has the maximum number of list entries."
SEVADAR_NOT_FOUND = "Sevadar not found."

_PHONE_PROBLEMS = {
    PhoneKind.MISSING: "Enter a mobile number.",
    PhoneKind.INVALID: "That is not a valid phone number.",
    PhoneKind.AU_LANDLINE: "That is an Australian landline. Use a mobile number.",
    PhoneKind.DUMMY: "That is a dummy number. Use a real mobile number.",
}

_EDITABLE_FIELDS = frozenset(CommsAudienceFields.model_fields)


class CommsPreviewRequest(SQLModel):
    as_of: date | None = None

    @field_validator("as_of")
    @classmethod
    def _as_of_in_range(cls, value: date | None) -> date | None:
        if value is None:
            return value
        latest = utc_now().date() + timedelta(days=MAX_AS_OF_DAYS_AHEAD)
        if not EARLIEST_AS_OF <= value <= latest:
            raise ValueError(
                f"as_of must be between {EARLIEST_AS_OF.isoformat()} and {latest.isoformat()}"
            )
        return value


class CommsPreviewStep(SQLModel):
    label: str
    count: int


class CommsPreviewNumber(SQLModel):
    order: int
    e164: str
    card_number: int | None
    name: str | None
    source: str


class CommsPreviewOutcome(SQLModel):
    card_number: int | None
    name: str
    kept: bool
    reason: str


class CommsPreviewActionNeeded(SQLModel):
    card_number: int | None
    name: str | None
    kind: str


class CommsPreviewUntimed(SQLModel):
    attendance_id: str
    card_number: int | None
    name: str
    business_day: date | None


class CommsPreviewRead(SQLModel):
    as_of: date
    step_counts: list[CommsPreviewStep]
    numbers: list[CommsPreviewNumber]
    outcomes: list[CommsPreviewOutcome]
    action_needed: list[CommsPreviewActionNeeded]
    untimed_attendance: list[CommsPreviewUntimed]
    untimed_total: int


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _audience_or_404(db: SessionDep, audience_id: str) -> CommsAudience:
    audience = db.get(CommsAudience, audience_id)
    if audience is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audience not found")
    return audience


def _flush_or_conflict(db: SessionDep, detail: str) -> None:
    # Flush before the audit write: the audit lookups autoflush, which would
    # otherwise raise the unique-constraint error from inside the audit call.
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _conflict(detail) from exc


# ---------------------------------------------------------------------------
# Area validation
# ---------------------------------------------------------------------------


def _area_or_422(db: SessionDep, area_id: str, catalogue_id: str, label: str) -> SevaArea:
    area = db.get(SevaArea, area_id)
    if area is None or area.parent_centre_id != catalogue_id:
        raise _unprocessable(f"The {label} area is not in this centre's seva area catalogue.")
    if not area.is_active:
        raise _unprocessable(f"The {label} area is not active.")
    return area


def _is_within(db: SessionDep, area: SevaArea, ancestor_id: str) -> bool:
    seen: set[str] = set()
    current: SevaArea | None = area
    while current is not None and current.id not in seen and len(seen) < MAX_AREA_DEPTH:
        if current.id == ancestor_id:
            return True
        seen.add(current.id)
        current = db.get(SevaArea, current.parent_id) if current.parent_id else None
    return False


def _validate_areas(db: SessionDep, centre_id: str, category_id: str, team_id: str) -> str:
    """Return the audience centre's catalogue id once both areas pass every check."""
    catalogue_id = resolve_catalogue_centre(db, centre_id)
    category = _area_or_422(db, category_id, catalogue_id, "category")
    team = _area_or_422(db, team_id, catalogue_id, "team")
    if not _is_within(db, team, category.id):
        raise _unprocessable("The team area must be the category area or sit inside it.")
    return catalogue_id


def _resolve_ignored_areas(
    db: SessionDep, catalogue_id: str, requested: list[str] | None
) -> list[str]:
    if requested is None:
        register_ids = db.exec(
            select(SevaArea.id)
            .where(
                SevaArea.parent_centre_id == catalogue_id,
                col(SevaArea.is_active).is_(True),
                func.lower(SevaArea.name) == ATTENDANCE_REGISTER_NAME,
            )
            .order_by(SevaArea.id)
            .limit(MAX_IGNORED_AREAS)
        ).all()
        return list(register_ids)
    wanted = list(dict.fromkeys(requested))
    if not wanted:
        return []
    found = db.exec(
        select(SevaArea.id).where(
            SevaArea.parent_centre_id == catalogue_id, col(SevaArea.id).in_(wanted)
        )
    ).all()
    if len(set(found)) != len(wanted):
        raise _unprocessable("An ignored area is not in this centre's seva area catalogue.")
    return wanted


# ---------------------------------------------------------------------------
# Audiences
# ---------------------------------------------------------------------------


def _audience_values(
    body: CommsAudienceFields, day_rules: list[DayRule], ignored: list[str]
) -> dict[str, Any]:
    """Column values for the editable fields, with lists stored as JSON text."""
    return {
        "name": body.name,
        "purpose": body.purpose,
        "category_area_id": body.category_area_id,
        "team_area_id": body.team_area_id,
        "membership_mode": body.membership_mode.value,
        "sevadar_statuses_json": json.dumps([item.value for item in body.sevadar_statuses]),
        "member_statuses_json": json.dumps([item.value for item in body.member_statuses]),
        "attendance_enabled": body.attendance_enabled,
        "attendance_threshold": body.attendance_threshold,
        "attendance_window_months": body.attendance_window_months,
        "day_rules_json": json.dumps([rule.model_dump(mode="json") for rule in day_rules]),
        "ignored_area_ids_json": json.dumps(ignored),
        "group_size": body.group_size,
    }


def _resolved_values(db: SessionDep, centre_id: str, body: CommsAudienceFields) -> dict[str, Any]:
    catalogue_id = _validate_areas(db, centre_id, body.category_area_id, body.team_area_id)
    ignored = _resolve_ignored_areas(db, catalogue_id, body.ignored_area_ids)
    day_rules = DEFAULT_DAY_RULES if body.day_rules is None else body.day_rules
    return _audience_values(body, day_rules, ignored)


def _merged_fields(audience: CommsAudience, body: CommsAudienceUpdate) -> CommsAudienceFields:
    """Overlay the sent fields on the stored audience and check the result as create does."""
    stored = CommsAudienceRead.from_audience(audience).model_dump(include=set(_EDITABLE_FIELDS))
    sent = body.model_dump(include=set(_EDITABLE_FIELDS), exclude_unset=True)
    # A null day_rules or ignored_area_ids keeps the stored list, as omitting it does.
    changes = {name: value for name, value in sent.items() if value is not None}
    try:
        return CommsAudienceFields.model_validate({**stored, **changes})
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False)) from exc


def _audit_snapshot(audience: CommsAudience) -> dict[str, Any]:
    read = CommsAudienceRead.from_audience(audience)
    return read.model_dump(mode="json", include=set(_EDITABLE_FIELDS))


@router.get(
    "/audiences",
    response_model=list[CommsAudienceRead],
    dependencies=[Depends(require_permission("comms.read"))],
)
def list_audiences(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None, max_length=36),
) -> list[CommsAudienceRead]:
    scoped = allowed_centre_ids_for_permission(access, "comms.read", centre_id)
    stmt = select(CommsAudience).order_by(CommsAudience.name, CommsAudience.id).limit(MAX_AUDIENCES)
    if scoped is not None:
        stmt = stmt.where(col(CommsAudience.centre_id).in_(scoped))
    return [CommsAudienceRead.from_audience(row) for row in db.exec(stmt).all()]


@router.post(
    "/audiences",
    response_model=CommsAudienceRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("comms.write"))],
)
def create_audience(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: CommsAudienceCreate,
) -> CommsAudienceRead:
    assert_centre_permission(access, "comms.write", body.centre_id)
    values = _resolved_values(db, body.centre_id, body)
    audience = CommsAudience(
        centre_id=body.centre_id,
        created_by=current_user.id,
        updated_by=current_user.id,
        **values,
    )
    db.add(audience)
    _flush_or_conflict(db, DUPLICATE_AUDIENCE)
    audit_service.record_registered(
        db,
        action="comms.audience.create",
        entity_type="comms_audience",
        entity_id=audience.id,
        actor_id=current_user.id,
        centre_id=audience.centre_id,
        field="name",
        old_value=None,
        new_value=audience.name,
    )
    db.commit()
    db.refresh(audience)
    return CommsAudienceRead.from_audience(audience)


@router.get(
    "/audiences/{audience_id}",
    response_model=CommsAudienceRead,
    dependencies=[Depends(require_permission("comms.read"))],
)
def get_audience(*, db: SessionDep, access: CurrentAccess, audience_id: str) -> CommsAudienceRead:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.read", audience.centre_id)
    return CommsAudienceRead.from_audience(audience)


def _claim_revision(db: SessionDep, audience_id: str, expected: int, actor_id: str) -> None:
    """Bump the revision only if nobody else has, so two saves cannot both win."""
    claimed = db.execute(
        update(CommsAudience)
        .where(col(CommsAudience.id) == audience_id, col(CommsAudience.revision) == expected)
        .values(revision=expected + 1, updated_by=actor_id, updated_at=utc_now())
    )
    if claimed.rowcount != 1:
        raise _conflict(STALE_REVISION)


@router.put(
    "/audiences/{audience_id}",
    response_model=CommsAudienceRead,
    dependencies=[Depends(require_permission("comms.write"))],
)
def update_audience(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    audience_id: str,
    body: CommsAudienceUpdate,
) -> CommsAudienceRead:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.write", audience.centre_id)
    if body.expected_revision != audience.revision:
        raise _conflict(STALE_REVISION)
    values = _resolved_values(db, audience.centre_id, _merged_fields(audience, body))
    before = _audit_snapshot(audience)
    _claim_revision(db, audience.id, body.expected_revision, current_user.id)
    for column, value in values.items():
        setattr(audience, column, value)
    _flush_or_conflict(db, DUPLICATE_AUDIENCE)
    audit_service.record_field_changes(
        db,
        entity_type="comms_audience",
        entity_id=audience.id,
        actor_id=current_user.id,
        centre_id=audience.centre_id,
        before=before,
        after=_audit_snapshot(audience),
        action="comms.audience.update",
    )
    db.commit()
    db.refresh(audience)
    return CommsAudienceRead.from_audience(audience)


# ---------------------------------------------------------------------------
# List entries
# ---------------------------------------------------------------------------


def _entry_read(entry: CommsListEntry) -> CommsListEntryRead:
    return CommsListEntryRead(
        id=entry.id,
        audience_id=entry.audience_id,
        list_kind=ListKind(entry.list_kind),
        target_kind=TargetKind(entry.target_kind),
        phone_e164=entry.phone_e164,
        sevadar_id=entry.sevadar_id,
        reason=entry.reason,
        created_by=entry.created_by,
        created_at=entry.created_at,
    )


def _active_key(audience_id: str, list_kind: ListKind, target: str) -> str:
    return f"{audience_id}:{list_kind.value}:{target}"


def _entry_audit_value(entry: CommsListEntry) -> dict[str, str]:
    """Identify an entry without its phone number, which must never reach the audit log."""
    value = {
        "audience_id": entry.audience_id,
        "list_kind": entry.list_kind,
        "target_kind": entry.target_kind,
    }
    if entry.sevadar_id is not None:
        value["sevadar_id"] = entry.sevadar_id
    return value


def _assert_sevadar_visible(db: SessionDep, access: EffectiveAccess, sevadar_id: str) -> None:
    """Allow a sevadar entry only when the caller may read the sevadar's member centre.

    An inclusion bypasses the selection rules, not data access. A missing and a
    hidden sevadar get the same reply, so the reply does not reveal that an id exists.
    """
    centre_id = db.exec(
        select(Sangat.centre_id)
        .join(Sevadar, col(Sevadar.sangat_id) == col(Sangat.id))
        .where(Sevadar.id == sevadar_id)
    ).first()
    if centre_id is None:
        raise _unprocessable(SEVADAR_NOT_FOUND)
    try:
        assert_centre_permission(access, "sevadar.read", centre_id)
    except HTTPException as exc:
        raise _unprocessable(SEVADAR_NOT_FOUND) from exc


def _entry_target(
    db: SessionDep, access: EffectiveAccess, body: CommsListEntryCreate
) -> tuple[str | None, str | None]:
    """Return (phone_e164, sevadar_id) for the new entry, or raise 422."""
    if body.target_kind is TargetKind.SEVADAR:
        if body.sevadar_id is None:
            raise _unprocessable(SEVADAR_NOT_FOUND)
        _assert_sevadar_visible(db, access, body.sevadar_id)
        return None, body.sevadar_id
    phone = normalise_phone(body.phone)
    if not phone.exportable or phone.e164 is None:
        raise _unprocessable(_PHONE_PROBLEMS[phone.kind])
    return phone.e164, None


def _assert_target_free(db: SessionDep, audience_id: str, list_kind: ListKind, target: str) -> None:
    other = ListKind.INCLUDE if list_kind is ListKind.EXCLUDE else ListKind.EXCLUDE
    own_key = _active_key(audience_id, list_kind, target)
    other_key = _active_key(audience_id, other, target)
    taken = set(
        db.exec(
            select(CommsListEntry.active_key).where(
                col(CommsListEntry.active_key).in_([own_key, other_key])
            )
        ).all()
    )
    if own_key in taken:
        raise _conflict(DUPLICATE_ENTRY)
    if other_key in taken:
        raise _conflict(ON_OTHER_LIST)


def _assert_room_for_entry(db: SessionDep, audience_id: str) -> None:
    active = db.exec(
        select(func.count())
        .select_from(CommsListEntry)
        .where(
            CommsListEntry.audience_id == audience_id,
            col(CommsListEntry.removed_at).is_(None),
        )
    ).one()
    if active >= MAX_ENTRIES_PER_AUDIENCE:
        raise _conflict(ENTRY_LIMIT)


@router.get(
    "/audiences/{audience_id}/entries",
    response_model=list[CommsListEntryRead],
    dependencies=[Depends(require_permission("comms.read"))],
)
def list_entries(
    *,
    db: SessionDep,
    access: CurrentAccess,
    audience_id: str,
    list_kind: ListKind | None = Query(default=None),
) -> list[CommsListEntryRead]:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.read", audience.centre_id)
    stmt = (
        select(CommsListEntry)
        .where(CommsListEntry.audience_id == audience.id, col(CommsListEntry.removed_at).is_(None))
        .order_by(col(CommsListEntry.created_at), col(CommsListEntry.id))
        .limit(MAX_ENTRIES_PER_AUDIENCE)
    )
    if list_kind is not None:
        stmt = stmt.where(CommsListEntry.list_kind == list_kind.value)
    return [_entry_read(row) for row in db.exec(stmt).all()]


@router.post(
    "/audiences/{audience_id}/entries",
    response_model=CommsListEntryRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("comms.write"))],
)
def add_entry(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    audience_id: str,
    body: CommsListEntryCreate,
) -> CommsListEntryRead:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.write", audience.centre_id)
    phone_e164, sevadar_id = _entry_target(db, access, body)
    target = phone_e164 or sevadar_id or ""
    _assert_target_free(db, audience.id, body.list_kind, target)
    _assert_room_for_entry(db, audience.id)
    entry = CommsListEntry(
        audience_id=audience.id,
        list_kind=body.list_kind.value,
        target_kind=body.target_kind.value,
        phone_e164=phone_e164,
        sevadar_id=sevadar_id,
        reason=body.reason,
        active_key=_active_key(audience.id, body.list_kind, target),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(entry)
    _flush_or_conflict(db, DUPLICATE_ENTRY)
    audit_service.record_registered(
        db,
        action="comms.list_entry.add",
        entity_type="comms_list_entry",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=audience.centre_id,
        field="entry",
        old_value=None,
        new_value=_entry_audit_value(entry),
    )
    db.commit()
    db.refresh(entry)
    return _entry_read(entry)


@router.delete(
    "/audiences/{audience_id}/entries/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_permission("comms.write"))],
)
def remove_entry(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    audience_id: str,
    entry_id: str,
) -> None:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.write", audience.centre_id)
    entry = db.get(CommsListEntry, entry_id)
    if entry is None or entry.audience_id != audience.id or entry.removed_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="List entry not found")
    audit_value = _entry_audit_value(entry)
    entry.removed_at = utc_now()
    entry.removed_by = current_user.id
    entry.updated_by = current_user.id
    entry.active_key = None
    db.add(entry)
    audit_service.record_registered(
        db,
        action="comms.list_entry.remove",
        entity_type="comms_list_entry",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=audience.centre_id,
        field="entry",
        old_value=audit_value,
        new_value=None,
    )
    db.commit()


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def _outcome_sort_key(outcome: CommsPreviewOutcome) -> tuple[bool, int, str]:
    return (outcome.card_number is None, outcome.card_number or 0, outcome.name)


def _preview_read(as_of: date, result: SelectionResult) -> CommsPreviewRead:
    outcomes = [
        CommsPreviewOutcome(
            card_number=item.card_number, name=item.name, kept=item.kept, reason=item.reason
        )
        for item in result.outcomes
    ]
    return CommsPreviewRead(
        as_of=as_of,
        step_counts=[
            CommsPreviewStep(label=label, count=count) for label, count in result.step_counts
        ],
        numbers=[
            CommsPreviewNumber(
                order=order,
                e164=item.e164,
                card_number=item.card_number,
                name=item.name,
                source=item.source,
            )
            for order, item in enumerate(result.numbers, start=1)
        ],
        outcomes=sorted(outcomes, key=_outcome_sort_key),
        action_needed=[
            CommsPreviewActionNeeded(
                card_number=item.card_number, name=item.name, kind=item.kind.value
            )
            for item in result.action_needed
        ],
        untimed_attendance=[
            CommsPreviewUntimed(
                attendance_id=item.attendance_id,
                card_number=item.card_number,
                name=item.name,
                business_day=item.business_day,
            )
            for item in result.untimed_attendance
        ],
        untimed_total=result.untimed_total,
    )


@router.post(
    "/audiences/{audience_id}/preview",
    response_model=CommsPreviewRead,
    dependencies=[Depends(require_permission("comms.read"))],
)
def preview_audience(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    audience_id: str,
    body: CommsPreviewRequest,
) -> CommsPreviewRead:
    audience = _audience_or_404(db, audience_id)
    assert_centre_permission(access, "comms.read", audience.centre_id)
    # The selection service returns an empty cohort for a missing team area, so
    # a bad area must fail here rather than show an empty preview.
    _validate_areas(db, audience.centre_id, audience.category_area_id, audience.team_area_id)
    as_of = body.as_of or centre_today(db, audience.centre_id)
    try:
        result = evaluate_audience(db, audience, as_of=as_of)
    except AttendanceWindowError as exc:
        raise _unprocessable(str(exc)) from exc
    # The preview shows names and numbers; the audit row holds counts only.
    audit_service.record_registered(
        db,
        action="comms.preview",
        entity_type="comms_audience",
        entity_id=audience.id,
        actor_id=current_user.id,
        centre_id=audience.centre_id,
        field="preview_counts",
        old_value=None,
        new_value=f"numbers={len(result.numbers)}, action_needed={len(result.action_needed)}",
    )
    db.commit()
    return _preview_read(as_of, result)
