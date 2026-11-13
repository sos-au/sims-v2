"""Preflight, hard-delete and staged purge for people."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Iterator

from sqlalchemy import inspect, text
from sqlalchemy.exc import NoSuchTableError
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.database import engine
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.duplicate_review import DuplicateReview
from app.models.family import FamilySangat
from app.models.file import File
from app.models.id_card import LIVE_ID_CARD_STATUSES, IdCard, IdCardBatchItem, IdCardStatus
from app.models.person_deletion import (
    DeletionBlocker,
    DeletionGroup,
    DeletionOperation,
    DeletionOperationStatus,
    DeletionType,
    PersonDeletionPreflight,
)
from app.models.role_enum import Role as RoleEnum
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaStatus
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import UserCentreRole
from app.models.waitlist import WaitlistStatus
from app.services import audit_service
from app.services.audit_append_only import audit_log_mutation_window
from app.services.auth import all_centres_reach
from app.services.duplicate_matching import effective_duplicate_threshold
from app.services.identifiers import current_human_references
from app.services.sangat_identity import (
    find_duplicate_candidates,
    score_candidate,
)
from app.storage import get_storage

CARD_ATTENDANCE_WINDOW_DAYS = 90
_ACTIVE_WAITLIST = {WaitlistStatus.WAITING, WaitlistStatus.CONTACTED, WaitlistStatus.ACCEPTED}
_RESOLVED_HANDOFF_ACTIONS = frozenset({"PERSON_DELETE_REVIEW_RESOLVED", "PERSON_DELETE_APPROVED"})
_PENDING_HANDOFF_ACTION = "PERSON_DELETE_REVIEW_REQUIRED"
_STAGING_PREFIX = "__deletion_staging"
_SAFE_STORAGE_ERROR = "physical storage operation failed"
_SAFE_RESTORE_ERROR = "staged file restoration failed"
_SAFE_PURGE_ERROR = "staged file purge failed"


class DuplicateSafetyError(RuntimeError):
    """Duplicate matching failed and deletion must fail closed."""


def _block(code: str, message: str, details: list[dict[str, Any]] | None = None) -> DeletionBlocker:
    return DeletionBlocker(code=code, message=message, details=details or [])


def _group(key: str, count: int, details: list[dict[str, Any]] | None = None) -> DeletionGroup:
    return DeletionGroup(key=key, count=count, details=details or [])


def _available_columns(db: Session, table: str) -> set[str]:
    try:
        return {column["name"] for column in inspect(db.connection()).get_columns(table)}
    except NoSuchTableError:
        return set()
    except Exception as exc:
        raise RuntimeError(f"Could not inspect deletion table: {table}") from exc


def _ids(db: Session, table: str, column: str, values: str | list[str]) -> list[str]:
    values = [values] if isinstance(values, str) else values
    if not values or column not in _available_columns(db, table):
        return []
    marks = ",".join(f":v{i}" for i in range(len(values)))
    rows = db.execute(
        text(f"SELECT id FROM {table} WHERE {column} IN ({marks})"),
        {f"v{i}": value for i, value in enumerate(values)},
    )
    return [row[0] for row in rows]


def _count(db: Session, table: str, column: str, values: list[str]) -> int:
    if not values or column not in _available_columns(db, table):
        return 0
    marks = ",".join(f":v{i}" for i in range(len(values)))
    return int(
        db.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({marks})"),
            {f"v{i}": value for i, value in enumerate(values)},
        ).scalar_one()
    )


def _details(
    db: Session,
    table: str,
    column: str,
    values: list[str],
    fields: tuple[str, ...] = ("id",),
) -> list[dict[str, Any]]:
    if not values or column not in _available_columns(db, table):
        return []
    available = _available_columns(db, table)
    selected = [field for field in fields if field in available]
    if "id" in available and "id" not in selected:
        selected.insert(0, "id")
    if not selected:
        return []
    marks = ",".join(f":v{i}" for i in range(len(values)))
    rows = db.execute(
        text(f"SELECT {', '.join(selected)} FROM {table} WHERE {column} IN ({marks})"),
        {f"v{i}": value for i, value in enumerate(values)},
    ).mappings()
    return [dict(row) for row in rows]


def _names(db: Session, table: str, column: str, ids: list[str]) -> dict[str, str]:
    if not ids or column not in _available_columns(db, table):
        return {}
    marks = ",".join(f":v{i}" for i in range(len(ids)))
    rows = db.execute(
        text(f"SELECT id, {column} FROM {table} WHERE id IN ({marks})"),
        {f"v{i}": value for i, value in enumerate(ids)},
    )
    return {row[0]: row[1] for row in rows}


def _labelled(
    rows: list[dict[str, Any]],
    field: str,
    label_key: str,
    lookup: Callable[[list[str]], dict[str, str]],
) -> list[dict[str, Any]]:
    """Swap a foreign-key UUID for its display label so operators never see raw IDs."""
    ids = sorted({row[field] for row in rows if row.get(field)})
    labels: dict[str, str] = lookup(ids) if ids else {}
    for row in rows:
        value = row.pop(field, None)
        row[label_key] = labels.get(value, "Unavailable") if value else None
    return rows


def _subject_row(db: Session, subject_type: DeletionType, subject_id: str):
    return db.get(Sangat if subject_type is DeletionType.SANGAT else Sevadar, subject_id)


def _sevadar_ids(db: Session, subject_type: DeletionType, subject_id: str) -> list[str]:
    if subject_type is DeletionType.SEVADAR:
        return [subject_id]
    return _ids(db, "sevadar", "sangat_id", subject_id)


def _sangat_id(db: Session, subject_type: DeletionType, subject_id: str) -> str | None:
    if subject_type is DeletionType.SANGAT:
        return subject_id
    row = db.get(Sevadar, subject_id)
    return row.sangat_id if row else None


def _centre_id(db: Session, subject_type: DeletionType, subject_id: str) -> str | None:
    row = _subject_row(db, subject_type, subject_id)
    if row is None:
        return None
    if subject_type is DeletionType.SANGAT:
        return row.centre_id
    sangat = db.get(Sangat, row.sangat_id)
    return sangat.centre_id if sangat else None


def _is_national_admin(db: Session, user_id: str | None) -> bool:
    if not user_id:
        return False
    placements = db.exec(select(UserCentreRole).where(UserCentreRole.user_id == user_id)).all()
    return any(
        placement.revoked_at is None
        and (role := db.get(RoleModel, placement.role_id)) is not None
        and role.is_national
        for placement in placements
    )


def _is_authorised_admin(db: Session, user_id: str, centre_id: str) -> bool:
    if _is_national_admin(db, user_id):
        return True
    placements = db.exec(select(UserCentreRole).where(UserCentreRole.user_id == user_id)).all()
    for placement in placements:
        if placement.revoked_at is not None:
            continue
        if placement.centre_id != centre_id and not placement.all_centres:
            continue
        role = db.get(RoleModel, placement.role_id)
        if role is None or role.name != RoleEnum.CENTRE_ADMIN.value:
            continue
        if placement.centre_id == centre_id or _all_centres_grant_reaches(
            db, placement, role, centre_id
        ):
            return True
    return False


def _all_centres_grant_reaches(
    db: Session, placement: UserCentreRole, role: RoleModel, centre_id: str
) -> bool:
    # The same reach get_effective_access gives an all-centres grant.
    now = utc_now()
    if not role.is_active or placement.valid_from > now:
        return False
    if placement.expires_at is not None and placement.expires_at <= now:
        return False
    return centre_id in all_centres_reach(db)


def _review_matches_subject(
    review: DuplicateReview,
    subject_type: DeletionType,
    subject_id: str,
    centre_id: str,
) -> bool:
    metadata = review.field_decisions or {}
    return (
        review.centre_id == centre_id
        and metadata.get("person_delete_subject_type") == subject_type.value
        and metadata.get("person_delete_subject_id") == subject_id
    )


def _resolved_handoff(
    db: Session,
    sangat_id: str,
    subject_type: DeletionType,
    subject_id: str,
    centre_id: str,
) -> DuplicateReview | None:
    reviews = db.exec(
        select(DuplicateReview).where(
            DuplicateReview.linked_sangat_id == sangat_id,
            DuplicateReview.action.in_(_RESOLVED_HANDOFF_ACTIONS),
        )
    ).all()
    return next(
        (
            review
            for review in reviews
            if _review_matches_subject(review, subject_type, subject_id, centre_id)
            and _is_national_admin(db, review.updated_by)
        ),
        None,
    )


def _duplicate_review(
    db: Session, subject_type: DeletionType, subject_id: str, centre_id: str
) -> DuplicateReview | None:
    row = _subject_row(db, subject_type, subject_id)
    if row is None:
        return None
    sangat = row if subject_type is DeletionType.SANGAT else db.get(Sangat, row.sangat_id)
    if sangat is None:
        return None
    resolved = _resolved_handoff(db, sangat.id, subject_type, subject_id, centre_id)
    if resolved is not None:
        return resolved
    pending_reviews = db.exec(
        select(DuplicateReview).where(
            DuplicateReview.linked_sangat_id == sangat.id,
            DuplicateReview.action == _PENDING_HANDOFF_ACTION,
        )
    ).all()
    pending = next(
        (
            review
            for review in pending_reviews
            if _review_matches_subject(review, subject_type, subject_id, centre_id)
        ),
        None,
    )
    if pending is not None:
        return pending
    submitted = {
        "first_name": sangat.first_name,
        "last_name": sangat.last_name,
        "mobile": sangat.mobile,
        "email": row.email if subject_type is DeletionType.SEVADAR else None,
    }
    try:
        threshold = effective_duplicate_threshold(db, centre_id)
        candidates = find_duplicate_candidates(db, submitted, exclude_sangat_id=sangat.id)
    except Exception as exc:
        raise DuplicateSafetyError("Duplicate matching could not be completed safely.") from exc
    high = []
    for candidate in candidates:
        if candidate.centre_id == centre_id:
            continue
        candidate_score = score_candidate(
            submitted,
            {
                "first_name": candidate.first_name,
                "last_name": candidate.last_name,
                "mobile": candidate.mobile,
                "email": candidate.email,
                "suburb": candidate.suburb,
                "emergency_contacts": list(candidate.emergency_contacts),
            },
        )
        if candidate_score.is_high and candidate_score.score >= threshold:
            high.append(candidate)
    if not high:
        return None
    review = DuplicateReview(
        centre_id=centre_id,
        candidate_ids=[candidate.candidate_id for candidate in high],
        candidate_scores={candidate.candidate_id: candidate.score for candidate in high},
        score=max(candidate.score for candidate in high),
        action=_PENDING_HANDOFF_ACTION,
        field_decisions={
            "person_delete_subject_type": subject_type.value,
            "person_delete_subject_id": subject_id,
        },
        linked_sangat_id=sangat.id,
    )
    db.add(review)
    db.commit()
    return review


def _family_scope(db: Session, sangat_ids: list[str]) -> tuple[list[str], list[str]]:
    links = (
        db.exec(select(FamilySangat).where(FamilySangat.sangat_id.in_(sangat_ids))).all()
        if sangat_ids
        else []
    )
    family_ids = sorted({link.family_id for link in links})
    empty: list[str] = []
    for family_id in family_ids:
        remaining = db.execute(
            text(
                "SELECT COUNT(*) FROM family_sangat "
                "WHERE family_id = :family_id AND sangat_id NOT IN "
                f"({','.join(f':s{i}' for i in range(len(sangat_ids)))})"
            ),
            {"family_id": family_id, **{f"s{i}": value for i, value in enumerate(sangat_ids)}},
        ).scalar_one()
        if remaining == 0:
            empty.append(family_id)
    return family_ids, empty


def _selected_files(db: Session, subject_type: DeletionType, subject_id: str) -> list[File]:
    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    sangat_ids = [subject_id] if subject_type is DeletionType.SANGAT else []
    entity_ids = sevadar_ids + sangat_ids
    if subject_type is DeletionType.SANGAT:
        _, empty_family_ids = _family_scope(db, sangat_ids)
        entity_ids += empty_family_ids
    if not entity_ids:
        return []
    return list(db.exec(select(File).where(File.entity_id.in_(entity_ids))).all())


@dataclass(frozen=True)
class _DeletionScope:
    sevadar_ids: list[str]
    deleting_sangat_ids: set[str]
    empty_family_ids: list[str]
    family_membership_ids: set[str]
    address_ids: set[str]
    card_ids: set[str]
    attendance_ids: set[str]
    waitlist_ids: set[str]
    rotation_ids: set[str]
    family_file_ids: set[str]
    selected_files: list[File]
    duplicate_reviews: list[DuplicateReview]
    delete_entity_ids: set[str]


def _deletion_scope(db: Session, subject_type: DeletionType, subject_id: str) -> _DeletionScope:
    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    sangat_id = _sangat_id(db, subject_type, subject_id)
    deleting_sangat_ids = (
        {sangat_id} if subject_type is DeletionType.SANGAT and sangat_id else set()
    )
    _, empty_family_ids = _family_scope(db, list(deleting_sangat_ids))
    family_membership_ids = set(_ids(db, "family_sangat", "sangat_id", list(deleting_sangat_ids)))
    address_ids = set(_ids(db, "sangat_address", "sangat_id", list(deleting_sangat_ids)))
    card_ids = set(_ids(db, "id_card", "sevadar_id", sevadar_ids))
    attendance_ids = set(_ids(db, "sevadar_attendance", "sevadar_id", sevadar_ids))
    waitlist_ids = set(_ids(db, "waitlist_entry", "sangat_id", list(deleting_sangat_ids)))
    rotation_ids = set(_ids(db, "rotation_proposal", "sangat_id", list(deleting_sangat_ids)))
    family_file_ids = set(_ids(db, "file", "entity_id", empty_family_ids))
    selected_files = _selected_files(db, subject_type, subject_id)
    delete_entity_ids: set[str] = (
        set(sevadar_ids)
        | deleting_sangat_ids
        | family_membership_ids
        | address_ids
        | card_ids
        | attendance_ids
        | waitlist_ids
        | rotation_ids
        | family_file_ids
        | {file.id for file in selected_files}
    )
    hosted_ids = set(
        _ids(db, "hosted_guest_profile", "local_sevadar_id", sevadar_ids)
        + _ids(db, "hosted_guest_profile", "home_sevadar_id", sevadar_ids)
    )
    temporary_ids = set(_ids(db, "temporary_attendance_subject", "linked_sevadar_id", sevadar_ids))
    for table, column, values in (
        ("seva", "sevadar_id", sevadar_ids),
        ("sevadar_operational_placement", "sevadar_id", sevadar_ids),
        ("sevadar_language", "sevadar_id", sevadar_ids),
        ("sevadar_certificate", "sevadar_id", sevadar_ids),
        ("sevadar_document", "sevadar_id", sevadar_ids),
        ("emergency_contact", "sevadar_id", sevadar_ids),
        ("qr_credential", "sevadar_id", sevadar_ids),
        ("comms_list_entry", "sevadar_id", sevadar_ids),
        ("attendance_review_entry", "sevadar_id", sevadar_ids),
        ("id_card_event", "id_card_id", card_ids),
        ("id_card_batch_item", "card_id", card_ids),
        ("id_card_batch_item", "sevadar_id", sevadar_ids),
        ("hosted_guest_profile", "local_sevadar_id", sevadar_ids),
        ("hosted_guest_profile", "home_sevadar_id", sevadar_ids),
        ("temporary_card_assignment", "temporary_subject_id", temporary_ids),
        ("temporary_subject_attendance", "temporary_subject_id", temporary_ids),
        ("waitlist_contact_attempt", "waitlist_entry_id", waitlist_ids),
        ("waitlist_seva_restriction", "waitlist_entry_id", waitlist_ids),
        ("rotation_lead_feedback", "sangat_id", deleting_sangat_ids),
        ("rotation_lead_feedback", "rotation_proposal_id", rotation_ids),
    ):
        delete_entity_ids |= set(_ids(db, table, column, list(values)))
    duplicate_reviews = _duplicate_reviews_for_sangat(db, {sangat_id} if sangat_id else set())
    delete_entity_ids |= hosted_ids | temporary_ids | {review.id for review in duplicate_reviews}
    if deleting_sangat_ids:
        delete_entity_ids |= set(_ids(db, "family", "id", empty_family_ids))
    alias_ids = set(_ids(db, "external_identifier_alias", "entity_uuid", sorted(delete_entity_ids)))
    delete_entity_ids |= alias_ids
    return _DeletionScope(
        sevadar_ids=sevadar_ids,
        deleting_sangat_ids=deleting_sangat_ids,
        empty_family_ids=empty_family_ids,
        family_membership_ids=family_membership_ids,
        address_ids=address_ids,
        card_ids=card_ids,
        attendance_ids=attendance_ids,
        waitlist_ids=waitlist_ids,
        rotation_ids=rotation_ids,
        family_file_ids=family_file_ids,
        selected_files=selected_files,
        duplicate_reviews=duplicate_reviews,
        delete_entity_ids=delete_entity_ids,
    )


def _printed_live_cards(db: Session, card_ids: list[str]) -> list[IdCard]:
    """Live cards that may be in someone's hands; a DRAFT with no print record is not."""
    if not card_ids:
        return []
    cards = db.exec(select(IdCard).where(col(IdCard.id).in_(card_ids)).limit(10000)).all()
    live = [card for card in cards if card.status in LIVE_ID_CARD_STATUSES]
    drafts = [card.id for card in live if card.status == IdCardStatus.DRAFT]
    printed_drafts = (
        set(
            db.exec(
                select(IdCardBatchItem.card_id)
                .where(col(IdCardBatchItem.card_id).in_(drafts))
                .limit(10000)
            ).all()
        )
        if drafts
        else set()
    )
    return [card for card in live if card.status != IdCardStatus.DRAFT or card.id in printed_drafts]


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
        actor_id=actor_id,
        physical_card_returned=physical_card_returned,
    )
    if centre_id is None:
        preflight.blockers.append(_block("NOT_FOUND", "Person not found."))
        return preflight
    scope = _deletion_scope(db, subject_type, subject_id)
    sevadar_ids = scope.sevadar_ids
    sangat_id = _sangat_id(db, subject_type, subject_id)
    linked_sangat_ids = [sangat_id] if sangat_id else []
    audit_ids = _ids(db, "audit_log", "entity_id", sorted(scope.delete_entity_ids))
    waitlist_ids = _ids(db, "waitlist_entry", "sangat_id", linked_sangat_ids)
    family_membership_ids = _ids(db, "family_sangat", "sangat_id", linked_sangat_ids)
    preflight.groups.extend(
        [
            _group(
                "files",
                len(scope.selected_files),
                [
                    {"id": f.id, "document_type": f.document_type, "size_bytes": f.size_bytes}
                    for f in scope.selected_files
                ],
            ),
            _group(
                "audit_rows",
                len(audit_ids),
                _details(
                    db,
                    "audit_log",
                    "entity_id",
                    sorted(scope.delete_entity_ids),
                    ("id", "action", "entity_type"),
                ),
            ),
            _group(
                "emergency_contacts",
                _count(db, "emergency_contact", "sevadar_id", sevadar_ids),
                _details(
                    db, "emergency_contact", "sevadar_id", sevadar_ids, ("id", "relationship")
                ),
            ),
            _group(
                "certificates",
                _count(db, "sevadar_certificate", "sevadar_id", sevadar_ids),
                _labelled(
                    _details(
                        db,
                        "sevadar_certificate",
                        "sevadar_id",
                        sevadar_ids,
                        ("id", "certificate_type_id", "review_status"),
                    ),
                    "certificate_type_id",
                    "certificate_type",
                    lambda ids: _names(db, "certificate_type", "name", ids),
                ),
            ),
            _group(
                "languages",
                _count(db, "sevadar_language", "sevadar_id", sevadar_ids),
                _labelled(
                    _details(
                        db, "sevadar_language", "sevadar_id", sevadar_ids, ("id", "language_id")
                    ),
                    "language_id",
                    "language",
                    lambda ids: _names(db, "language", "name", ids),
                ),
            ),
            _group(
                "id_cards",
                len(scope.card_ids),
                _labelled(
                    _details(
                        db, "id_card", "sevadar_id", sevadar_ids, ("id", "status", "sevadar_id")
                    ),
                    "sevadar_id",
                    "card_id",
                    lambda ids: _names(db, "sevadar", "card_id", ids),
                ),
            ),
            _group(
                "attendance",
                len(scope.attendance_ids),
                _details(
                    db,
                    "sevadar_attendance",
                    "sevadar_id",
                    sevadar_ids,
                    ("id", "recorded_at", "card_reference"),
                ),
            ),
            _group(
                "waitlist",
                len(waitlist_ids),
                _details(
                    db,
                    "waitlist_entry",
                    "sangat_id",
                    linked_sangat_ids,
                    ("id", "status", "position"),
                ),
            ),
            _group(
                "family_membership",
                len(family_membership_ids),
                _labelled(
                    _details(
                        db, "family_sangat", "sangat_id", linked_sangat_ids, ("id", "family_id")
                    ),
                    "family_id",
                    "family",
                    lambda ids: current_human_references(
                        db, entity_type="family", entity_uuids=ids
                    ),
                ),
            ),
            _group(
                "comms_list_entries",
                _count(db, "comms_list_entry", "sevadar_id", sevadar_ids),
                _details(db, "comms_list_entry", "sevadar_id", sevadar_ids, ("id", "list_kind")),
            ),
            _group(
                "seva_resources",
                _count(db, "seva", "sevadar_id", sevadar_ids),
                _labelled(
                    _details(db, "seva", "sevadar_id", sevadar_ids, ("id", "status", "event_id")),
                    "event_id",
                    "event",
                    lambda ids: _names(db, "event", "name", ids),
                ),
            ),
        ]
    )
    safety = _current_safety_blockers(db, subject_type, subject_id, physical_card_returned)
    preflight.blockers.extend(safety)
    active_sevadars = _details(db, "sevadar", "id", sevadar_ids, ("id", "status"))
    if any(row.get("status") == "Active" for row in active_sevadars):
        preflight.required_confirmations.append("ACTIVE_SEVADAR")
    if any(
        row.get("status") in {status.value for status in _ACTIVE_WAITLIST}
        for row in _details(db, "waitlist_entry", "sangat_id", linked_sangat_ids, ("id", "status"))
    ):
        preflight.required_confirmations.append("WAITLIST")
    if _printed_live_cards(db, sorted(scope.card_ids)):
        preflight.required_confirmations.append("ID_CARDS")
    if scope.attendance_ids:
        preflight.required_confirmations.append("ATTENDANCE")
    try:
        review = _duplicate_review(db, subject_type, subject_id, centre_id)
    except DuplicateSafetyError as exc:
        preflight.blockers.append(_block("DUPLICATE_CHECK_UNAVAILABLE", str(exc)))
    else:
        if review is not None:
            preflight.review_request_id = review.id
            resolved = review.action in _RESOLVED_HANDOFF_ACTIONS and _is_national_admin(
                db, review.updated_by
            )
            preflight.review_request_status = "RESOLVED" if resolved else "PENDING"
            preflight.review_request_action = review.action
            if not resolved:
                preflight.blockers.append(
                    _block(
                        "CROSS_CENTRE_DUPLICATE",
                        "National Admin review is required for a cross-centre duplicate.",
                    )
                )
    # Duplicate matching can create the handoff row, so refresh the shared scope
    # before reporting audit counts.
    scope = _deletion_scope(db, subject_type, subject_id)
    audit_ids = _ids(db, "audit_log", "entity_id", sorted(scope.delete_entity_ids))
    audit_group = next(group for group in preflight.groups if group.key == "audit_rows")
    audit_group.count = len(audit_ids)
    audit_group.details = _details(
        db,
        "audit_log",
        "entity_id",
        sorted(scope.delete_entity_ids),
        ("id", "action", "entity_type"),
    )
    return preflight


