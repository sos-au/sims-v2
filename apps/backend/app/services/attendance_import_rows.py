"""Row-level writes behind the attendance import actions (spec section 8).

Each helper writes inside the caller's savepoint and never commits. The record
update is guarded by row version and state, so a second click or a second tab
changes nothing and the row is reported as skipped.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.core.time import as_utc, centre_timezone, utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
    SevadarAttendance,
)
from app.models.attendance_reconciliation import (
    ActionResult,
    AttendanceImportAction,
    AttendanceImportBatch,
    AttendanceImportBatchStatus,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectKind,
    AttendanceSubjectLink,
    CandidateState,
    IntakeRecordState,
    ReconciliationDecisionType,
    SkippedRow,
    SkipReason,
)
from app.services import audit_service
from app.services.attendance_import_matcher import QUEUE_STATES, RankedCandidate
from app.services.identifiers import DatabaseCentreNotConfigured, database_centre_id

MATCHED_STATES = (IntakeRecordState.PUBLISHED, IntakeRecordState.ALREADY_RECORDED)
VOID_REASON = "Import match undone"
ACTIVE_LINK = "ACTIVE"
REVERSED_LINK = "REVERSED"
OPERATOR_TAG = "OPERATOR"
DST_CHECKIN_WARNING = "ambiguous_dst_checkin"
ID_CHUNK = 500
CORRECTION_CHAIN_LIMIT = 100
ONE_MINUTE = timedelta(minutes=1)
BATCH_DONE_STATES = frozenset(
    {
        IntakeRecordState.INVALID,
        IntakeRecordState.PUBLISHED,
        IntakeRecordState.ALREADY_RECORDED,
        IntakeRecordState.REJECTED,
        IntakeRecordState.NOT_A_MATCH,
        IntakeRecordState.SUPERSEDED,
        IntakeRecordState.WITHDRAWN,
    }
)


class RowSkipped(Exception):
    """Stops one row; its savepoint rolls back and the reason is reported."""

    def __init__(self, reason: SkipReason) -> None:
        super().__init__(reason)
        self.reason: SkipReason = reason


@dataclass
class ActionRun:
    db: Session
    action_id: str
    centre_id: str
    actor_id: str
    tz: ZoneInfo
    now: datetime = field(default_factory=utc_now)
    result: ActionResult = field(default_factory=ActionResult)
    changed: list[str] = field(default_factory=list)
    batch_ids: set[str] = field(default_factory=set)
    issuers: dict[str, str] = field(default_factory=dict)


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(to_json(value).encode("utf-8")).hexdigest()


def start_action(
    db: Session,
    *,
    centre_id: str,
    actor_id: str,
    kind: str,
    reason: str | None = None,
    target_id: str | None = None,
    undo_of: str | None = None,
) -> ActionRun:
    action = AttendanceImportAction(
        centre_id=centre_id,
        actor_user_id=actor_id,
        kind=kind,
        reason=reason,
        target_id=target_id,
        summary_json="{}",
        undo_of_action_id=undo_of,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(action)
    db.flush()
    return ActionRun(
        db=db,
        action_id=action.id,
        centre_id=centre_id,
        actor_id=actor_id,
        tz=centre_timezone(db, centre_id),
    )


def finish_action(
    run: ActionRun, extra: dict[str, Any] | None = None, *, update_batches: bool = True
) -> ActionResult:
    """Store what the action changed; an action that changed nothing is not kept."""
    action = run.db.get(AttendanceImportAction, run.action_id)
    if action is None:
        raise RuntimeError("attendance import action vanished inside its transaction")
    if not run.changed:
        run.db.delete(action)
        run.db.flush()
        return run.result
    counts = run.result.model_dump(exclude={"action_id", "skipped"})
    counts["skipped"] = len(run.result.skipped)
    action.summary_json = to_json({"record_ids": run.changed, "counts": counts, **(extra or {})})
    run.db.add(action)
    if update_batches:
        for batch_id in sorted(run.batch_ids):
            update_batch_terminal_state(run.db, batch_id, now=run.now)
    run.db.flush()
    run.result.action_id = run.action_id
    return run.result


def run_row(
    run: ActionRun,
    record_id: str,
    record: AttendanceIntakeRecord | None,
    work: Callable[[AttendanceIntakeRecord], None],
) -> bool:
    """Apply one row's writes in a savepoint; a skipped row leaves nothing behind."""
    if record is None:
        run.result.skipped.append(SkippedRow(record_id=record_id, reason="changed"))
        return False
    savepoint = run.db.begin_nested()
    try:
        work(record)
    except RowSkipped as skipped:
        savepoint.rollback()
        run.result.skipped.append(SkippedRow(record_id=record_id, reason=skipped.reason))
        return False
    except IntegrityError:
        # check_event_free reports a held event first, so a unique index that
        # still refuses the row means its links changed while it was read.
        savepoint.rollback()
        run.result.skipped.append(SkippedRow(record_id=record_id, reason="changed"))
        return False
    except Exception:
        savepoint.rollback()
        raise
    finally:
        run.db.expire(record)
    savepoint.commit()
    run.changed.append(record_id)
    return True


