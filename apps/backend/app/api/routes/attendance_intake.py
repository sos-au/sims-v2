"""Centre-scoped attendance intake and reconciliation workspace API."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from fastapi import File as FileParam
from sqlalchemy import func, or_
from sqlmodel import Session, SQLModel, col, select
from sqlmodel.sql.expression import SelectOfScalar

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.models.attendance_reconciliation import (
    ActionResult,
    AttendanceCsvImportForm,
    AttendanceDeleteCommand,
    AttendanceImportAction,
    AttendanceImportActionRead,
    AttendanceImportBatch,
    AttendanceImportBatchStatus,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceMatchCommand,
    AttendanceMatchingRunCommand,
    AttendanceReconciliationDecision,
    AttendanceRestoreCommand,
    AttendanceSubjectLink,
    AttendanceTagCommand,
    AttendanceUndoCommand,
    ImportRowRef,
    ImportUploadSummary,
    IntakeRecordState,
    MatchedSevadarRead,
    MatchingRunResult,
    TemporaryCardTransitionCommand,
)
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import attendance_import_actions as actions
from app.services import attendance_import_matcher as matcher
from app.services import attendance_reconciliation as reconciliation
from app.services.attendance_import_rows import ACTIVE_LINK, import_centre_id

router = APIRouter(prefix="/attendance-intake", tags=["attendance-intake"])


def _attendance_csv_form(
    db: SessionDep,
    source_revision: Annotated[str | None, Form(min_length=1, max_length=128)] = None,
    source_system: Annotated[str, Form(min_length=1, max_length=64)] = "attendance-csv",
    intent: Annotated[str, Form(min_length=1, max_length=64)] = "ATTENDANCE",
) -> AttendanceCsvImportForm:
    return AttendanceCsvImportForm(
        centre_id=import_centre_id(db),
        source_revision=source_revision,
        source_system=source_system,
        source_issuer="attendance-csv",
        intent=intent,
    )


class AttendanceImportBatchRead(SQLModel):
    id: str
    centre_id: str
    source_system: str
    source_issuer: str
    source_revision: str
    intent: str
    source_file_hash: str
    status: AttendanceImportBatchStatus
    row_count: int
    valid_count: int
    invalid_count: int
    submitted_at: datetime
    validated_at: datetime | None = None
    summary: ImportUploadSummary


class AttendanceIntakeRecordRead(SQLModel):
    id: str
    batch_id: str
    centre_id: str
    source_row_reference: str
    source_revision: str
    created_at: datetime
    raw_first_name: str | None
    raw_last_name: str | None
    raw_mobile: str | None
    raw_email: str | None
    raw_centre_location: str | None
    raw_vaccination_status: str | None
    raw_visitor_status: str | None
    raw_company_name: str | None
    raw_signed_declaration: str | None
    normalised_name: str | None
    normalised_mobile: str | None
    normalised_email: str | None
    corrected_first_name: str | None
    corrected_last_name: str | None
    corrected_mobile: str | None
    corrected_email: str | None
    person_key: str | None
    likely_contractor: bool
    likely_contractor_source: str | None
    event_time: datetime | None
    event_end_time: datetime | None
    state: IntakeRecordState
    row_version: int
    validation_warnings: list[str]
    candidates: list[dict[str, object]]
    matched_sevadar: MatchedSevadarRead | None
    link_created_attendance: bool | None
    delete_reason: str | None


def _upload_summary(batch: AttendanceImportBatch) -> ImportUploadSummary:
    stored = json.loads(batch.manifest_json).get("summary")
    return ImportUploadSummary(**stored) if isinstance(stored, dict) else ImportUploadSummary()


def _batch_read(batch: AttendanceImportBatch) -> AttendanceImportBatchRead:
    return AttendanceImportBatchRead(
        id=batch.id,
        centre_id=batch.centre_id,
        source_system=batch.source_system,
        source_issuer=batch.source_issuer,
        source_revision=batch.source_revision,
        intent=batch.intent,
        source_file_hash=batch.source_file_hash,
        status=batch.status,
        row_count=batch.row_count,
        valid_count=batch.valid_count,
        invalid_count=batch.invalid_count,
        submitted_at=batch.submitted_at,
        validated_at=batch.validated_at,
        summary=_upload_summary(batch),
    )


def _candidates_by_record(db: Session, ids: Sequence[str]) -> dict[str, list[dict[str, object]]]:
    rows = db.exec(
        select(AttendanceMatchCandidate)
        .where(col(AttendanceMatchCandidate.intake_record_id).in_(ids))
        .order_by(col(AttendanceMatchCandidate.score).desc())
    ).all()
    found: dict[str, list[dict[str, object]]] = {}
    for candidate in rows:
        found.setdefault(candidate.intake_record_id, []).append(
            {
                "target_kind": candidate.target_kind.value,
                "target_id": candidate.target_id,
                "score": candidate.score,
                "signals": json.loads(candidate.signals_json),
                "algorithm_version": candidate.algorithm_version,
                "value_set": candidate.value_set,
            }
        )
    return found


def _active_links(db: Session, ids: Sequence[str]) -> dict[str, AttendanceSubjectLink]:
    rows = db.exec(
        select(AttendanceSubjectLink).where(
            col(AttendanceSubjectLink.intake_record_id).in_(ids),
            AttendanceSubjectLink.state == ACTIVE_LINK,
        )
    ).all()
    return {link.intake_record_id: link for link in rows}


def _sevadar_reads(db: Session, ids: set[str]) -> dict[str, MatchedSevadarRead]:
    rows = db.exec(
        select(Sevadar.id, Sangat.first_name, Sangat.last_name, Sevadar.status)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(col(Sevadar.id).in_(ids))
    ).all()
    return {
        sevadar_id: MatchedSevadarRead(
            id=sevadar_id,
            display_name=" ".join(f"{first or ''} {last or ''}".split()),
            status=SevadarStatus(sevadar_status).value,
        )
        for sevadar_id, first, last, sevadar_status in rows
    }


def _delete_reasons(db: Session, records: Sequence[AttendanceIntakeRecord]) -> dict[str, str]:
    decision_ids = [
        record.current_decision_id
        for record in records
        if record.state == IntakeRecordState.REJECTED and record.current_decision_id
    ]
    if not decision_ids:
        return {}
    rows = db.exec(
        select(AttendanceReconciliationDecision.id, AttendanceReconciliationDecision.reason).where(
            col(AttendanceReconciliationDecision.id).in_(decision_ids)
        )
    ).all()
    return {decision_id: reason for decision_id, reason in rows if reason}


def _record_read(
    record: AttendanceIntakeRecord,
    candidates: list[dict[str, object]],
    link: AttendanceSubjectLink | None,
    sevadar: MatchedSevadarRead | None,
    delete_reason: str | None,
) -> AttendanceIntakeRecordRead:
    return AttendanceIntakeRecordRead.model_validate(
        record,
        update={
            "validation_warnings": json.loads(record.validation_warnings_json),
            "candidates": candidates,
            "matched_sevadar": sevadar,
            "link_created_attendance": link.created_attendance if link else None,
            "delete_reason": delete_reason,
        },
    )


def _record_reads(
    db: Session, records: Sequence[AttendanceIntakeRecord]
) -> list[AttendanceIntakeRecordRead]:
    """One page of rows with their candidates, active match and delete reason."""
    ids = [record.id for record in records]
    if not ids:
        return []
    candidates = _candidates_by_record(db, ids)
    links = _active_links(db, ids)
    sevadars = _sevadar_reads(db, {link.subject_id for link in links.values()})
    reasons = _delete_reasons(db, records)
    reads = []
    for record in records:
        link = links.get(record.id)
        reads.append(
            _record_read(
                record,
                candidates.get(record.id, []),
                link,
                sevadars.get(link.subject_id) if link else None,
                reasons.get(record.current_decision_id or ""),
            )
        )
    return reads


@router.post(
    "/batches",
    response_model=AttendanceImportBatchRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("attendance_import.upload"))],
)
def create_batch(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    form: Annotated[AttendanceCsvImportForm, Depends(_attendance_csv_form)],
    file: UploadFile = FileParam(...),
) -> AttendanceImportBatchRead:
    assert_centre_permission(access, "attendance_import.upload", form.centre_id)
    filename = file.filename or "attendance.csv"
    if not filename.casefold().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Attendance import must be a CSV file")
    raw_csv = file.file.read(25 * 1024 * 1024 + 1)
    return _batch_read(
        reconciliation.create_csv_import_batch(
            db,
            form=form,
            raw_csv=raw_csv,
            filename=filename,
            actor_id=current_user.id,
        )
    )


@router.get(
    "/batches",
    response_model=list[AttendanceImportBatchRead],
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def list_batches(
    *,
    db: SessionDep,
    access: CurrentAccess,
) -> list[AttendanceImportBatchRead]:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    batches = db.exec(
        select(AttendanceImportBatch)
        .where(AttendanceImportBatch.centre_id == centre_id)
        .order_by(AttendanceImportBatch.submitted_at.desc())
        .limit(100)
    ).all()
    return [_batch_read(batch) for batch in batches]


def _filter_records(
    statement: SelectOfScalar[AttendanceIntakeRecord],
    *,
    person_key: str | None,
    likely_contractor: str,
    visitor_status: str | None,
    event_from: datetime | None,
    event_to: datetime | None,
) -> SelectOfScalar[AttendanceIntakeRecord]:
    record = AttendanceIntakeRecord
    if person_key is not None:
        statement = statement.where(
            func.coalesce(func.nullif(record.person_key, ""), record.id) == person_key
        )
    if likely_contractor == "hide":
        statement = statement.where(col(record.likely_contractor).is_(False))
    elif likely_contractor == "only":
        statement = statement.where(col(record.likely_contractor).is_(True))
    if visitor_status is not None and visitor_status.strip():
        statement = statement.where(
            func.lower(func.trim(record.raw_visitor_status)) == visitor_status.strip().casefold()
        )
    if event_from is not None:
        statement = statement.where(col(record.event_time) >= event_from)
    if event_to is not None:
        statement = statement.where(col(record.event_time) <= event_to)
    return statement


@router.get(
    "/records",
    response_model=list[AttendanceIntakeRecordRead],
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def list_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    state: IntakeRecordState | None = None,
    batch_id: str | None = Query(default=None, max_length=36),
    search: str | None = Query(default=None, max_length=100),
    person_key: str | None = Query(default=None, max_length=64),
    likely_contractor: Literal["hide", "only", "all"] = "all",
    visitor_status: str | None = Query(default=None, max_length=64),
    event_from: datetime | None = None,
    event_to: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    after_created_at: datetime | None = Query(default=None),
    after_id: str | None = Query(default=None, max_length=36),
) -> list[AttendanceIntakeRecordRead]:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    if (after_created_at is None) != (after_id is None):
        raise HTTPException(
            status_code=422,
            detail="after_created_at and after_id must be supplied together",
        )
    statement = select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.centre_id == centre_id)
    if state is not None:
        statement = statement.where(AttendanceIntakeRecord.state == state)
    if batch_id is not None:
        statement = statement.where(AttendanceIntakeRecord.batch_id == batch_id)
    statement = _filter_records(
        statement,
        person_key=person_key,
        likely_contractor=likely_contractor,
        visitor_status=visitor_status,
        event_from=event_from,
        event_to=event_to,
    )
    if search and search.strip():
        if "attendance_import.read" not in access.permissions_for(centre_id):
            raise HTTPException(status_code=403, detail="Sensitive intake search is restricted")
        term = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                AttendanceIntakeRecord.raw_first_name.ilike(term),
                AttendanceIntakeRecord.raw_last_name.ilike(term),
                AttendanceIntakeRecord.source_row_reference.ilike(term),
            )
        )
    if after_created_at is not None and after_id is not None:
        statement = statement.where(
            (AttendanceIntakeRecord.created_at > after_created_at)
            | (
                (AttendanceIntakeRecord.created_at == after_created_at)
                & (AttendanceIntakeRecord.id > after_id)
            )
        )
    records = db.exec(
        statement.order_by(AttendanceIntakeRecord.created_at, AttendanceIntakeRecord.id).limit(
            limit
        )
    ).all()
    return _record_reads(db, records)


@router.get(
    "/records/{record_id}",
    response_model=AttendanceIntakeRecordRead,
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def get_record(
    *, db: SessionDep, access: CurrentAccess, record_id: str
) -> AttendanceIntakeRecordRead:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    if record.centre_id != centre_id:
        raise HTTPException(status_code=404, detail="Intake record not found")
    return _record_reads(db, [record])[0]


@router.post(
    "/matching/run",
    response_model=MatchingRunResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def run_import_matching(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceMatchingRunCommand,
) -> MatchingRunResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.match", centre_id)
    result = matcher.run_matching(
        db, centre_id=centre_id, record_ids=body.record_ids, actor_id=current_user.id
    )
    db.commit()
    return result


def _row_refs(rows: Sequence[ImportRowRef]) -> list[actions.RowRef]:
    return [actions.RowRef(record_id=row.record_id, row_version=row.row_version) for row in rows]


@router.post(
    "/records/{record_id}/match",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def match_record(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    record_id: str,
    body: AttendanceMatchCommand,
) -> ActionResult:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="The check-in was not matched: it was not found. Refresh the page.",
        )
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.match", centre_id)
    if record.centre_id != centre_id:
        raise HTTPException(
            status_code=404,
            detail="The check-in was not matched: it was not found. Refresh the page.",
        )
    result = actions.match_records(
        db,
        centre_id=centre_id,
        target_id=body.target_id,
        rows=[actions.RowRef(record_id=record_id, row_version=body.expected_row_version)],
        actor_id=current_user.id,
        kind="MATCH",
    )
    db.commit()
    return result


@router.post(
    "/records/undo",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def undo_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceUndoCommand,
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.match", centre_id)
    result = actions.undo_records(
        db,
        centre_id=centre_id,
        rows=_row_refs(body.rows),
        actor_id=current_user.id,
        reason=body.reason,
    )
    db.commit()
    return result


@router.post(
    "/records/delete",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.delete"))],
)
def delete_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceDeleteCommand,
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.delete", centre_id)
    result = actions.delete_records(
        db,
        centre_id=centre_id,
        rows=_row_refs(body.rows),
        actor_id=current_user.id,
        reason_code=body.reason_code,
        reason_text=body.reason_text,
    )
    db.commit()
    return result


@router.post(
    "/records/restore",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.delete"))],
)
def restore_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceRestoreCommand,
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.delete", centre_id)
    result = actions.restore_records(
        db, centre_id=centre_id, rows=_row_refs(body.rows), actor_id=current_user.id
    )
    db.commit()
    return result


@router.post(
    "/records/tag",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def tag_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceTagCommand,
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.match", centre_id)
    result = actions.set_tag(
        db,
        centre_id=centre_id,
        record_ids=body.record_ids,
        likely_contractor=body.likely_contractor,
        actor_id=current_user.id,
    )
    db.commit()
    return result


def _action_read(
    action: AttendanceImportAction, names: dict[str, MatchedSevadarRead]
) -> AttendanceImportActionRead:
    summary = json.loads(action.summary_json)
    counts = summary.get("counts", {})
    target = names.get(action.target_id or "")
    return AttendanceImportActionRead.model_validate(
        action,
        update={
            "target_name": target.display_name if target else None,
            "row_count": len(summary.get("record_ids", [])),
            "counts": {key: int(value) for key, value in counts.items()},
        },
    )


@router.get(
    "/actions",
    response_model=list[AttendanceImportActionRead],
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def list_actions(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    mine: bool = True,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[AttendanceImportActionRead]:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    found = actions.list_actions(
        db, centre_id=centre_id, actor_id=current_user.id if mine else None, limit=limit
    )
    names = _sevadar_reads(db, {action.target_id for action in found if action.target_id})
    return [_action_read(action, names) for action in found]


def _undo_permissions(kind: str) -> list[str]:
    needed = ["attendance_import.match"]
    if kind in actions.DELETE_KINDS:
        needed.append("attendance_import.delete")
    if kind.startswith("BULK_"):
        needed.append("attendance_import.bulk")
    return needed


@router.post(
    "/actions/{action_id}/undo",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def undo_import_action(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    action_id: str,
) -> ActionResult:
    action = db.get(AttendanceImportAction, action_id)
    if action is None:
        raise HTTPException(
            status_code=404,
            detail="Undo was not done: this action was not found. Refresh the page.",
        )
    centre_id = import_centre_id(db)
    for permission in _undo_permissions(action.kind):
        assert_centre_permission(access, permission, centre_id)
    if action.centre_id != centre_id:
        raise HTTPException(
            status_code=404,
            detail="Undo was not done: this action was not found. Refresh the page.",
        )
    result = actions.undo_action(db, action_id=action_id, actor_id=current_user.id)
    db.commit()
    return result


@router.post(
    "/temporary-cards/{assignment_id}/transition",
    response_model=dict[str, object],
    dependencies=[Depends(require_permission("temporary_profile.write"))],
)
def transition_temporary_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    assignment_id: str,
    body: TemporaryCardTransitionCommand,
) -> dict[str, object]:
    assert_centre_permission(access, "temporary_profile.write", body.centre_id)
    return reconciliation.transition_temporary_card(
        db, assignment_id=assignment_id, body=body, actor_id=current_user.id
    )
