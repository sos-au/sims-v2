"""Operator actions on imported attendance rows (spec sections 6.5 and 8).

One call is one attendance_import_action, so it can be undone as a whole. A
match copies the row into sevadar_attendance with an ACTIVE link; undo voids
the copy and marks the link REVERSED. Nothing here commits; the caller does.
Import matches never take the sevadar lock and never apply the active-seva
rule: they record past attendance.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session, col, select

from app.core.time import centre_timezone, utc_now
from app.models.attendance_reconciliation import (
    ActionResult,
    AttendanceImportAction,
    AttendanceIntakeRecord,
    AttendanceReconciliationDecision,
    DeleteReasonCode,
    IntakeRecordState,
    ReconciliationDecisionType,
    SkippedRow,
)
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.services.attendance_import_matcher import QUEUE_STATES, RankedCandidate
from app.services.attendance_import_rows import (
    ID_CHUNK,
    MATCHED_STATES,
    OPERATOR_TAG,
    ActionRun,
    RowSkipped,
    active_link,
    add_decision,
    add_link,
    attendance_to_void,
    audit_decision,
    candidate_snapshot,
    check_event_free,
    check_row,
    claim,
    copy_attendance,
    finish_action,
    load_records,
    queue_state,
    reverse_link,
    run_row,
    same_minute_attendance,
    start_action,
    suggested_candidates,
    update_tag,
    void_attendance,
)

UPLOAD_LINK_REASON = "Found in SIMS at upload"
ACTION_UNDONE_REASON = "Action undone"
TAG_KINDS = frozenset({"TAG", "BULK_TAG"})
NOT_UNDOABLE_KINDS = frozenset({"UNDO", "UNDO_ACTION"})
DELETE_KINDS = frozenset({"DELETE", "BULK_DELETE", "RESTORE"})
ALREADY_UNDONE = "Undo was not done: this action was already undone. Refresh the page."
REJECTED = IntakeRecordState.REJECTED
INVALID = IntakeRecordState.INVALID
DELETABLE_STATES = (*QUEUE_STATES, *MATCHED_STATES, INVALID)


@dataclass(frozen=True)
class RowRef:
    record_id: str
    row_version: int


# --- match ------------------------------------------------------------------------------------


def _target_in_centre(db: Session, centre_id: str, target_id: str) -> bool:
    found = db.exec(
        select(Sevadar.id)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(Sevadar.id == target_id, Sangat.centre_id == centre_id)
    ).first()
    return found is not None


def _attach(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    *,
    expected: int,
    target_id: str,
    reason: str | None,
    existing: str | None,
) -> None:
    """Link the row to existing attendance, or copy it into attendance when none exists."""
    check_event_free(run, record)
    old_state = record.state
    state = IntakeRecordState.ALREADY_RECORDED if existing else IntakeRecordState.PUBLISHED
    decision = add_decision(
        run,
        record,
        ReconciliationDecisionType.MATCHED,
        expected=expected,
        target_id=target_id,
        reason=reason,
        previous=record.current_decision_id,
        evidence={"candidates": candidate_snapshot(run, record.id)},
    )
    claim(
        run,
        record,
        expected=expected,
        from_states=QUEUE_STATES,
        state=state,
        decision_id=decision.id,
    )
    attendance_id = existing or copy_attendance(run, record, target_id)
    add_link(
        run,
        record,
        decision_id=decision.id,
        target_id=target_id,
        attendance_id=attendance_id,
        created=existing is None,
    )
    run.db.flush()
    audit_decision(
        run, record.id, decision, old_state=old_state, new_state=state, attendance_id=attendance_id
    )
    if existing:
        run.result.already_recorded += 1
    else:
        run.result.matched += 1


def _match_row(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    expected: int,
    target_id: str,
    reason: str | None,
) -> None:
    check_row(record, expected, QUEUE_STATES)
    if record.event_time is None:
        raise RowSkipped("wrong_state")
    # Only the same start minute links; any other attendance that day never blocks.
    existing = same_minute_attendance(run, target_id, record)
    _attach(run, record, expected=expected, target_id=target_id, reason=reason, existing=existing)


def _match_group(
    run: ActionRun, target_id: str, rows: Sequence[RowRef], reason: str | None
) -> None:
    records = load_records(run.db, run.centre_id, [ref.record_id for ref in rows])
    for ref in rows:
        run_row(
            run,
            ref.record_id,
            records.get(ref.record_id),
            partial(_match_row, run, expected=ref.row_version, target_id=target_id, reason=reason),
        )


def match_groups(
    db: Session,
    *,
    centre_id: str,
    groups: Sequence[tuple[str, Sequence[RowRef]]],
    actor_id: str,
    kind: str,
    reason: str | None = None,
    target_id: str | None = None,
) -> ActionResult:
    """One action over rows matched to different sevadars; target_id is for single-target kinds.

    A target outside the centre is refused before any action is written.
    """
    refused: list[SkippedRow] = []
    valid: list[tuple[str, Sequence[RowRef]]] = []
    for group_target, rows in groups:
        if _target_in_centre(db, centre_id, group_target):
            valid.append((group_target, rows))
        else:
            refused.extend(
                SkippedRow(record_id=ref.record_id, reason="target_not_in_centre") for ref in rows
            )
    if not valid:
        return ActionResult(skipped=refused)
    run = start_action(
        db, centre_id=centre_id, actor_id=actor_id, kind=kind, reason=reason, target_id=target_id
    )
    for group_target, rows in valid:
        _match_group(run, group_target, rows, reason)
    result = finish_action(run)
    result.skipped = [*refused, *result.skipped]
    return result


def match_records(
    db: Session,
    *,
    centre_id: str,
    target_id: str,
    rows: Sequence[RowRef],
    actor_id: str,
    kind: str,
    reason: str | None = None,
) -> ActionResult:
    """Match rows to one sevadar of the centre, whatever the sevadar's status."""
    return match_groups(
        db,
        centre_id=centre_id,
        groups=[(target_id, rows)],
        actor_id=actor_id,
        kind=kind,
        reason=reason,
        target_id=target_id,
    )