def load_records(
    db: Session, centre_id: str, record_ids: Iterable[str]
) -> dict[str, AttendanceIntakeRecord]:
    wanted = list(dict.fromkeys(record_ids))
    found: dict[str, AttendanceIntakeRecord] = {}
    for start in range(0, len(wanted), ID_CHUNK):
        chunk = wanted[start : start + ID_CHUNK]
        rows = db.exec(
            select(AttendanceIntakeRecord)
            .where(
                col(AttendanceIntakeRecord.id).in_(chunk),
                AttendanceIntakeRecord.centre_id == centre_id,
            )
            .execution_options(populate_existing=True)
        ).all()
        found.update((row.id, row) for row in rows)
    return found


def check_row(
    record: AttendanceIntakeRecord, expected: int, states: Sequence[IntakeRecordState]
) -> None:
    if record.row_version != expected:
        raise RowSkipped("changed")
    if record.state not in states:
        raise RowSkipped("wrong_state")


def add_decision(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    decision: ReconciliationDecisionType,
    *,
    expected: int,
    target_id: str | None = None,
    reason: str | None = None,
    previous: str | None = None,
    evidence: dict[str, Any] | None = None,
) -> AttendanceReconciliationDecision:
    payload = {
        "action_id": run.action_id,
        "decision": decision.value,
        "target_id": target_id,
        "reason": reason,
    }
    row = AttendanceReconciliationDecision(
        intake_record_id=record.id,
        decision=decision,
        target_kind=AttendanceSubjectKind.PERMANENT if target_id else None,
        target_id=target_id,
        expected_row_version=expected,
        row_version_after=expected + 1,
        decision_key=_digest({**payload, "record_id": record.id, "expected": expected}),
        payload_hash=_digest(payload),
        reason=reason,
        previous_decision_id=previous,
        evidence_snapshot_json=to_json(evidence or {}),
        actor_user_id=run.actor_id,
        action_id=run.action_id,
        created_by=run.actor_id,
        updated_by=run.actor_id,
    )
    run.db.add(row)
    return row


def claim(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    *,
    expected: int,
    from_states: Sequence[IntakeRecordState],
    state: IntakeRecordState,
    decision_id: str,
    version_after: int | None = None,
) -> None:
    """Move the row only if nobody changed it since it was read."""
    run.db.flush()
    statement = (
        update(AttendanceIntakeRecord)
        .where(
            col(AttendanceIntakeRecord.id) == record.id,
            col(AttendanceIntakeRecord.row_version) == expected,
            col(AttendanceIntakeRecord.state).in_(from_states),
        )
        .values(
            state=state,
            row_version=version_after or expected + 1,
            current_decision_id=decision_id,
            updated_by=run.actor_id,
            updated_at=run.now,
        )
        .execution_options(synchronize_session=False)
    )
    if run.db.execute(statement).rowcount != 1:
        raise RowSkipped("changed")
    run.batch_ids.add(record.batch_id)


def issuer_of(run: ActionRun, record: AttendanceIntakeRecord) -> str:
    if record.source_issuer:
        return record.source_issuer
    issuer = run.issuers.get(record.batch_id)
    if issuer is None:
        batch = run.db.get(AttendanceImportBatch, record.batch_id)
        if batch is None:
            raise RowSkipped("changed")
        issuer = run.issuers[record.batch_id] = batch.source_issuer
    return issuer