def _file_pairs(db: Session, subject_type: DeletionType, subject_id: str) -> list[tuple[str, str]]:
    return [(file.storage_key, file.id) for file in _selected_files(db, subject_type, subject_id)]


def _staging_key(operation_id: str, source_key: str) -> str:
    digest = hashlib.sha256(source_key.encode("utf-8")).hexdigest()[:16]
    return f"{_STAGING_PREFIX}/{operation_id}/{digest}-{new_uuid()}"


def stage_person_files(
    db: Session, subject_type: DeletionType | str, subject_id: str, operation_id: str
) -> None:
    subject_type = DeletionType(subject_type)
    operation = db.get(DeletionOperation, operation_id)
    if operation is None:
        operation = DeletionOperation(
            id=operation_id,
            status=DeletionOperationStatus.STAGED,
            deletion_type=subject_type,
            centre_id=_centre_id(db, subject_type, subject_id),
            grouped_counts={},
            staged_keys=[],
        )
        db.add(operation)
        db.commit()
    if operation.status is not DeletionOperationStatus.STAGED:
        raise ValueError("deletion operation is not stageable")
    storage = get_storage()
    moved: list[tuple[str, str]] = []
    try:
        for original_key, _file_id in _file_pairs(db, subject_type, subject_id):
            destination_key = _staging_key(operation_id, original_key)
            operation.staged_keys = [*operation.staged_keys, destination_key]
            operation.updated_at = utc_now()
            db.add(operation)
            db.commit()
            try:
                storage.move(original_key, destination_key)
            except Exception:
                if storage.exists(destination_key):
                    moved.append((original_key, destination_key))
                raise
            moved.append((original_key, destination_key))
    except Exception as exc:
        failures: list[Exception] = []
        for original_key, destination_key in reversed(moved):
            try:
                if storage.exists(destination_key):
                    storage.move(destination_key, original_key)
            except Exception as restore_exc:
                failures.append(restore_exc)
        if failures:
            operation = db.get(DeletionOperation, operation_id)
            if operation is not None:
                operation.last_error = _SAFE_RESTORE_ERROR
                db.add(operation)
                db.commit()
        else:
            operation = db.get(DeletionOperation, operation_id)
            if operation is not None:
                db.delete(operation)
                db.commit()
        raise RuntimeError(_SAFE_STORAGE_ERROR) from (failures[0] if failures else exc)


