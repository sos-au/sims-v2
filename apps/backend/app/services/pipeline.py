"""Sangat waitlist and Sevadar Pipeline lifecycle rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.time import centre_today, utc_now_naive
from app.models.base import new_uuid
from app.models.id_card import IdCardEventSource
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import audit_service
from app.services.card_ids import assign_card_id_for_request
from app.services.card_messages import full_name, refusal
from app.services.display_time import database_today
from app.services.id_cards import create_initial_card
from app.services.identifiers import allocate_human_reference_for_request
from app.services.qr_credentials import issue_qr_credential


class PipelineError(ValueError):
    """Base error for an invalid Sangat-to-Pipeline transition."""


class BlockedSevadarError(PipelineError):
    """A blocked Sevadar cannot be converted to Pipeline."""


class MissingPipelineFieldsError(PipelineError):
    """A waitlist conversion does not contain its required two fields."""


PIPELINE_STATUS_VALUE = SevadarStatus.PIPELINE.value


def counts_as_sevadar(status: str | SevadarStatus | None) -> bool:
    """True when a linked sevadar row should appear as sevadar in sangat UI."""
    if status is None:
        return False
    normalised = status.value if isinstance(status, SevadarStatus) else status
    return normalised != PIPELINE_STATUS_VALUE


def effective_sevadar_status_sql(alias: str = "sv") -> str:
    """SQL predicate: sevadar row counts for sangat is_sevadar (excludes Pipeline)."""
    return f"{alias}.status != '{PIPELINE_STATUS_VALUE}'"


@dataclass(frozen=True)
class WaitlistResult:
    """Result of applying the default SATSANG waitlist checkbox."""

    on_waitlist: bool
    waitlist_entry_id: str | None
    sevadar: Sevadar | None
    outcome: str


def _pipeline_values(
    birth_year: int | None,
    occupation: str | None,
) -> tuple[int | None, str | None]:
    return (
        birth_year,
        occupation.strip() if isinstance(occupation, str) else occupation,
    )


def _require_pipeline_values(
    birth_year: int | None,
    occupation: str | None,
) -> tuple[int, str]:
    birth_year, occupation = _pipeline_values(birth_year, occupation)
    missing = []
    if birth_year is None:
        missing.append("birth_year")
    if not occupation:
        missing.append("current_occupation")
    if missing:
        raise MissingPipelineFieldsError(
            "Complete these waitlist fields before adding the person: " + ", ".join(missing)
        )
    assert birth_year is not None
    assert occupation
    return birth_year, occupation


def _active_seva_exists(db: Session, sevadar_id: str) -> bool:
    return (
        db.execute(
            text(
                "SELECT 1 FROM seva WHERE sevadar_id = :sid "
                "AND status = 'ACTIVE' AND deleted_at IS NULL LIMIT 1"
            ),
            {"sid": sevadar_id},
        ).first()
        is not None
    )


def _satsang_type_id(db: Session) -> str | None:
    row = db.execute(text("SELECT id FROM waitlist_type WHERE code = 'SATSANG' LIMIT 1")).first()
    return row[0] if row else None


def _next_position(db: Session, centre_id: str, waitlist_type_id: str) -> int:
    row = db.execute(
        text(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM waitlist_entry "
            "WHERE centre_id = :cid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"cid": centre_id, "tid": waitlist_type_id},
    ).first()
    return int(row[0]) if row else 1


def _activate_default_waitlist(
    db: Session,
    *,
    sangat_id: str,
    centre_id: str,
    actor_id: str,
    waitlist_type_id: str,
) -> str:
    existing = db.execute(
        text(
            "SELECT id, deleted_at, status FROM waitlist_entry "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid LIMIT 1"
        ),
        {"sid": sangat_id, "tid": waitlist_type_id},
    ).first()
    if existing is not None:
        # Removed on the waitlist screen (status only) or soft-deleted by the
        # tick-box: either way revive at the back of the queue.
        if existing[1] is not None or existing[2] == "REMOVED":
            db.execute(
                text(
                    "UPDATE waitlist_entry SET deleted_at = NULL, removed_at = NULL, "
                    "position = :position, status = 'WAITING', updated_by = :actor, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = :id"
                ),
                {
                    "id": existing[0],
                    "position": _next_position(db, centre_id, waitlist_type_id),
                    "actor": actor_id,
                },
            )
        return existing[0]

    entry_id = new_uuid()
    db.execute(
        text(
            "INSERT INTO waitlist_entry "
            "(id, sangat_id, waitlist_type_id, centre_id, position, status, "
            "original_waitlisted_at, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :sid, :tid, :cid, :position, 'WAITING', :today, "
            ":actor, CURRENT_TIMESTAMP, :actor, CURRENT_TIMESTAMP)"
        ),
        {
            "id": entry_id,
            "sid": sangat_id,
            "tid": waitlist_type_id,
            "cid": centre_id,
            "position": _next_position(db, centre_id, waitlist_type_id),
            "today": centre_today(db, centre_id),
            "actor": actor_id,
        },
    )
    audit_service.record_registered(
        db,
        action="waitlist.create",
        entity_type="waitlist_entry",
        entity_id=entry_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="sangat_id",
        old_value=None,
        new_value=sangat_id,
        reason="sangat_on_waitlist",
    )
    return entry_id


def _clear_default_waitlist(
    db: Session,
    *,
    sangat_id: str,
    actor_id: str,
    waitlist_type_id: str,
) -> str | None:
    now = utc_now_naive()
    active = db.execute(
        text(
            "SELECT id, centre_id FROM waitlist_entry "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"sid": sangat_id, "tid": waitlist_type_id},
    ).all()
    if not active:
        return None
    db.execute(
        text(
            "UPDATE waitlist_entry SET deleted_at = :now, removed_at = :now, "
            "status = 'REMOVED', updated_by = :actor, updated_at = :now "
            "WHERE sangat_id = :sid AND waitlist_type_id = :tid AND deleted_at IS NULL"
        ),
        {"now": now, "sid": sangat_id, "tid": waitlist_type_id, "actor": actor_id},
    )
    for entry_id, centre_id in active:
        audit_service.record_registered(
            db,
            action="waitlist.remove",
            entity_type="waitlist_entry",
            entity_id=entry_id,
            actor_id=actor_id,
            centre_id=centre_id,
            field="deleted_at",
            old_value=None,
            new_value=now,
            reason="sangat_off_waitlist",
        )
    return active[0][0]


def _issue_qr_code_for_request(
    db: Session, *, sevadar_id: str, centre_id: str, actor_id: str, name: str
) -> None:
    try:
        issue_qr_credential(db, sevadar_id=sevadar_id, centre_id=centre_id, actor_id=actor_id)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=refusal(
                "Add to seva waitlist",
                (
                    "another change was saved at the same moment while the QR code for "
                    f"{name} was being made"
                ),
                "Save again.",
            ),
        ) from exc


def create_pipeline_for_sangat(
    db: Session,
    sangat_id: str,
    centre_id: str,
    birth_year: int | None,
    occupation: str | None,
    actor_id: str,
) -> Sevadar:
    """Create or update the single linked Pipeline record for a Sangat person."""
    sangat = db.get(Sangat, sangat_id)
    if sangat is None or sangat.centre_id != centre_id:
        raise PipelineError("Sangat person does not belong to this centre.")
    birth_year, occupation = _require_pipeline_values(birth_year, occupation)
    sevadar = db.exec(select(Sevadar).where(Sevadar.sangat_id == sangat_id)).first()
    if sevadar is None:
        sevadar = Sevadar(
            sangat_id=sangat_id,
            status=SevadarStatus.PIPELINE,
            birth_year=birth_year,
            current_occupation=occupation,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(sevadar)
        db.flush()
        _issue_qr_code_for_request(
            db,
            sevadar_id=sevadar.id,
            centre_id=centre_id,
            actor_id=actor_id,
            name=full_name(sangat.first_name, sangat.last_name),
        )
        allocate_human_reference_for_request(
            db,
            entity_type="sevadar",
            entity_uuid=sevadar.id,
            centre_id=centre_id,
            writer_id=f"api:{actor_id}",
            created_by=actor_id,
        )
        assign_card_id_for_request(db, sevadar=sevadar)
        create_initial_card(
            db,
            sevadar=sevadar,
            centre_id=centre_id,
            actor_id=actor_id,
            source=IdCardEventSource.API,
        )
        return sevadar
    if sevadar.status is SevadarStatus.BLOCKED:
        raise BlockedSevadarError("Blocked Sevadar cannot be converted to Pipeline.")
    if not _active_seva_exists(db, sevadar.id):
        sevadar.status = SevadarStatus.PIPELINE
    sevadar.birth_year = birth_year
    sevadar.current_occupation = occupation
    sevadar.updated_by = actor_id
    db.add(sevadar)
    db.flush()
    return sevadar


def apply_waitlist_checkbox(
    db: Session,
    sangat_id: str,
    centre_id: str,
    on_waitlist: bool,
    pipeline_fields: dict[str, Any] | None,
    actor_id: str,
) -> WaitlistResult:
    """Apply only the default SATSANG waitlist and its Pipeline conversion."""
    type_id = _satsang_type_id(db)
    if type_id is None:
        raise PipelineError("The default SATSANG waitlist is not configured.")
    sangat = db.get(Sangat, sangat_id)
    if sangat is None or sangat.centre_id != centre_id:
        raise PipelineError("Sangat person does not belong to this centre.")
    fields = pipeline_fields or {}
    if not on_waitlist:
        entry_id = _clear_default_waitlist(
            db, sangat_id=sangat_id, actor_id=actor_id, waitlist_type_id=type_id
        )
        sevadar = db.exec(select(Sevadar).where(Sevadar.sangat_id == sangat_id)).first()
        return WaitlistResult(False, entry_id, sevadar, "Waitlist removed")
    sevadar = db.exec(select(Sevadar).where(Sevadar.sangat_id == sangat_id)).first()
    retained_active = sevadar is not None and _active_seva_exists(db, sevadar.id)
    if sevadar is not None and sevadar.status is SevadarStatus.BLOCKED:
        raise BlockedSevadarError("Blocked Sevadar cannot be converted.")
    if sevadar is None or not _active_seva_exists(db, sevadar.id):
        birth_year = fields.get("birth_year", sevadar.birth_year if sevadar else None)
        occupation = fields.get(
            "current_occupation",
            fields.get("occupation", sevadar.current_occupation if sevadar else None),
        )
        sevadar = create_pipeline_for_sangat(
            db,
            sangat_id,
            centre_id,
            birth_year,
            occupation,
            actor_id,
        )
    else:
        for field, value in (
            ("birth_year", fields.get("birth_year")),
            ("current_occupation", fields.get("current_occupation", fields.get("occupation"))),
        ):
            if value is not None:
                setattr(sevadar, field, value.strip() if isinstance(value, str) else value)
        sevadar.updated_by = actor_id
        db.add(sevadar)
        db.flush()
    entry_id = _activate_default_waitlist(
        db,
        sangat_id=sangat_id,
        centre_id=centre_id,
        actor_id=actor_id,
        waitlist_type_id=type_id,
    )
    outcome = (
        "Added to seva waitlist; existing Active status retained"
        if retained_active
        else "Added to seva waitlist as Pipeline"
    )
    return WaitlistResult(True, entry_id, sevadar, outcome)


# Fields required for a direct Active creation, a Pipeline conversion and a
# promotion to Active. Order is the order operators see on the form. Email and
# current occupation are optional (issue #361) and are deliberately absent.
APPLICATION_FIELD_LABELS: tuple[tuple[str, str], ...] = (
    ("s.centre_id", "Centre"),
    ("s.title", "Title"),
    ("s.gender", "Gender"),
    ("s.first_name", "First name"),
    ("s.last_name", "Family name"),
    ("s.mobile", "Mobile"),
    ("d.birth_year", "Birth year"),
)

GUARDIAN_CONTACT_LABEL = "Parent or guardian emergency contact"


def missing_application_fields(db: Session, sevadar_id: str) -> list[str]:
    """Return the labels of the fields an Active Sevadar still needs.

    An empty list means the application is complete. Callers surface the labels
    so an operator is told which field to fill rather than that something,
    somewhere, is incomplete.
    """
    columns = ", ".join(column for column, _ in APPLICATION_FIELD_LABELS)
    row = db.execute(
        text(
            f"SELECT {columns} FROM sevadar d JOIN sangat s ON s.id = d.sangat_id WHERE d.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        return ["Sevadar record"]

    missing = [
        label
        for value, (_, label) in zip(row, APPLICATION_FIELD_LABELS)
        if value is None or (isinstance(value, str) and not value.strip())
    ]

    birth_year = row[6]
    if not isinstance(birth_year, int):
        if "Birth year" not in missing:
            missing.append("Birth year")
        return missing

    if database_today(db).year - birth_year < 14:
        parent = db.execute(
            text(
                "SELECT 1 FROM emergency_contact WHERE sevadar_id = :sid "
                "AND relationship IN ('PARENT', 'GUARDIAN') "
                "AND name IS NOT NULL AND TRIM(name) <> '' "
                "AND phone IS NOT NULL AND TRIM(phone) <> '' LIMIT 1"
            ),
            {"sid": sevadar_id},
        ).first()
        if parent is None:
            missing.append(GUARDIAN_CONTACT_LABEL)
    return missing


def is_full_application_complete(db: Session, sevadar_id: str) -> bool:
    """Return whether all fields needed for an Active Sevadar are complete."""
    return not missing_application_fields(db, sevadar_id)


def promote_pipeline_if_complete(db: Session, sevadar_id: str, actor_id: str) -> bool:
    """Promote a complete Pipeline record after a later profile update."""
    sevadar = db.get(Sevadar, sevadar_id)
    if sevadar is None or sevadar.status is not SevadarStatus.PIPELINE:
        return False
    if not is_full_application_complete(db, sevadar_id):
        return False
    sevadar.status = SevadarStatus.ACTIVE
    sevadar.updated_by = actor_id
    db.add(sevadar)
    db.flush()
    return True