def copy_attendance(run: ActionRun, record: AttendanceIntakeRecord, target_id: str) -> str:
    if record.event_time is None:
        raise RowSkipped("wrong_state")
    start = as_utc(record.event_time)
    end = as_utc(record.event_end_time) if record.event_end_time else None
    attendance = SevadarAttendance(
        sevadar_id=target_id,
        centre_id=record.centre_id,
        event_time=start,
        start_time=start,
        # SIMS reads a row without end_time as an open check-in (one per day, and
        # it blocks status changes), so a row without a check-out closes at its
        # check-in. event_end_time stays empty: no check-out was recorded.
        end_time=end or start,
        event_end_time=end,
        business_day=start.astimezone(run.tz).date(),
        source=AttendanceSource.IMPORT,
        capture_method=AttendanceCaptureMethod.IMPORT,
        provenance_confidence=AttendanceProvenanceConfidence.LIKELY,
        recorded_at=run.now,
        import_batch_id=record.batch_id,
        source_issuer=issuer_of(run, record),
        logical_event_key=record.logical_event_key,
        created_by=run.actor_id,
        updated_by=run.actor_id,
    )
    run.db.add(attendance)
    return attendance.id


def check_event_free(run: ActionRun, record: AttendanceIntakeRecord) -> None:
    """Stop the row when another row already holds an active link for this event."""
    holder = run.db.exec(
        select(AttendanceSubjectLink.id)
        .where(
            AttendanceSubjectLink.centre_id == record.centre_id,
            AttendanceSubjectLink.source_issuer == issuer_of(run, record),
            AttendanceSubjectLink.logical_event_key == record.logical_event_key,
            AttendanceSubjectLink.state == ACTIVE_LINK,
            AttendanceSubjectLink.intake_record_id != record.id,
        )
        .limit(1)
    ).first()
    if holder is not None:
        raise RowSkipped("duplicate_event")


def add_link(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    *,
    decision_id: str,
    target_id: str,
    attendance_id: str,
    created: bool,
) -> None:
    run.db.add(
        AttendanceSubjectLink(
            intake_record_id=record.id,
            centre_id=record.centre_id,
            source_issuer=issuer_of(run, record),
            logical_event_key=record.logical_event_key,
            attendance_id=attendance_id,
            subject_kind=AttendanceSubjectKind.PERMANENT,
            subject_id=target_id,
            source_decision_id=decision_id,
            state=ACTIVE_LINK,
            created_attendance=created,
            created_by=run.actor_id,
            updated_by=run.actor_id,
        )
    )


def _other_reading(value: datetime, tz: ZoneInfo) -> datetime | None:
    """The other UTC instant of a local time that happens twice when daylight saving ends."""
    local = value.astimezone(tz).replace(tzinfo=None)
    for fold in (0, 1):
        reading = local.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        if reading != value:
            return reading
    return None


def start_minutes(record: AttendanceIntakeRecord, tz: ZoneInfo) -> list[datetime]:
    if record.event_time is None:
        return []
    minute = as_utc(record.event_time).replace(second=0, microsecond=0)
    minutes = [minute]
    if DST_CHECKIN_WARNING in json.loads(record.validation_warnings_json or "[]"):
        other = _other_reading(minute, tz)
        if other is not None:
            minutes.append(other)
    return minutes


def same_minute_attendance(
    run: ActionRun, sevadar_id: str, record: AttendanceIntakeRecord
) -> str | None:
    """Non-void attendance of the sevadar that starts in the row's UTC minute."""
    minutes = start_minutes(record, run.tz)
    if not minutes:
        return None
    start = col(SevadarAttendance.start_time)
    windows = [and_(start >= minute, start < minute + ONE_MINUTE) for minute in minutes]
    return run.db.exec(
        select(SevadarAttendance.id)
        .where(
            SevadarAttendance.sevadar_id == sevadar_id,
            col(SevadarAttendance.deleted_at).is_(None),
            or_(*windows),
        )
        .order_by(start, col(SevadarAttendance.id))
        .limit(1)
    ).first()


def active_link(run: ActionRun, record_id: str) -> AttendanceSubjectLink | None:
    return run.db.exec(
        select(AttendanceSubjectLink)
        .where(
            AttendanceSubjectLink.intake_record_id == record_id,
            AttendanceSubjectLink.state == ACTIVE_LINK,
        )
        .execution_options(populate_existing=True)
    ).first()