def _staged_mappings(session: Session, operation: DeletionOperation) -> list[tuple[str, str]]:
    files = session.exec(select(File)).all()
    by_digest = {
        hashlib.sha256(file.storage_key.encode("utf-8")).hexdigest()[:16]: file.storage_key
        for file in files
    }
    mappings: list[tuple[str, str]] = []
    for destination in operation.staged_keys:
        digest = destination.rsplit("/", 1)[-1].split("-", 1)[0]
        source = by_digest.get(digest)
        if source:
            mappings.append((source, destination))
    return mappings


def restore_staged_files(operation_id: str, db: Session | None = None) -> None:
    own_session = db is None
    session = db or Session(engine)
    try:
        operation = session.get(DeletionOperation, operation_id)
        if operation is None:
            return
        storage = get_storage()
        failures = False
        for source, destination in reversed(_staged_mappings(session, operation)):
            try:
                if storage.exists(destination):
                    storage.move(destination, source)
            except Exception:
                failures = True
        if failures:
            operation.last_error = _SAFE_RESTORE_ERROR
            session.add(operation)
            session.commit()
            raise RuntimeError(_SAFE_RESTORE_ERROR)
        session.delete(operation)
        session.commit()
    finally:
        if own_session:
            session.close()


def _delete_rows(db: Session, table: str, column: str, values: list[str]) -> None:
    if not values or column not in _available_columns(db, table):
        return
    marks = ",".join(f":v{i}" for i in range(len(values)))
    db.execute(
        text(f"DELETE FROM {table} WHERE {column} IN ({marks})"),
        {f"v{i}": value for i, value in enumerate(values)},
    )