# --- undo, delete, restore --------------------------------------------------------------------


def _reverse_match(
    run: ActionRun, record: AttendanceIntakeRecord, *, expected: int, reason: str | None
) -> AttendanceReconciliationDecision:
    """Record the UNDO, void the copy when this link is its last, reverse the link."""
    link = active_link(run, record.id)
    if link is None:
        raise RowSkipped("wrong_state")
    void_id = attendance_to_void(run, link)
    decision = add_decision(
        run,
        record,
        ReconciliationDecisionType.UNDO,
        expected=expected,
        reason=reason,
        previous=record.current_decision_id,
    )
    if void_id is not None:
        void_attendance(run, void_id)
    reverse_link(run, link)
    return decision


def _undo_row(
    run: ActionRun, record: AttendanceIntakeRecord, expected: int, reason: str | None
) -> None:
    check_row(record, expected, MATCHED_STATES)
    old_state = record.state
    decision = _reverse_match(run, record, expected=expected, reason=reason)
    state = queue_state(run, record.id)
    claim(
        run,
        record,
        expected=expected,
        from_states=(old_state,),
        state=state,
        decision_id=decision.id,
    )
    audit_decision(run, record.id, decision, old_state=old_state, new_state=state)
    run.result.undone += 1


def _required_text(value: str | None, refusal: str) -> str:
    text = (value or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail=refusal)
    return text


def undo_records(
    db: Session,
    *,
    centre_id: str,
    rows: Sequence[RowRef],
    actor_id: str,
    reason: str,
    kind: str = "UNDO",
) -> ActionResult:
    text = _required_text(
        reason,
        "The match was not undone: a reason is needed. Type why the match is wrong and try again.",
    )
    run = start_action(db, centre_id=centre_id, actor_id=actor_id, kind=kind, reason=text)
    records = load_records(db, centre_id, [ref.record_id for ref in rows])
    for ref in rows:
        run_row(
            run,
            ref.record_id,
            records.get(ref.record_id),
            partial(_undo_row, run, expected=ref.row_version, reason=text),
        )
    return finish_action(run)


def _delete_row(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    expected: int,
    reason: str,
    evidence: dict[str, str | None],
) -> None:
    """Reject the row; a matched row is undone first, so no active copy is left."""
    check_row(record, expected, DELETABLE_STATES)
    old_state = record.state
    undo = None
    if old_state in MATCHED_STATES:
        undo = _reverse_match(run, record, expected=expected, reason=reason)
    version = expected + 1 if undo else expected
    decision = add_decision(
        run,
        record,
        ReconciliationDecisionType.REJECTED,
        expected=version,
        reason=reason,
        previous=undo.id if undo else record.current_decision_id,
        # Restore puts an unreadable row back as INVALID, not into the queue.
        evidence={**evidence, "state_before": old_state.value},
    )
    claim(
        run,
        record,
        expected=expected,
        from_states=(old_state,),
        state=REJECTED,
        decision_id=decision.id,
        version_after=version + 1,
    )
    if undo is not None:
        audit_decision(run, record.id, undo, old_state=old_state, new_state=REJECTED)
    audit_decision(run, record.id, decision, old_state=old_state, new_state=REJECTED)
    run.result.deleted += 1