def _latest_correction(run: ActionRun, attendance_id: str) -> SevadarAttendance | None:
    """The newest row of the attendance's correction chain, or None when a row is gone."""
    row = run.db.get(SevadarAttendance, attendance_id, populate_existing=True)
    for _ in range(CORRECTION_CHAIN_LIMIT):
        if row is None or row.superseded_by_id is None:
            return row
        row = run.db.get(SevadarAttendance, row.superseded_by_id, populate_existing=True)
    raise RowSkipped("attendance_corrected")


def attendance_to_void(run: ActionRun, link: AttendanceSubjectLink) -> str | None:
    """The attendance this undo must void, or None when it stays.

    It stays when it was in SIMS before the import, or while another active link
    (a double scan of the same check-in) still uses it. When the copy is gone or
    its latest correction is void, nothing of it counts, so nothing is voided.
    A live correction stops the undo: the operator voids it on the record first.
    """
    links = run.db.exec(
        select(
            AttendanceSubjectLink.id,
            AttendanceSubjectLink.state,
            AttendanceSubjectLink.created_attendance,
        ).where(
            AttendanceSubjectLink.attendance_id == link.attendance_id,
            AttendanceSubjectLink.subject_kind == AttendanceSubjectKind.PERMANENT,
        )
    ).all()
    if any(state == ACTIVE_LINK and link_id != link.id for link_id, state, _ in links):
        return None
    if not any(created for _, _, created in links):
        return None
    latest = _latest_correction(run, link.attendance_id)
    if latest is None or latest.deleted_at is not None:
        return None
    if latest.id != link.attendance_id:
        raise RowSkipped("attendance_corrected")
    run.db.expire(latest)
    return link.attendance_id


def void_attendance(run: ActionRun, attendance_id: str) -> None:
    statement = (
        update(SevadarAttendance)
        .where(
            col(SevadarAttendance.id) == attendance_id,
            col(SevadarAttendance.deleted_at).is_(None),
            col(SevadarAttendance.superseded_by_id).is_(None),
        )
        .values(
            deleted_at=run.now,
            void_reason=VOID_REASON,
            updated_by=run.actor_id,
            updated_at=run.now,
        )
        .execution_options(synchronize_session=False)
    )
    if run.db.execute(statement).rowcount != 1:
        raise RowSkipped("changed")
    audit_service.record_registered(
        run.db,
        action="attendance.void",
        entity_type="sevadar_attendance",
        entity_id=attendance_id,
        actor_id=run.actor_id,
        centre_id=run.centre_id,
        field="deleted_at",
        old_value=None,
        new_value=run.now.isoformat(),
        reason=VOID_REASON,
        correlation_id=run.action_id,
    )


def reverse_link(run: ActionRun, link: AttendanceSubjectLink) -> None:
    link.state = REVERSED_LINK
    link.revision += 1
    link.updated_by = run.actor_id
    run.db.add(link)


def queue_state(run: ActionRun, record_id: str) -> IntakeRecordState:
    suggested = run.db.exec(
        select(AttendanceMatchCandidate.id)
        .where(
            AttendanceMatchCandidate.intake_record_id == record_id,
            AttendanceMatchCandidate.state == CandidateState.SUGGESTED,
        )
        .limit(1)
    ).first()
    return IntakeRecordState.SUGGESTIONS_READY if suggested else IntakeRecordState.UNMATCHED


def suggested_candidates(
    db: Session, record_ids: Sequence[str]
) -> dict[str, list[RankedCandidate]]:
    rows = db.exec(
        select(AttendanceMatchCandidate).where(
            col(AttendanceMatchCandidate.intake_record_id).in_(record_ids),
            AttendanceMatchCandidate.state == CandidateState.SUGGESTED,
            AttendanceMatchCandidate.target_kind == AttendanceSubjectKind.PERMANENT,
        )
    ).all()
    found: dict[str, list[RankedCandidate]] = {}
    for row in rows:
        found.setdefault(row.intake_record_id, []).append(
            RankedCandidate(
                target_id=row.target_id,
                score=row.score,
                signals=tuple(json.loads(row.signals_json)),
                value_set=row.value_set or "",
            )
        )
    return found