def _delete_audits(db: Session, entity_ids: set[str]) -> None:
    _delete_rows(db, "audit_log", "entity_id", sorted(entity_ids))


def _duplicate_reviews_for_sangat(db: Session, sangat_ids: set[str]) -> list[DuplicateReview]:
    reviews = db.exec(select(DuplicateReview)).all()
    matched: list[DuplicateReview] = []
    for review in reviews:
        if review.linked_sangat_id in sangat_ids or review.result_sangat_id in sangat_ids:
            matched.append(review)
            continue
        try:
            candidates = {str(value) for value in review.candidate_ids}
        except TypeError, ValueError:
            candidates = set()
        if candidates & sangat_ids:
            matched.append(review)
    return matched


def _current_safety_blockers(
    db: Session, subject_type: DeletionType, subject_id: str, returned: bool | None
) -> list[DeletionBlocker]:
    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    blockers: list[DeletionBlocker] = []
    active_seva = (
        db.exec(
            select(Seva).where(
                Seva.sevadar_id.in_(sevadar_ids),
                Seva.status == SevaStatus.ACTIVE,
                Seva.deleted_at.is_(None),
            )
        ).all()
        if sevadar_ids
        else []
    )
    if active_seva:
        blockers.append(_block("ACTIVE_SEVA", "Active Seva must be ended before deletion."))
    if (
        "sevadar_operational_placement" in inspect(db.connection()).get_table_names()
        and sevadar_ids
    ):
        marks = ",".join(f":p{i}" for i in range(len(sevadar_ids)))
        if db.execute(
            text(
                f"SELECT id FROM sevadar_operational_placement "
                f"WHERE sevadar_id IN ({marks}) AND status = 'ACTIVE'"
            ),
            {f"p{i}": value for i, value in enumerate(sevadar_ids)},
        ).first():
            blockers.append(
                _block(
                    "ACTIVE_PLACEMENT",
                    "Active operational placement must be ended before deletion.",
                )
            )
    cards = (
        db.exec(select(IdCard).where(IdCard.sevadar_id.in_(sevadar_ids))).all()
        if sevadar_ids
        else []
    )
    live_cards = _printed_live_cards(db, [card.id for card in cards])
    if live_cards and returned is not True:
        blockers.append(
            _block(
                "PHYSICAL_CARD_NOT_RETURNED",
                "Every physical ID card must be returned before deletion.",
            )
        )
    window_days = int(getattr(settings, "CARD_ATTENDANCE_WINDOW_DAYS", CARD_ATTENDANCE_WINDOW_DAYS))
    cutoff = utc_now() - timedelta(days=window_days)
    recent = (
        db.execute(
            text(
                "SELECT id FROM sevadar_attendance WHERE sevadar_id IN "
                f"({','.join(f':a{i}' for i in range(len(sevadar_ids)))}) "
                "AND card_reference IS NOT NULL AND recorded_at >= :cutoff"
            ),
            {**{f"a{i}": value for i, value in enumerate(sevadar_ids)}, "cutoff": cutoff},
        ).first()
        if sevadar_ids
        else None
    )
    if recent and returned is not True:
        blockers.append(
            _block("RECENT_CARD_ATTENDANCE", "Recent card attendance must be resolved.")
        )
    return blockers