def delete_records(
    db: Session,
    *,
    centre_id: str,
    rows: Sequence[RowRef],
    actor_id: str,
    reason_code: DeleteReasonCode,
    reason_text: str | None,
    kind: str = "DELETE",
) -> ActionResult:
    text = (reason_text or "").strip()
    if reason_code == "OTHER":
        _required_text(
            text,
            "The check-ins were not deleted: a reason is needed for Other. "
            "Type the reason and try again.",
        )
    reason = text if reason_code == "OTHER" else reason_code
    evidence = {"reason_code": reason_code, "reason_text": text or None}
    run = start_action(db, centre_id=centre_id, actor_id=actor_id, kind=kind, reason=reason)
    records = load_records(db, centre_id, [ref.record_id for ref in rows])
    for ref in rows:
        run_row(
            run,
            ref.record_id,
            records.get(ref.record_id),
            partial(_delete_row, run, expected=ref.row_version, reason=reason, evidence=evidence),
        )
    return finish_action(run, extra=dict(evidence))


def _restored_state(run: ActionRun, record: AttendanceIntakeRecord) -> IntakeRecordState:
    rejected = run.db.get(AttendanceReconciliationDecision, record.current_decision_id or "")
    evidence = json.loads(rejected.evidence_snapshot_json) if rejected else {}
    if isinstance(evidence, dict) and evidence.get("state_before") == INVALID.value:
        return INVALID
    return queue_state(run, record.id)


def _restore_row(run: ActionRun, record: AttendanceIntakeRecord, expected: int) -> None:
    check_row(record, expected, (REJECTED,))
    state = _restored_state(run, record)
    decision = add_decision(
        run,
        record,
        ReconciliationDecisionType.UNDO,
        expected=expected,
        previous=record.current_decision_id,
    )
    claim(
        run,
        record,
        expected=expected,
        from_states=(REJECTED,),
        state=state,
        decision_id=decision.id,
    )
    audit_decision(run, record.id, decision, old_state=REJECTED, new_state=state)
    run.result.restored += 1


def restore_records(
    db: Session, *, centre_id: str, rows: Sequence[RowRef], actor_id: str
) -> ActionResult:
    run = start_action(db, centre_id=centre_id, actor_id=actor_id, kind="RESTORE")
    records = load_records(db, centre_id, [ref.record_id for ref in rows])
    for ref in rows:
        run_row(
            run,
            ref.record_id,
            records.get(ref.record_id),
            partial(_restore_row, run, expected=ref.row_version),
        )
    return finish_action(run)


# --- tag --------------------------------------------------------------------------------------


def _tag_row(run: ActionRun, record: AttendanceIntakeRecord, value: bool) -> None:
    check_row(record, record.row_version, QUEUE_STATES)
    update_tag(run, record, tag=(value, OPERATOR_TAG))
    run.result.tagged += 1


def set_tag(
    db: Session,
    *,
    centre_id: str,
    record_ids: Sequence[str],
    likely_contractor: bool,
    actor_id: str,
    kind: str = "TAG",
) -> ActionResult:
    """Mark or clear the likely-contractor tag; the earlier values are kept for undo."""
    run = start_action(db, centre_id=centre_id, actor_id=actor_id, kind=kind)
    records = load_records(db, centre_id, record_ids)
    wanted = (likely_contractor, OPERATOR_TAG)
    previous: dict[str, list[bool | str | None]] = {}
    for record_id in dict.fromkeys(record_ids):
        record = records.get(record_id)
        before: list[bool | str | None] = (
            [record.likely_contractor, record.likely_contractor_source] if record else []
        )
        if record is not None and record.state in QUEUE_STATES and tuple(before) == wanted:
            continue
        if run_row(run, record_id, record, partial(_tag_row, run, value=likely_contractor)):
            previous[record_id] = before
    return finish_action(run, extra={"likely_contractor": likely_contractor, "previous": previous})


