"""Preflight, hard-delete and staged purge for people."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app.core.database import engine
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.duplicate_review import DuplicateReview
from app.models.family import FamilySangat
from app.models.file import File
from app.models.id_card import IdCard, LIVE_ID_CARD_STATUSES
from app.models.person_deletion import (
    DeletionBlocker,
    DeletionGroup,
    DeletionOperation,
    DeletionOperationStatus,
    DeletionType,
    PersonDeletionPreflight,
)
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaStatus
from app.models.sevadar import Sevadar
from app.models.waitlist import WaitlistEntry, WaitlistStatus
from app.services import audit_service
from app.services.duplicate_matching import effective_duplicate_threshold
from app.services.sangat_identity import find_duplicate_candidates
from app.storage import get_storage

CARD_ATTENDANCE_WINDOW_DAYS = 90
_ACTIVE_WAITLIST = {WaitlistStatus.WAITING, WaitlistStatus.CONTACTED, WaitlistStatus.ACCEPTED}


def _block(code: str, message: str, details: list[dict[str, Any]] | None = None) -> DeletionBlocker:
    return DeletionBlocker(code=code, message=message, details=details or [])


def _group(key: str, count: int, details: list[dict[str, Any]] | None = None) -> DeletionGroup:
    return DeletionGroup(key=key, count=count, details=details or [])


def _ids(db: Session, table: str, column: str, values: str | list[str]) -> list[str]:
    values = [values] if isinstance(values, str) else values
    if not values:
        return []
    marks = ",".join(f":v{i}" for i in range(len(values)))
    rows = db.execute(
        text(f"SELECT id FROM {table} WHERE {column} IN ({marks})"),
        {f"v{i}": value for i, value in enumerate(values)},
    )
    return [row[0] for row in rows]


def _count(db: Session, table: str, column: str, values: list[str]) -> int:
    if not values:
        return 0
    marks = ",".join(f":v{i}" for i in range(len(values)))
    return int(db.execute(text(f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({marks})"), {f"v{i}": v for i, v in enumerate(values)}).scalar_one())


def _subject_row(db: Session, subject_type: DeletionType, subject_id: str):
    return db.get(Sangat if subject_type is DeletionType.SANGAT else Sevadar, subject_id)


def _sevadar_ids(db: Session, subject_type: DeletionType, subject_id: str) -> list[str]:
    if subject_type is DeletionType.SEVADAR:
        return [subject_id]
    return _ids(db, "sevadar", "sangat_id", subject_id)


def _centre_id(db: Session, subject_type: DeletionType, subject_id: str) -> str | None:
    row = _subject_row(db, subject_type, subject_id)
    if row is None:
        return None
    if subject_type is DeletionType.SANGAT:
        return row.centre_id
    sangat = db.get(Sangat, row.sangat_id)
    return sangat.centre_id if sangat else None


def _duplicate_review(db: Session, subject_type: DeletionType, subject_id: str, centre_id: str) -> str | None:
    row = _subject_row(db, subject_type, subject_id)
    if row is None:
        return None
    if subject_type is DeletionType.SEVADAR:
        sangat = db.get(Sangat, row.sangat_id)
    else:
        sangat = row
    submitted = {
        "first_name": sangat.first_name,
        "last_name": sangat.last_name,
        "mobile": sangat.mobile,
        "email": row.email if subject_type is DeletionType.SEVADAR else None,
    }
    try:
        threshold = effective_duplicate_threshold(db, centre_id)
        candidates = find_duplicate_candidates(db, submitted, exclude_sangat_id=sangat.id)
    except (ValueError, AttributeError):
        return None
    high = [candidate for candidate in candidates if candidate.score >= threshold and candidate.centre_id != centre_id]
    if not high:
        return None
    review = DuplicateReview(
        centre_id=centre_id,
        candidate_ids=[candidate.candidate_id for candidate in high],
        candidate_scores={candidate.candidate_id: candidate.score for candidate in high},
        score=max(candidate.score for candidate in high),
        action="PERSON_DELETE_REVIEW_REQUIRED",
        field_decisions={},
        linked_sangat_id=sangat.id,
    )
    db.add(review)
    db.flush()
    return review.id


def preflight_person_deletion(
    db: Session,
    subject_type: DeletionType | str,
    subject_id: str,
    actor_id: str,
    *,
    physical_card_returned: bool | None = None,
) -> PersonDeletionPreflight:
    subject_type = DeletionType(subject_type)
    centre_id = _centre_id(db, subject_type, subject_id)
    preflight = PersonDeletionPreflight(
        subject_type=subject_type,
        subject_id=subject_id,
        centre_id=centre_id,
    )
    if centre_id is None:
        preflight.blockers.append(_block("NOT_FOUND", "Person not found."))
        return preflight

    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    sangat_ids = [subject_id] if subject_type is DeletionType.SANGAT else [db.get(Sevadar, subject_id).sangat_id]
    files = db.exec(select(File).where(File.entity_id.in_(sevadar_ids + sangat_ids))).all()
    if subject_type is DeletionType.SANGAT:
        family_links = db.exec(select(FamilySangat).where(FamilySangat.sangat_id == subject_id)).all()
        family_ids = [link.family_id for link in family_links]
        files += db.exec(select(File).where(File.entity_id.in_(family_ids))).all() if family_ids else []
    else:
        family_ids = []
    preflight.groups.extend(
        [
            _group("files", len(files), [{"document_type": f.document_type, "size_bytes": f.size_bytes} for f in files]),
            _group("emergency_contacts", _count(db, "emergency_contact", "sevadar_id", sevadar_ids)),
            _group("certificates", _count(db, "sevadar_certificate", "sevadar_id", sevadar_ids)),
            _group("languages", _count(db, "sevadar_language", "sevadar_id", sevadar_ids)),
            _group("id_cards", _count(db, "id_card", "sevadar_id", sevadar_ids)),
            _group("attendance", _count(db, "sevadar_attendance", "sevadar_id", sevadar_ids)),
            _group("audit_rows", _count(db, "audit_log", "entity_id", sevadar_ids + sangat_ids)),
            _group("waitlist", _count(db, "waitlist_entry", "sangat_id", sangat_ids)),
            _group("family_membership", _count(db, "family_sangat", "sangat_id", sangat_ids)),
            _group("seva_resources", _count(db, "seva", "sevadar_id", sevadar_ids)),
        ]
    )

    active_seva = db.exec(select(Seva).where(Seva.sevadar_id.in_(sevadar_ids), Seva.status == SevaStatus.ACTIVE)).all() if sevadar_ids else []
    if active_seva:
        preflight.blockers.append(_block("ACTIVE_SEVA", "Active Seva must be ended before deletion.", [{"id": row.id} for row in active_seva]))
    if sevadar_ids:
        placement_rows = db.execute(text("SELECT id FROM sevadar_operational_placement WHERE sevadar_id IN (%s) AND status = 'ACTIVE'" % ",".join(f":p{i}" for i in range(len(sevadar_ids)))), {f"p{i}": value for i, value in enumerate(sevadar_ids)}).all()
        if placement_rows:
            preflight.blockers.append(_block("ACTIVE_PLACEMENT", "Active operational placement must be ended before deletion.", [{"id": row[0]} for row in placement_rows]))

    if subject_type is DeletionType.SEVADAR:
        sevadar = db.get(Sevadar, subject_id)
        if sevadar and sevadar.status.value == "Active":
            preflight.required_confirmations.append("ACTIVE_SEVADAR")
    if _count(db, "sevadar_attendance", "sevadar_id", sevadar_ids):
        preflight.required_confirmations.append("ATTENDANCE")
    qualifying_waitlist = db.exec(select(WaitlistEntry).where(WaitlistEntry.sangat_id.in_(sangat_ids), WaitlistEntry.status.in_(_ACTIVE_WAITLIST))).all() if sangat_ids else []
    if qualifying_waitlist:
        preflight.required_confirmations.append("WAITLIST")
    cards = db.exec(select(IdCard).where(IdCard.sevadar_id.in_(sevadar_ids))).all() if sevadar_ids else []
    live_cards = [card for card in cards if card.status in LIVE_ID_CARD_STATUSES]
    if live_cards:
        preflight.required_confirmations.append("ID_CARDS")
        if physical_card_returned is not True:
            preflight.blockers.append(_block("PHYSICAL_CARD_NOT_RETURNED", "Every physical ID card must be returned before deletion.", [{"id": card.id, "status": card.status.value} for card in live_cards]))
    cutoff = utc_now() - timedelta(days=CARD_ATTENDANCE_WINDOW_DAYS)
    recent_card_attendance = db.execute(text("SELECT id FROM sevadar_attendance WHERE sevadar_id IN (%s) AND card_reference IS NOT NULL AND recorded_at >= :cutoff" % ",".join(f":a{i}" for i in range(len(sevadar_ids)))), {**{f"a{i}": value for i, value in enumerate(sevadar_ids)}, "cutoff": cutoff}).all() if sevadar_ids else []
    if recent_card_attendance and physical_card_returned is not True:
        preflight.blockers.append(
            _block(
                "RECENT_CARD_ATTENDANCE",
                f"Card attendance in the last {CARD_ATTENDANCE_WINDOW_DAYS} days must be resolved.",
                [{"id": row[0]} for row in recent_card_attendance],
            )
        )
    review_id = _duplicate_review(db, subject_type, subject_id, centre_id)
    if review_id:
        preflight.review_request_id = review_id
        preflight.blockers.append(_block("CROSS_CENTRE_DUPLICATE", "National Admin review is required for a cross-centre duplicate."))
    return preflight


def _file_pairs(db: Session, subject_type: DeletionType, subject_id: str) -> list[tuple[str, str]]:
    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    sangat_ids = [subject_id] if subject_type is DeletionType.SANGAT else []
    entity_ids = sevadar_ids + sangat_ids
    if subject_type is DeletionType.SANGAT:
        family_ids = [row.family_id for row in db.exec(select(FamilySangat).where(FamilySangat.sangat_id == subject_id)).all()]
        entity_ids += family_ids
    if not entity_ids:
        return []
    files = db.exec(select(File).where(File.entity_id.in_(entity_ids))).all()
    pairs: list[tuple[str, str]] = []
    for file in files:
        if file.deleted_at is None:
            pairs.append((file.storage_key, file.storage_key))
    return pairs


def stage_person_files(db: Session, subject_type: DeletionType | str, subject_id: str, operation_id: str) -> None:
    subject_type = DeletionType(subject_type)
    operation = db.get(DeletionOperation, operation_id)
    if operation is None:
        operation = DeletionOperation(id=operation_id, status=DeletionOperationStatus.STAGED, deletion_type=subject_type, centre_id=_centre_id(db, subject_type, subject_id), staged_keys=[])
        db.add(operation)
        db.flush()
    storage = get_storage()
    moved: list[str] = []
    try:
        for original_key, _ in _file_pairs(db, subject_type, subject_id):
            destination_key = f"__deletion_staging/{operation_id}/{new_uuid()}"
            storage.move(original_key, destination_key)
            moved.append(f"{original_key}|{destination_key}")
        operation.staged_keys = moved
        operation.status = DeletionOperationStatus.STAGED
        operation.updated_at = utc_now()
        db.flush()
    except Exception:
        for pair in reversed(moved):
            original_key, destination_key = pair.split("|", 1)
            try:
                storage.move(destination_key, original_key)
            except Exception:
                pass
        db.rollback()
        raise


def _delete_rows(db: Session, table: str, column: str, values: list[str]) -> None:
    if not values:
        return
    available = {column["name"] for column in inspect(db.connection()).get_columns(table)}
    if column not in available:
        return
    marks = ",".join(f":v{i}" for i in range(len(values)))
    db.execute(text(f"DELETE FROM {table} WHERE {column} IN ({marks})"), {f"v{i}": value for i, value in enumerate(values)})


def commit_person_deletion(db: Session, preflight: PersonDeletionPreflight, operation_id: str) -> None:
    if preflight.blockers:
        raise ValueError("person deletion is blocked")
    operation = db.get(DeletionOperation, operation_id)
    if operation is None:
        raise ValueError("deletion operation was not staged")
    subject_type = DeletionType(preflight.subject_type)
    sevadar_ids = _sevadar_ids(db, subject_type, preflight.subject_id)
    sangat_ids = [preflight.subject_id] if subject_type is DeletionType.SANGAT else [db.get(Sevadar, preflight.subject_id).sangat_id]
    family_ids = [row.family_id for row in db.exec(select(FamilySangat).where(FamilySangat.sangat_id.in_(sangat_ids))).all()] if sangat_ids else []
    # Break card self-references and remove every linked operational row first.
    card_ids = _ids(db, "id_card", "sevadar_id", sevadar_ids)
    if sevadar_ids:
        marks = ",".join(f":s{i}" for i in range(len(sevadar_ids)))
        db.execute(
            text(f"UPDATE id_card SET replaced_by_id = NULL, replaces_id = NULL WHERE sevadar_id IN ({marks})"),
            {f"s{i}": value for i, value in enumerate(sevadar_ids)},
        )
    _delete_rows(db, "audit_log", "entity_id", card_ids)
    _delete_rows(db, "id_card_event", "id_card_id", card_ids)
    _delete_rows(db, "id_card_batch_item", "card_id", card_ids)
    _delete_rows(db, "id_card_batch_item", "sevadar_id", sevadar_ids)
    _delete_rows(db, "id_card", "sevadar_id", sevadar_ids)
    linked_tables = (
        ("seva", "sevadar_id"),
        ("sevadar_attendance", "sevadar_id"),
        ("sevadar_operational_placement", "sevadar_id"),
        ("sevadar_language", "sevadar_id"),
        ("sevadar_certificate", "sevadar_id"),
        ("sevadar_document", "sevadar_id"),
        ("emergency_contact", "sevadar_id"),
        ("qr_credential", "sevadar_id"),
    )
    for table, column in linked_tables:
        linked_ids = _ids(db, table, column, sevadar_ids)
        _delete_rows(db, "audit_log", "entity_id", linked_ids)
        _delete_rows(db, table, column, sevadar_ids)
    hosted_ids = _ids(db, "hosted_guest_profile", "local_sevadar_id", sevadar_ids)
    hosted_ids += _ids(db, "hosted_guest_profile", "home_sevadar_id", sevadar_ids)
    _delete_rows(db, "audit_log", "entity_id", hosted_ids)
    _delete_rows(db, "hosted_guest_profile", "local_sevadar_id", sevadar_ids)
    _delete_rows(db, "hosted_guest_profile", "home_sevadar_id", sevadar_ids)
    temporary_ids = _ids(db, "temporary_attendance_subject", "linked_sevadar_id", sevadar_ids)
    _delete_rows(db, "audit_log", "entity_id", temporary_ids)
    _delete_rows(db, "temporary_card_assignment", "temporary_subject_id", temporary_ids)
    _delete_rows(db, "temporary_subject_attendance", "temporary_subject_id", temporary_ids)
    _delete_rows(db, "temporary_attendance_subject", "linked_sevadar_id", sevadar_ids)
    person_ids = sevadar_ids + sangat_ids
    alias_ids = _ids(db, "external_identifier_alias", "entity_uuid", person_ids)
    _delete_rows(db, "audit_log", "entity_id", alias_ids)
    _delete_rows(db, "external_identifier_alias", "entity_uuid", person_ids)
    if subject_type is DeletionType.SANGAT:
        rotation_ids = _ids(db, "rotation_proposal", "sangat_id", sangat_ids)
        _delete_rows(db, "audit_log", "entity_id", rotation_ids)
        _delete_rows(db, "rotation_lead_feedback", "sangat_id", sangat_ids)
        _delete_rows(db, "rotation_proposal", "sangat_id", sangat_ids)
        waitlist_ids = _ids(db, "waitlist_entry", "sangat_id", preflight.subject_id)
        duplicate_ids = _ids(db, "duplicate_review", "linked_sangat_id", [preflight.subject_id])
        _delete_rows(db, "audit_log", "entity_id", waitlist_ids + duplicate_ids)
        _delete_rows(db, "waitlist_contact_attempt", "waitlist_entry_id", waitlist_ids)
        _delete_rows(db, "waitlist_seva_restriction", "waitlist_entry_id", waitlist_ids)
        _delete_rows(db, "waitlist_entry", "sangat_id", [preflight.subject_id])
        _delete_rows(db, "sangat_address", "sangat_id", [preflight.subject_id])
        _delete_rows(db, "family_sangat", "sangat_id", [preflight.subject_id])
        for family_id in family_ids:
            remaining = db.execute(
                text("SELECT COUNT(*) FROM family_sangat WHERE family_id = :id"), {"id": family_id}
            ).scalar_one()
            if remaining == 0:
                _delete_rows(db, "family", "id", [family_id])
        _delete_rows(db, "sangat", "id", [preflight.subject_id])
    _delete_rows(db, "audit_log", "entity_id", person_ids)
    if person_ids:
        candidate_marks = " OR ".join(
            f"candidate_ids LIKE :d{i}" for i in range(len(person_ids))
        )
        db.execute(
            text(f"DELETE FROM duplicate_review WHERE {candidate_marks}"),
            {f"d{i}": f"%{value}%" for i, value in enumerate(person_ids)},
        )
    _delete_rows(
        db,
        "file",
        "entity_id",
        sevadar_ids
        + (sangat_ids if subject_type is DeletionType.SANGAT else [])
        + (family_ids if subject_type is DeletionType.SANGAT else []),
    )
    _delete_rows(db, "sevadar", "id", sevadar_ids)
    operation.status = DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE
    operation.committed_at = utc_now()
    operation.updated_at = utc_now()
    operation.grouped_counts = preflight.counts
    if operation.actor_id:
        audit_service.record_registered(
            db,
            action="person.delete",
            entity_type="person_deletion",
            entity_id=operation.id,
            actor_id=operation.actor_id,
            centre_id=operation.centre_id,
            new_value=json.dumps(preflight.counts, sort_keys=True),
            reason=operation.reason_code,
        )
    db.commit()
def _operation_session() -> Session:
    return Session(engine)


def purge_staged_files(operation_id: str, db: Session | None = None) -> None:
    own_session = db is None
    session = db or _operation_session()
    try:
        operation = session.get(DeletionOperation, operation_id)
        if operation is None or operation.status not in {
            DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE,
            DeletionOperationStatus.PURGE_FAILED,
        }:
            raise ValueError("operation is not ready for purge")
        storage = get_storage()
        for pair in operation.staged_keys:
            _original, staged = pair.split("|", 1)
            storage.delete(staged)
        operation.status = DeletionOperationStatus.COMPLETE
        operation.completed_at = utc_now()
        operation.updated_at = utc_now()
        operation.last_error = None
        session.add(operation)
        session.commit()
    except Exception as exc:
        session.rollback()
        operation = session.get(DeletionOperation, operation_id)
        if operation is not None and operation.status in {
            DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE,
            DeletionOperationStatus.PURGE_FAILED,
        }:
            operation.status = DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE
            operation.last_error = str(exc)[:500]
            operation.updated_at = utc_now()
            session.add(operation)
            session.commit()
        raise
    finally:
        if own_session:
            session.close()


def retry_person_deletion_purge(operation_id: str, actor_id: str, db: Session | None = None) -> None:
    own_session = db is None
    session = db or _operation_session()
    try:
        operation = session.get(DeletionOperation, operation_id)
        if operation is None:
            raise ValueError("deletion operation not found")
        if operation.actor_id and operation.actor_id != actor_id:
            raise PermissionError("actor cannot retry this deletion")
        if operation.status not in {DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE, DeletionOperationStatus.PURGE_FAILED}:
            raise ValueError("only a committed pending purge can be retried")
    finally:
        if own_session:
            session.close()
    purge_staged_files(operation_id, db)