@contextmanager
def _id_card_event_mutation_window(db: Session) -> Iterator[None]:
    connection = db.connection()
    dialect = connection.dialect.name
    if dialect == "mysql":
        installed = {str(row[0]) for row in connection.execute(text("SHOW TRIGGERS")).all()}
        required = {"trg_id_card_event_no_update", "trg_id_card_event_no_delete"}
        if not required <= installed:
            raise RuntimeError("id-card event append-only triggers are unavailable")
        connection.execute(text("SET @sims_allow_id_card_event_mutation = 1"))
        try:
            yield
        finally:
            connection.execute(text("SET @sims_allow_id_card_event_mutation = NULL"))
        return
    if dialect != "sqlite":
        yield
        return
    names = ("trg_id_card_event_no_update", "trg_id_card_event_no_delete")
    existing = {
        row[0]
        for row in connection.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN (:u, :d)"),
            {"u": names[0], "d": names[1]},
        ).all()
    }
    installed = set(names) <= existing
    if installed:
        for name in names:
            connection.execute(text(f'DROP TRIGGER IF EXISTS "{name}"'))
    try:
        yield
    finally:
        for name, operation in zip(names, ("UPDATE", "DELETE")):
            connection.execute(
                text(
                    f'CREATE TRIGGER IF NOT EXISTS "{name}" BEFORE {operation} ON '
                    '"id_card_event" FOR EACH ROW BEGIN SELECT RAISE(ABORT, '
                    "'id_card_event is append-only'); END"
                )
            )


