"""Centre-scoped attendance intake and reconciliation workspace API."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from fastapi import File as FileParam
from sqlalchemy import or_
from sqlmodel import Session, SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.models.attendance_reconciliation import (
    AttendanceBulkApplyCommand,
    AttendanceBulkOperation,
    AttendanceBulkPreviewCommand,
    AttendanceCsvImportForm,
    AttendanceDecisionCommand,
    AttendanceImportBatch,
    AttendanceImportBatchStatus,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    IntakeRecordState,
    TemporaryCardTransitionCommand,
)
from app.services import attendance_reconciliation as reconciliation

router = APIRouter(prefix="/attendance-intake", tags=["attendance-intake"])


def _attendance_csv_form(
    centre_id: Annotated[str, Form(min_length=1, max_length=36)],
    source_revision: Annotated[str, Form(min_length=1, max_length=128)],
    source_system: Annotated[str, Form(min_length=1, max_length=64)] = "attendance-csv",
    intent: Annotated[str, Form(min_length=1, max_length=64)] = "ATTENDANCE",
) -> AttendanceCsvImportForm:
    return AttendanceCsvImportForm(
        centre_id=centre_id,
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
    event_time: datetime | None
    event_end_time: datetime | None
    state: IntakeRecordState
    row_version: int
    validation_warnings: list[str]
    candidates: list[dict[str, object]]


class AttendanceDecisionRead(SQLModel):
    id: str
    intake_record_id: str
    decision: str
    target_kind: str | None
    target_id: str | None
    row_version_after: int
    reason: str | None


class AttendanceBulkOperationRead(SQLModel):
    id: str
    centre_id: str
    status: str
    payload_hash: str
    expires_at: datetime
    result: dict[str, object] | None = None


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
    )


def _record_read(
    db: Session, record: AttendanceIntakeRecord, *, include_raw: bool
) -> AttendanceIntakeRecordRead:
    candidates = db.exec(
        select(AttendanceMatchCandidate)
        .where(AttendanceMatchCandidate.intake_record_id == record.id)
        .order_by(AttendanceMatchCandidate.score.desc())
    ).all()
    return AttendanceIntakeRecordRead(
        id=record.id,
        batch_id=record.batch_id,
        centre_id=record.centre_id,
        source_row_reference=record.source_row_reference,
        source_revision=record.source_revision,
        created_at=record.created_at,
        raw_first_name=record.raw_first_name if include_raw else None,
        raw_last_name=record.raw_last_name if include_raw else None,
        raw_mobile=record.raw_mobile if include_raw else None,
        raw_email=record.raw_email if include_raw else None,
        raw_centre_location=record.raw_centre_location if include_raw else None,
        raw_vaccination_status=record.raw_vaccination_status if include_raw else None,
        raw_visitor_status=record.raw_visitor_status if include_raw else None,
        raw_company_name=record.raw_company_name if include_raw else None,
        raw_signed_declaration=record.raw_signed_declaration if include_raw else None,
        normalised_name=record.normalised_name if include_raw else None,
        normalised_mobile=record.normalised_mobile if include_raw else None,
        normalised_email=record.normalised_email if include_raw else None,
        event_time=record.event_time,
        event_end_time=record.event_end_time,
        state=record.state,
        row_version=record.row_version,
        validation_warnings=json.loads(record.validation_warnings_json),
        candidates=(
            [
                {
                    "target_kind": candidate.target_kind.value,
                    "target_id": candidate.target_id,
                    "score": candidate.score,
                    "signals": json.loads(candidate.signals_json),
                    "algorithm_version": candidate.algorithm_version,
                }
                for candidate in candidates
            ]
            if include_raw
            else []
        ),
    )


def _operation_read(operation: AttendanceBulkOperation) -> AttendanceBulkOperationRead:
    return AttendanceBulkOperationRead(
        id=operation.id,
        centre_id=operation.centre_id,
        status=operation.status.value,
        payload_hash=operation.payload_hash,
        expires_at=operation.expires_at,
        result=json.loads(operation.result_json) if operation.result_json else None,
    )


def _has_raw_intake_access(access: CurrentAccess, centre_id: str) -> bool:
    """Raw intake evidence is restricted to existing attendance operators."""
    return "attendance.import" in access.permissions_for(centre_id)


@router.post(
    "/batches",
    response_model=AttendanceImportBatchRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def create_batch(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    form: Annotated[AttendanceCsvImportForm, Depends(_attendance_csv_form)],
    file: UploadFile = FileParam(...),
) -> AttendanceImportBatchRead:
    assert_centre_permission(access, "attendance.import", form.centre_id)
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
    dependencies=[Depends(require_permission("attendance.read"))],
)
def list_batches(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: Annotated[str, Query(min_length=1, max_length=36)],
) -> list[AttendanceImportBatchRead]:
    assert_centre_permission(access, "attendance.read", centre_id)
    batches = db.exec(
        select(AttendanceImportBatch)
        .where(AttendanceImportBatch.centre_id == centre_id)
        .order_by(AttendanceImportBatch.submitted_at.desc())
        .limit(100)
    ).all()
    return [_batch_read(batch) for batch in batches]


@router.get(
    "/records",
    response_model=list[AttendanceIntakeRecordRead],
    dependencies=[Depends(require_permission("attendance.read"))],
)
def list_records(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: Annotated[str, Query(min_length=1, max_length=36)],
    state: IntakeRecordState | None = None,
    batch_id: str | None = Query(default=None, max_length=36),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
    after_created_at: datetime | None = Query(default=None),
    after_id: str | None = Query(default=None, max_length=36),
) -> list[AttendanceIntakeRecordRead]:
    assert_centre_permission(access, "attendance.read", centre_id)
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
    if search and search.strip():
        if "attendance.import" not in access.permissions_for(centre_id):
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
    include_raw = _has_raw_intake_access(access, centre_id)
    return [_record_read(db, record, include_raw=include_raw) for record in records]


@router.get(
    "/records/{record_id}",
    response_model=AttendanceIntakeRecordRead,
    dependencies=[Depends(require_permission("attendance.read"))],
)
def get_record(
    *, db: SessionDep, access: CurrentAccess, record_id: str
) -> AttendanceIntakeRecordRead:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    assert_centre_permission(access, "attendance.read", record.centre_id)
    return _record_read(db, record, include_raw=_has_raw_intake_access(access, record.centre_id))


@router.post(
    "/records/{record_id}/decision",
    response_model=AttendanceDecisionRead,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def decide_record(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    record_id: str,
    body: AttendanceDecisionCommand,
) -> AttendanceDecisionRead:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    assert_centre_permission(access, "attendance.import", record.centre_id)
    decision = reconciliation.decide_record(
        db, record_id=record_id, body=body, actor_id=current_user.id
    )
    return AttendanceDecisionRead(
        id=decision.id,
        intake_record_id=decision.intake_record_id,
        decision=decision.decision.value,
        target_kind=decision.target_kind.value if decision.target_kind else None,
        target_id=decision.target_id,
        row_version_after=decision.row_version_after,
        reason=decision.reason,
    )


@router.post(
    "/records/{record_id}/publish",
    response_model=dict[str, object],
    dependencies=[Depends(require_permission("attendance.import"))],
)
def publish_record(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, record_id: str
) -> dict[str, object]:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    assert_centre_permission(access, "attendance.import", record.centre_id)
    return reconciliation.publish_record(db, record_id=record_id, actor_id=current_user.id)


@router.post(
    "/bulk/preview",
    response_model=AttendanceBulkOperationRead,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def preview_bulk(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceBulkPreviewCommand,
) -> AttendanceBulkOperationRead:
    assert_centre_permission(access, "attendance.import", body.centre_id)
    return _operation_read(
        reconciliation.preview_bulk_assignment(db, body=body, actor_id=current_user.id)
    )


@router.post(
    "/bulk/apply",
    response_model=AttendanceBulkOperationRead,
    dependencies=[Depends(require_permission("attendance.import"))],
)
def apply_bulk(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AttendanceBulkApplyCommand,
) -> AttendanceBulkOperationRead:
    operation = db.get(AttendanceBulkOperation, body.operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Bulk operation not found")
    assert_centre_permission(access, "attendance.import", operation.centre_id)
    return _operation_read(
        reconciliation.apply_bulk_assignment(db, body=body, actor_id=current_user.id)
    )


@router.post(
    "/temporary-cards/{assignment_id}/transition",
    response_model=dict[str, object],
    dependencies=[Depends(require_permission("attendance.import"))],
)
def transition_temporary_card(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    assignment_id: str,
    body: TemporaryCardTransitionCommand,
) -> dict[str, object]:
    assert_centre_permission(access, "attendance.import", body.centre_id)
    return reconciliation.transition_temporary_card(
        db, assignment_id=assignment_id, body=body, actor_id=current_user.id
    )