# --- undo a whole action ----------------------------------------------------------------------


def _reject_again(
    run: ActionRun, record: AttendanceIntakeRecord, undo: AttendanceReconciliationDecision
) -> None:
    """Undo of a restore: reject the row again with the reason it had before."""
    rejected = run.db.get(AttendanceReconciliationDecision, undo.previous_decision_id or "")
    if rejected is None or rejected.decision != ReconciliationDecisionType.REJECTED:
        raise RowSkipped("wrong_state")
    expected = record.row_version
    check_row(record, expected, (*QUEUE_STATES, INVALID))
    old_state = record.state
    decision = add_decision(
        run,
        record,
        ReconciliationDecisionType.REJECTED,
        expected=expected,
        reason=rejected.reason,
        previous=record.current_decision_id,
        evidence=json.loads(rejected.evidence_snapshot_json),
    )
    claim(
        run,
        record,
        expected=expected,
        from_states=(old_state,),
        state=REJECTED,
        decision_id=decision.id,
    )
    audit_decision(run, record.id, decision, old_state=old_state, new_state=REJECTED)
    run.result.deleted += 1


def _undo_decision(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    decisions: dict[str, AttendanceReconciliationDecision],
) -> None:
    current = decisions.get(record.current_decision_id or "")
    if current is None:
        raise RowSkipped("wrong_state")
    if current.decision == ReconciliationDecisionType.MATCHED:
        _undo_row(run, record, record.row_version, ACTION_UNDONE_REASON)
    elif current.decision == ReconciliationDecisionType.REJECTED:
        _restore_row(run, record, record.row_version)
    elif current.decision == ReconciliationDecisionType.UNDO:
        _reject_again(run, record, current)
    else:
        raise RowSkipped("wrong_state")


def _undo_decisions(run: ActionRun, action_id: str) -> None:
    """Undo each row whose current decision is still one this action made."""
    decisions = run.db.exec(
        select(AttendanceReconciliationDecision)
        .where(AttendanceReconciliationDecision.action_id == action_id)
        .order_by(col(AttendanceReconciliationDecision.created_at))
    ).all()
    by_id = {decision.id: decision for decision in decisions}
    record_ids = list(dict.fromkeys(decision.intake_record_id for decision in decisions))
    for start in range(0, len(record_ids), ID_CHUNK):
        chunk = record_ids[start : start + ID_CHUNK]
        records = load_records(run.db, run.centre_id, chunk)
        for record_id in chunk:
            run_row(
                run,
                record_id,
                records.get(record_id),
                partial(_undo_decision, run, decisions=by_id),
            )


def _restore_tag(
    run: ActionRun,
    record: AttendanceIntakeRecord,
    tag: tuple[bool, str | None],
    only_if: tuple[bool, str | None],
) -> None:
    update_tag(run, record, tag=tag, only_if=only_if)
    run.result.tagged += 1


def _undo_tags(run: ActionRun, action: AttendanceImportAction) -> None:
    """Put back the earlier tag of each row that still carries the tag this action set."""
    summary = json.loads(action.summary_json)
    set_to = (bool(summary.get("likely_contractor")), OPERATOR_TAG)
    previous: dict[str, list[bool | str | None]] = summary.get("previous", {})
    records = load_records(run.db, run.centre_id, previous)
    for record_id, (value, source) in previous.items():
        earlier = (bool(value), str(source) if source is not None else None)
        run_row(
            run,
            record_id,
            records.get(record_id),
            partial(_restore_tag, run, tag=earlier, only_if=set_to),
        )


def _mark_undone(db: Session, action: AttendanceImportAction, actor_id: str) -> None:
    now = utc_now()
    statement = (
        update(AttendanceImportAction)
        .where(
            col(AttendanceImportAction.id) == action.id,
            col(AttendanceImportAction.undone_at).is_(None),
        )
        .values(undone_at=now, undone_by=actor_id, updated_by=actor_id, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if db.execute(statement).rowcount != 1:
        raise HTTPException(status_code=409, detail=ALREADY_UNDONE)
    db.expire(action)


def undo_action(db: Session, *, action_id: str, actor_id: str) -> ActionResult:
    action = db.get(AttendanceImportAction, action_id, populate_existing=True)
    if action is None:
        raise HTTPException(
            status_code=404,
            detail="Undo was not done: this action was not found. Refresh the page.",
        )
    if action.kind in NOT_UNDOABLE_KINDS or action.undo_of_action_id is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Undo was not done: this action already undid earlier changes. "
                "Match or delete the check-ins again instead."
            ),
        )
    if action.undone_at is not None:
        raise HTTPException(status_code=409, detail=ALREADY_UNDONE)
    run = start_action(
        db, centre_id=action.centre_id, actor_id=actor_id, kind="UNDO_ACTION", undo_of=action_id
    )
    if action.kind in TAG_KINDS:
        _undo_tags(run, action)
    else:
        _undo_decisions(run, action_id)
    # An undo that changed no row leaves the action open, so it can be tried
    # again once the cause (for example a corrected attendance) is fixed.
    if run.changed:
        _mark_undone(db, action, actor_id)
    return finish_action(run)