def candidate_snapshot(run: ActionRun, record_id: str) -> list[dict[str, Any]]:
    candidates = suggested_candidates(run.db, [record_id]).get(record_id, [])
    return [
        {
            "target_id": candidate.target_id,
            "score": candidate.score,
            "signals": list(candidate.signals),
            "value_set": candidate.value_set,
        }
        for candidate in candidates
    ]


def update_tag(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    *,
    tag: tuple[bool, str | None],
    only_if: tuple[bool, str | None] | None = None,
) -> None:
    """Set the tag; with only_if, only while the row still carries that tag."""
    conditions = [col(AttendanceIntakeRecord.id) == record.id]
    if only_if is None:
        conditions.append(col(AttendanceIntakeRecord.row_version) == record.row_version)
        conditions.append(col(AttendanceIntakeRecord.state).in_(QUEUE_STATES))
    else:
        conditions.append(col(AttendanceIntakeRecord.likely_contractor) == only_if[0])
        conditions.append(
            col(AttendanceIntakeRecord.likely_contractor_source).is_not_distinct_from(only_if[1])
        )
    statement = (
        update(AttendanceIntakeRecord)
        .where(*conditions)
        .values(
            likely_contractor=tag[0],
            likely_contractor_source=tag[1],
            row_version=col(AttendanceIntakeRecord.row_version) + 1,
            updated_by=run.actor_id,
            updated_at=run.now,
        )
        .execution_options(synchronize_session=False)
    )
    if run.db.execute(statement).rowcount != 1:
        raise RowSkipped("changed")
    audit_service.record_registered(
        run.db,
        action="attendance.import.tag",
        entity_type="attendance_intake_record",
        entity_id=record.id,
        actor_id=run.actor_id,
        centre_id=run.centre_id,
        field="likely_contractor",
        old_value=[record.likely_contractor, record.likely_contractor_source],
        new_value=list(tag),
        correlation_id=run.action_id,
    )


def audit_decision(
    run: ActionRun,
    record_id: str,
    decision: AttendanceReconciliationDecision,
    *,
    old_state: IntakeRecordState,
    new_state: IntakeRecordState,
    attendance_id: str | None = None,
) -> None:
    audit_service.record_registered(
        run.db,
        action="attendance.import.decision",
        entity_type="attendance_intake_record",
        entity_id=record_id,
        actor_id=run.actor_id,
        centre_id=run.centre_id,
        field="state",
        old_value=old_state.value,
        new_value={
            "decision": decision.decision.value,
            "target_id": decision.target_id,
            "state": new_state.value,
            "attendance_id": attendance_id,
        },
        correlation_id=run.action_id,
        reason=decision.reason,
    )


def update_batch_terminal_state(db: Session, batch_id: str, *, now: datetime) -> None:
    """Close a batch when no row is left to decide; reopen it when one returns."""
    batch = db.exec(
        select(AttendanceImportBatch).where(AttendanceImportBatch.id == batch_id).with_for_update()
    ).first()
    if batch is None:
        return
    states = db.exec(
        select(AttendanceIntakeRecord.state).where(AttendanceIntakeRecord.batch_id == batch_id)
    ).all()
    if not states or any(state not in BATCH_DONE_STATES for state in states):
        # Undo and delete can take a row out of a fully matched batch, so a
        # PUBLISHED batch reopens as well as a CLOSED one.
        if batch.status in (
            AttendanceImportBatchStatus.CLOSED,
            AttendanceImportBatchStatus.PUBLISHED,
        ):
            batch.status = AttendanceImportBatchStatus.READY
            batch.closed_at = None
            batch.published_at = None
            batch.row_version += 1
            db.add(batch)
        return
    if all(state == IntakeRecordState.PUBLISHED for state in states):
        batch.status = AttendanceImportBatchStatus.PUBLISHED
        batch.published_at = now
        batch.closed_at = now
    else:
        batch.status = AttendanceImportBatchStatus.CLOSED
        batch.closed_at = now
        batch.published_at = None
    batch.row_version += 1
    db.add(batch)


NO_HOME_CENTRE = (
    "Attendance import is not available: this database has no home centre set. "
    "Ask the system administrator to set it."
)


def import_centre_id(db: Session) -> str:
    """The only centre this database imports attendance for."""
    try:
        return database_centre_id(db)
    except DatabaseCentreNotConfigured as exc:
        raise HTTPException(status_code=409, detail=NO_HOME_CENTRE) from exc