def _lock_rows(db: Session, table: str, column: str, values: list[str]) -> None:
    if not values or column not in _available_columns(db, table):
        return
    suffix = " FOR UPDATE" if db.connection().dialect.name in {"mysql", "postgresql"} else ""
    marks = ",".join(f":lock{i}" for i in range(len(values)))
    db.execute(
        text(f"SELECT id FROM {table} WHERE {column} IN ({marks}){suffix}"),
        {f"lock{i}": value for i, value in enumerate(values)},
    ).all()


def _lock_deletion_graph(db: Session, subject_type: DeletionType, subject_id: str) -> None:
    subject_model = Sangat if subject_type is DeletionType.SANGAT else Sevadar
    subject = db.exec(
        select(subject_model).where(subject_model.id == subject_id).with_for_update()
    ).first()
    if subject is None:
        raise ValueError("person not found")
    sangat_id = subject_id if subject_type is DeletionType.SANGAT else subject.sangat_id
    _lock_rows(db, "sangat", "id", [sangat_id])
    sevadar_ids = _sevadar_ids(db, subject_type, subject_id)
    _lock_rows(db, "sevadar", "id", sevadar_ids)
    for table in ("seva", "sevadar_operational_placement", "id_card", "sevadar_attendance"):
        _lock_rows(db, table, "sevadar_id", sevadar_ids)