def latest_action(db: Session, *, centre_id: str, actor_id: str) -> AttendanceImportAction | None:
    return db.exec(
        select(AttendanceImportAction)
        .where(
            AttendanceImportAction.centre_id == centre_id,
            AttendanceImportAction.actor_user_id == actor_id,
            col(AttendanceImportAction.undone_at).is_(None),
        )
        .order_by(
            col(AttendanceImportAction.created_at).desc(), col(AttendanceImportAction.id).desc()
        )
        .limit(1)
    ).first()


def list_actions(
    db: Session, *, centre_id: str, actor_id: str | None, limit: int
) -> list[AttendanceImportAction]:
    statement = select(AttendanceImportAction).where(AttendanceImportAction.centre_id == centre_id)
    if actor_id is not None:
        statement = statement.where(AttendanceImportAction.actor_user_id == actor_id)
    return list(
        db.exec(
            statement.order_by(
                col(AttendanceImportAction.created_at).desc(),
                col(AttendanceImportAction.id).desc(),
            ).limit(limit)
        ).all()
    )


# --- upload-time link (spec 6.5) --------------------------------------------------------------


def _sole_first_name_and_mobile(candidates: Sequence[RankedCandidate]) -> str | None:
    hits = [
        candidate.target_id
        for candidate in candidates
        if candidate.value_set == "raw"
        and {"first_name_exact", "mobile_exact"} <= set(candidate.signals)
    ]
    return hits[0] if len(hits) == 1 else None


def _link_found(
    run: ActionRun, record: AttendanceIntakeRecord, candidates: Sequence[RankedCandidate]
) -> bool:
    target_id = _sole_first_name_and_mobile(candidates)
    if target_id is None or record.state not in QUEUE_STATES or record.event_time is None:
        return False
    existing = same_minute_attendance(run, target_id, record)
    if existing is None:
        return False
    expected = record.row_version
    return run_row(
        run,
        record.id,
        record,
        partial(
            _attach,
            run,
            expected=expected,
            target_id=target_id,
            reason=UPLOAD_LINK_REASON,
            existing=existing,
        ),
    )


def link_already_recorded(
    db: Session,
    *,
    record: AttendanceIntakeRecord,
    candidates: Sequence[RankedCandidate],
    actor_id: str,
    action_id: str,
) -> bool:
    """Spec 6.5: link a row whose check-in is already in SIMS. Creates no attendance.

    Needs exactly one typed-value candidate with the same first name and mobile,
    and non-void attendance of that sevadar in the row's UTC minute (either
    reading of a time in the repeated daylight-saving hour).
    """
    run = ActionRun(
        db=db,
        action_id=action_id,
        centre_id=record.centre_id,
        actor_id=actor_id,
        tz=centre_timezone(db, record.centre_id),
    )
    return _link_found(run, record, candidates)


def link_upload_rows(
    db: Session, *, centre_id: str, record_ids: Sequence[str], actor_id: str
) -> int:
    """Run the spec 6.5 link over new upload rows as one UPLOAD_LINK action."""
    if not record_ids:
        return 0
    run = start_action(
        db,
        centre_id=centre_id,
        actor_id=actor_id,
        kind="UPLOAD_LINK",
        reason=UPLOAD_LINK_REASON,
    )
    for start in range(0, len(record_ids), ID_CHUNK):
        chunk = list(record_ids[start : start + ID_CHUNK])
        records = load_records(db, centre_id, chunk)
        for record_id, candidates in suggested_candidates(db, chunk).items():
            record = records.get(record_id)
            if record is not None:
                _link_found(run, record, candidates)
    # The upload settles its own batch state after its counts are final.
    finish_action(run, update_batches=False)
    return run.result.already_recorded