def _scrub_card_batch_snapshots(db: Session, deleted_sevadar_ids: set[str]) -> None:
    if not deleted_sevadar_ids or "id_card_batch" not in inspect(db.connection()).get_table_names():
        return
    rows = db.execute(
        text(
            "SELECT id, selection_snapshot FROM id_card_batch WHERE selection_snapshot IS NOT NULL"
        )
    ).all()
    for batch_id, raw_snapshot in rows:
        try:
            snapshot = json.loads(raw_snapshot or "{}")
        except TypeError, ValueError, json.JSONDecodeError:
            continue
        changed = False
        for key in ("selected_sevadar_ids", "excluded_missing_photo", "placeholder_sevadar_ids"):
            values = snapshot.get(key)
            if isinstance(values, list):
                filtered = [value for value in values if value not in deleted_sevadar_ids]
                changed |= filtered != values
                snapshot[key] = filtered
        cards = snapshot.get("cards")
        if isinstance(cards, list):
            filtered_cards = [
                card
                for card in cards
                if not isinstance(card, dict) or card.get("sevadar_id") not in deleted_sevadar_ids
            ]
            changed |= filtered_cards != cards
            snapshot["cards"] = filtered_cards
        if changed:
            encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
            db.execute(
                text(
                    "UPDATE id_card_batch SET selection_snapshot = :snapshot, "
                    "selection_snapshot_hash = NULL WHERE id = :id"
                ),
                {"snapshot": encoded, "id": batch_id},
            )


def commit_person_deletion(
    db: Session, preflight: PersonDeletionPreflight, operation_id: str
) -> None:
    if preflight.blockers:
        raise ValueError("person deletion is blocked")
    operation = db.get(DeletionOperation, operation_id)
    if operation is None or operation.status is not DeletionOperationStatus.STAGED:
        raise ValueError("deletion operation was not staged")
    if not operation.actor_id:
        operation.actor_id = preflight.actor_id
    if not operation.actor_id:
        raise ValueError("deletion actor is required")
    subject_type = DeletionType(preflight.subject_type)
    _lock_deletion_graph(db, subject_type, preflight.subject_id)
    if _current_safety_blockers(
        db, subject_type, preflight.subject_id, preflight.physical_card_returned
    ):
        raise ValueError("person deletion safety blockers changed")
    scope = _deletion_scope(db, subject_type, preflight.subject_id)
    sevadar_ids = scope.sevadar_ids
    deleting_sangat_ids = scope.deleting_sangat_ids
    card_ids = scope.card_ids
    waitlist_ids = scope.waitlist_ids
    rotation_ids = scope.rotation_ids
    selected_files = scope.selected_files
    file_ids = {file.id for file in selected_files} | scope.family_file_ids
    delete_entity_ids = scope.delete_entity_ids
    duplicate_reviews = scope.duplicate_reviews
    with audit_log_mutation_window(db.connection()), _id_card_event_mutation_window(db):
        _delete_audits(db, delete_entity_ids)
        _scrub_card_batch_snapshots(db, set(sevadar_ids))
        if card_ids:
            marks = ",".join(f":s{i}" for i in range(len(sevadar_ids)))
            db.execute(
                text(
                    f"UPDATE id_card SET replaced_by_id = NULL, replaces_id = NULL "
                    f"WHERE sevadar_id IN ({marks})"
                ),
                {f"s{i}": value for i, value in enumerate(sevadar_ids)},
            )
        _delete_rows(db, "id_card_event", "id_card_id", list(card_ids))
        _delete_rows(db, "id_card_batch_item", "card_id", list(card_ids))
        _delete_rows(db, "id_card_batch_item", "sevadar_id", sevadar_ids)
        _delete_rows(db, "id_card", "sevadar_id", sevadar_ids)
        _delete_rows(
            db,
            "hosted_guest_profile",
            "id",
            list(
                _ids(db, "hosted_guest_profile", "local_sevadar_id", sevadar_ids)
                + _ids(db, "hosted_guest_profile", "home_sevadar_id", sevadar_ids)
            ),
        )
        temporary_ids = _ids(db, "temporary_attendance_subject", "linked_sevadar_id", sevadar_ids)
        _delete_rows(db, "temporary_card_assignment", "temporary_subject_id", temporary_ids)
        _delete_rows(db, "temporary_subject_attendance", "temporary_subject_id", temporary_ids)
        _delete_rows(db, "temporary_attendance_subject", "id", temporary_ids)
        for table, column in (
            ("seva", "sevadar_id"),
            ("attendance_review_entry", "sevadar_id"),
            ("sevadar_attendance", "sevadar_id"),
            ("sevadar_operational_placement", "sevadar_id"),
            ("sevadar_language", "sevadar_id"),
            ("sevadar_certificate", "sevadar_id"),
            ("sevadar_document", "sevadar_id"),
            ("emergency_contact", "sevadar_id"),
            ("qr_credential", "sevadar_id"),
            ("comms_list_entry", "sevadar_id"),
        ):
            _delete_rows(db, table, column, sevadar_ids)
        _delete_rows(db, "external_identifier_alias", "entity_uuid", list(delete_entity_ids))
        for review in duplicate_reviews:
            db.delete(review)
        if deleting_sangat_ids:
            _delete_rows(db, "waitlist_contact_attempt", "waitlist_entry_id", list(waitlist_ids))
            _delete_rows(db, "waitlist_seva_restriction", "waitlist_entry_id", list(waitlist_ids))
            _delete_rows(db, "rotation_lead_feedback", "rotation_proposal_id", list(rotation_ids))
            _delete_rows(db, "rotation_lead_feedback", "sangat_id", list(deleting_sangat_ids))
            _delete_rows(db, "rotation_proposal", "id", list(rotation_ids))
            _delete_rows(db, "waitlist_entry", "id", list(waitlist_ids))
            _delete_rows(db, "sangat_address", "sangat_id", list(deleting_sangat_ids))
            _delete_rows(db, "family_sangat", "sangat_id", list(deleting_sangat_ids))
            _delete_rows(db, "family", "id", list(scope.empty_family_ids))
        for file_id in file_ids:
            db.execute(
                text("UPDATE sevadar SET photo_file_id = NULL WHERE photo_file_id = :file_id"),
                {"file_id": file_id},
            )
            db.execute(
                text(
                    "UPDATE family SET phone_tree_file_id = NULL "
                    "WHERE phone_tree_file_id = :file_id"
                ),
                {"file_id": file_id},
            )
        derivative_ids = [
            file.id for file in selected_files if file.id in file_ids and file.source_file_id
        ]
        master_ids = [
            file.id for file in selected_files if file.id in file_ids and not file.source_file_id
        ]
        _delete_rows(db, "file", "id", derivative_ids)
        _delete_rows(db, "file", "id", master_ids)
        _delete_rows(db, "audit_log", "entity_id", list(delete_entity_ids))
        _delete_rows(db, "sevadar", "id", sevadar_ids)
        _delete_rows(db, "sangat", "id", list(deleting_sangat_ids))
        operation.status = DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE
        operation.committed_at = utc_now()
        operation.updated_at = utc_now()
        operation.grouped_counts = preflight.counts
        db.add(operation)
        audit_service.record_registered(
            db,
            action="person.delete",
            entity_type="person_deletion",
            entity_id=operation.id,
            actor_id=operation.actor_id,
            centre_id=operation.centre_id,
            field="deletion",
            new_value={"deletion_type": operation.deletion_type.value, "counts": preflight.counts},
            reason=operation.reason_code,
        )
    db.commit()


def _operation_session() -> Session:
    return Session(engine)


def _staged_destination(value: str) -> str:
    return value.split("|", 1)[-1]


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
        for staged_key in operation.staged_keys:
            storage.delete(_staged_destination(staged_key))
        operation.status = DeletionOperationStatus.COMPLETE
        operation.completed_at = utc_now()
        operation.updated_at = utc_now()
        operation.last_error = None
        session.add(operation)
        session.commit()
    except Exception:
        session.rollback()
        operation = session.get(DeletionOperation, operation_id)
        if operation is not None and operation.status in {
            DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE,
            DeletionOperationStatus.PURGE_FAILED,
        }:
            operation.status = DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE
            operation.last_error = _SAFE_PURGE_ERROR
            operation.updated_at = utc_now()
            session.add(operation)
            session.commit()
        raise RuntimeError(_SAFE_PURGE_ERROR)
    finally:
        if own_session:
            session.close()


def retry_person_deletion_purge(
    operation_id: str, actor_id: str, db: Session | None = None
) -> None:
    own_session = db is None
    session = db or _operation_session()
    try:
        operation = session.get(DeletionOperation, operation_id)
        if operation is None:
            raise ValueError("deletion operation not found")
        if not operation.centre_id or not _is_authorised_admin(
            session, actor_id, operation.centre_id
        ):
            raise PermissionError("actor cannot retry this deletion")
        if operation.status is DeletionOperationStatus.STAGED:
            restore_staged_files(operation_id, session)
            return
        if operation.status not in {
            DeletionOperationStatus.DB_COMMITTED_PENDING_PURGE,
            DeletionOperationStatus.PURGE_FAILED,
        }:
            raise ValueError("only a committed pending purge can be retried")
    finally:
        if own_session:
            session.close()
    purge_staged_files(operation_id, db)
