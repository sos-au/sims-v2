"""Import actions: match, undo, rematch, delete, restore, tag and the upload-time link."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session, col, select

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
    AttendanceImportBatchCreate,
    AttendanceImportBatchStatus,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceReconciliationDecision,
    AttendanceSubjectLink,
    IntakeRecordState,
)
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.check_in import CheckInRule, CheckInRuleType
from app.models.database_centre import DatabaseCentre
from app.models.role_enum import Role, permission_id
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import attendance_reconciliation
from app.services.attendance_import_actions import (
    RowRef,
    delete_records,
    latest_action,
    link_already_recorded,
    match_records,
    restore_records,
    set_tag,
    undo_action,
    undo_records,
)
from app.services.attendance_import_matcher import RankedCandidate
from app.services.attendance_review import manual_entries_today
from app.services.seva_service import assert_no_open_attendance_before_status_change
from app.services.sevadar_attendance_report import build_sevadar_attendance_report

API = "/api/v1"
MELBOURNE = ZoneInfo("Australia/Melbourne")
MOBILE = "0400 000 001"
# 8:00 pm in Melbourne, so the business day is 05 Mar 2024.
CHECK_IN = datetime(2024, 3, 5, 9, 0, tzinfo=UTC)
CSV_HEADER = (
    "ID,first name,last name,phone number,center location,checkin time,checkout time,"
    "email address,vaccination status,visitor status,company name,signed declaration"
)


# --- world ------------------------------------------------------------------------------------


def _admin(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(user)
    session.flush()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    session.commit()
    return user


def _world(session: Session) -> tuple[Centre, str]:
    centre = Centre(
        name="Actions Centre",
        code=f"ACT-{new_uuid()[-8:].upper()}",
        state="VIC",
        timezone="Australia/Melbourne",
    )
    session.add(centre)
    session.commit()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    return centre, _admin(session, f"actions-{new_uuid()[:8]}").id


def _sevadar(
    session: Session,
    centre_id: str,
    first: str = "Asha",
    last: str = "Singh",
    *,
    mobile: str | None = MOBILE,
    status: SevadarStatus = SevadarStatus.ACTIVE,
) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first, last_name=last, mobile=mobile)
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=status)
    session.add(sevadar)
    session.commit()
    return sevadar


def _row(
    ref: str,
    *,
    at: datetime = CHECK_IN,
    end: datetime | None = None,
    first: str = "Asha",
    last: str = "Singh",
    mobile: str = MOBILE,
    visitor: str | None = None,
) -> AttendanceImportRow:
    return AttendanceImportRow(
        source_row_reference=ref,
        first_name=first,
        last_name=last,
        mobile=mobile,
        visitor_status=visitor,
        event_time=at,
        event_end_time=end,
        logical_event_key=f"{ref}@{at:%Y-%m-%dT%H:%MZ}",
    )


def _upload(
    session: Session, centre_id: str, actor_id: str, rows: list[AttendanceImportRow]
) -> list[AttendanceIntakeRecord]:
    batch = attendance_reconciliation.create_import_batch(
        session,
        body=AttendanceImportBatchCreate(
            centre_id=centre_id,
            source_system="actions-test",
            source_issuer="actions-test",
            source_revision=new_uuid(),
            rows=rows,
        ),
        actor_id=actor_id,
    )
    return _batch_records(session, batch.id)


def _batch_records(session: Session, batch_id: str) -> list[AttendanceIntakeRecord]:
    return list(
        session.exec(
            select(AttendanceIntakeRecord)
            .where(AttendanceIntakeRecord.batch_id == batch_id)
            .order_by(col(AttendanceIntakeRecord.source_row_reference))
            .execution_options(populate_existing=True)
        ).all()
    )


def _attendance(
    session: Session,
    sevadar: Sevadar,
    centre_id: str,
    start: datetime,
    end: datetime | None = None,
    source: AttendanceSource = AttendanceSource.MANUAL,
) -> SevadarAttendance:
    row = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre_id,
        start_time=start,
        event_time=start,
        end_time=end,
        event_end_time=end,
        business_day=start.astimezone(MELBOURNE).date(),
        source=source,
        capture_method=AttendanceCaptureMethod.MANUAL_ENTRY,
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        recorded_at=start,
    )
    session.add(row)
    session.commit()
    return row


def _refs(records: Sequence[AttendanceIntakeRecord]) -> list[RowRef]:
    return [RowRef(record.id, record.row_version) for record in records]


def _fresh(session: Session, record: AttendanceIntakeRecord) -> AttendanceIntakeRecord:
    found = session.get(AttendanceIntakeRecord, record.id, populate_existing=True)
    assert found is not None
    return found


def _links(session: Session, record_id: str) -> list[AttendanceSubjectLink]:
    return list(
        session.exec(
            select(AttendanceSubjectLink)
            .where(AttendanceSubjectLink.intake_record_id == record_id)
            .order_by(col(AttendanceSubjectLink.created_at))
            .execution_options(populate_existing=True)
        ).all()
    )


def _rows_of(session: Session, sevadar_id: str) -> list[SevadarAttendance]:
    return list(
        session.exec(
            select(SevadarAttendance)
            .where(SevadarAttendance.sevadar_id == sevadar_id)
            .order_by(col(SevadarAttendance.created_at))
            .execution_options(populate_existing=True)
        ).all()
    )


def _live(session: Session, sevadar_id: str) -> list[SevadarAttendance]:
    return [row for row in _rows_of(session, sevadar_id) if row.deleted_at is None]


def _match(
    session: Session,
    centre_id: str,
    sevadar: Sevadar,
    records: Sequence[AttendanceIntakeRecord],
    actor_id: str,
    kind: str = "MATCH",
) -> ActionResult:
    result = match_records(
        session,
        centre_id=centre_id,
        target_id=sevadar.id,
        rows=_refs(records),
        actor_id=actor_id,
        kind=kind,
    )
    session.commit()
    return result


def _undo(
    session: Session, centre_id: str, records: Sequence[AttendanceIntakeRecord], actor_id: str
) -> ActionResult:
    fresh = [_fresh(session, record) for record in records]
    result = undo_records(
        session, centre_id=centre_id, rows=_refs(fresh), actor_id=actor_id, reason="Wrong person"
    )
    session.commit()
    return result


def _skips(result: ActionResult) -> list[tuple[str, str]]:
    return [(row.record_id, row.reason) for row in result.skipped]


# --- match ------------------------------------------------------------------------------------


@pytest.mark.integration
def test_match_allows_inactive_and_blocked_sevadar(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    closed = _sevadar(migrated_session, centre.id, status=SevadarStatus.CLOSED)
    blocked = _sevadar(migrated_session, centre.id, "Ravi", "Bedi", status=SevadarStatus.BLOCKED)
    first, second = _upload(
        migrated_session, centre.id, actor_id, [_row("1"), _row("2", first="Ravi", last="Bedi")]
    )

    assert _match(migrated_session, centre.id, closed, [first], actor_id).matched == 1
    assert _match(migrated_session, centre.id, blocked, [second], actor_id).matched == 1
    assert len(_live(migrated_session, closed.id)) == 1
    assert len(_live(migrated_session, blocked.id)) == 1


@pytest.mark.integration
def test_match_same_minute_links_existing_without_new_row(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    # Added after the upload, so the upload-time link (spec 6.5) does not take the row first.
    existing = _attendance(migrated_session, sevadar, centre.id, CHECK_IN + timedelta(seconds=40))

    result = _match(migrated_session, centre.id, sevadar, [record], actor_id)

    assert (result.matched, result.already_recorded) == (0, 1)
    assert _fresh(migrated_session, record).state == IntakeRecordState.ALREADY_RECORDED
    [link] = _links(migrated_session, record.id)
    assert (link.state, link.created_attendance, link.attendance_id) == (
        "ACTIVE",
        False,
        existing.id,
    )
    assert [row.id for row in _rows_of(migrated_session, sevadar.id)] == [existing.id]


@pytest.mark.integration
def test_match_same_day_other_minute_adds_row_even_when_overlapping(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    _attendance(
        migrated_session,
        sevadar,
        centre.id,
        CHECK_IN - timedelta(hours=1),
        CHECK_IN + timedelta(hours=2),
    )
    [record] = _upload(
        migrated_session, centre.id, actor_id, [_row("1", end=CHECK_IN + timedelta(hours=1))]
    )

    result = _match(migrated_session, centre.id, sevadar, [record], actor_id)

    assert (result.matched, result.already_recorded) == (1, 0)
    assert _fresh(migrated_session, record).state == IntakeRecordState.PUBLISHED
    days = {row.business_day for row in _live(migrated_session, sevadar.id)}
    assert len(_live(migrated_session, sevadar.id)) == 2
    assert len(days) == 1


@pytest.mark.integration
def test_match_without_checkout_is_not_an_open_session(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    open_row = _attendance(migrated_session, sevadar, centre.id, CHECK_IN - timedelta(hours=1))
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])

    result = _match(migrated_session, centre.id, sevadar, [record], actor_id)

    assert result.matched == 1
    [copied] = [row for row in _live(migrated_session, sevadar.id) if row.id != open_row.id]
    assert copied.end_time == copied.start_time == CHECK_IN
    assert copied.event_end_time is None
    assert copied.source == AttendanceSource.IMPORT


@pytest.mark.integration
def test_matched_old_row_does_not_block_status_change(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    old = datetime(2022, 3, 5, 9, 0, tzinfo=UTC)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1", at=old)])
    assert _match(migrated_session, centre.id, sevadar, [record], actor_id).matched == 1

    assert_no_open_attendance_before_status_change(
        migrated_session, sevadar.id, SevadarStatus.CLOSED
    )


@pytest.mark.integration
def test_match_with_checkout_copies_it_to_both_columns(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    checkout = CHECK_IN + timedelta(hours=3)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1", end=checkout)])

    _match(migrated_session, centre.id, sevadar, [record], actor_id)

    [copied] = _live(migrated_session, sevadar.id)
    assert copied.end_time == copied.event_end_time == checkout
    assert copied.business_day == CHECK_IN.astimezone(MELBOURNE).date()
    assert copied.seva_area_id is None
    assert copied.corrects_attendance_id is None


@pytest.mark.integration
def test_double_match_creates_one_attendance(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    refs = _refs([record])

    first = match_records(
        migrated_session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=refs,
        actor_id=actor_id,
        kind="MATCH",
    )
    migrated_session.commit()
    second = match_records(
        migrated_session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=refs,
        actor_id=actor_id,
        kind="MATCH",
    )
    migrated_session.commit()

    assert first.matched == 1
    assert (second.matched, second.action_id) == (0, None)
    assert _skips(second) == [(record.id, "changed")]
    assert len(_rows_of(migrated_session, sevadar.id)) == 1
    assert len(_links(migrated_session, record.id)) == 1


@pytest.mark.integration
def test_match_ignores_active_seva_rule(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    migrated_session.add(
        CheckInRule(
            centre_id=centre.id, rule_type=CheckInRuleType.REQUIRED_ACTIVE_SEVA, is_active=True
        )
    )
    migrated_session.commit()
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])

    assert _match(migrated_session, centre.id, sevadar, [record], actor_id).matched == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.PUBLISHED


@pytest.mark.integration
def test_import_rows_do_not_count_toward_manual_cap(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)

    today = datetime.now(MELBOURNE).date()
    assert len(_live(migrated_session, sevadar.id)) == 1
    assert manual_entries_today(migrated_session, actor_id=actor_id, today=today, tz=MELBOURNE) == 0


# --- undo and rematch -------------------------------------------------------------------------


@pytest.mark.integration
def test_undo_voids_created_attendance_and_reopens_row(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)

    result = _undo(migrated_session, centre.id, [record], actor_id)

    assert result.undone == 1
    [attendance] = _rows_of(migrated_session, sevadar.id)
    assert attendance.deleted_at is not None
    assert attendance.void_reason == "Import match undone"
    [link] = _links(migrated_session, record.id)
    assert link.state == "REVERSED"
    assert _fresh(migrated_session, record).state == IntakeRecordState.SUGGESTIONS_READY


@pytest.mark.integration
def test_undo_already_recorded_never_voids_existing_attendance(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    existing = _attendance(migrated_session, sevadar, centre.id, CHECK_IN)
    _match(migrated_session, centre.id, sevadar, [record], actor_id)

    result = _undo(migrated_session, centre.id, [record], actor_id)

    assert result.undone == 1
    assert [row.id for row in _live(migrated_session, sevadar.id)] == [existing.id]
    assert _links(migrated_session, record.id)[0].state == "REVERSED"
    assert _fresh(migrated_session, record).state == IntakeRecordState.SUGGESTIONS_READY


@pytest.mark.integration
def test_rematch_after_undo_creates_new_row_and_keeps_void_history(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)
    _undo(migrated_session, centre.id, [record], actor_id)

    result = _match(
        migrated_session, centre.id, sevadar, [_fresh(migrated_session, record)], actor_id
    )

    assert result.matched == 1
    void_row, new_row = _rows_of(migrated_session, sevadar.id)
    assert void_row.deleted_at is not None
    assert new_row.deleted_at is None
    assert new_row.corrects_attendance_id is None
    links = _links(migrated_session, record.id)
    assert [link.state for link in links] == ["REVERSED", "ACTIVE"]
    assert links[1].attendance_id == new_row.id


@pytest.mark.integration
def test_undo_of_one_double_scan_keeps_shared_attendance(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    first, second = _upload(migrated_session, centre.id, actor_id, [_row("1"), _row("2")])
    result = _match(migrated_session, centre.id, sevadar, [first, second], actor_id)
    assert (result.matched, result.already_recorded) == (1, 1)

    undone = _undo(migrated_session, centre.id, [first], actor_id)

    assert undone.undone == 1
    [shared] = _rows_of(migrated_session, sevadar.id)
    assert shared.deleted_at is None
    assert _links(migrated_session, first.id)[0].state == "REVERSED"
    [kept] = _links(migrated_session, second.id)
    assert (kept.state, kept.attendance_id) == ("ACTIVE", shared.id)
    assert _fresh(migrated_session, second).state == IntakeRecordState.ALREADY_RECORDED


@pytest.mark.integration
def test_undo_of_last_link_voids_import_created_attendance(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    first, second = _upload(migrated_session, centre.id, actor_id, [_row("1"), _row("2")])
    _match(migrated_session, centre.id, sevadar, [first, second], actor_id)
    _undo(migrated_session, centre.id, [first], actor_id)

    result = _undo(migrated_session, centre.id, [second], actor_id)

    assert result.undone == 1
    [shared] = _rows_of(migrated_session, sevadar.id)
    assert shared.deleted_at is not None
    assert shared.void_reason == "Import match undone"
    assert _fresh(migrated_session, second).state == IntakeRecordState.SUGGESTIONS_READY


# --- attendance changed on the sevadar's record -----------------------------------------------

REVERSE_OPS = ("undo", "delete", "undo_action")


def _void(session: Session, row: SevadarAttendance) -> None:
    row.deleted_at = datetime.now(UTC)
    row.void_reason = "Voided by an admin"
    session.commit()


def _correct(
    session: Session, sevadar: Sevadar, centre_id: str, row: SevadarAttendance, minutes: int
) -> SevadarAttendance:
    """What a correction on the sevadar's record does (routes/attendance.py correct)."""
    start = CHECK_IN + timedelta(minutes=minutes)
    replacement = _attendance(session, sevadar, centre_id, start, start + timedelta(hours=1))
    replacement.corrects_attendance_id = row.id
    row.deleted_at = datetime.now(UTC)
    row.superseded_by_id = replacement.id
    session.commit()
    return replacement


def _change_copy(session: Session, sevadar: Sevadar, centre_id: str, state: str) -> None:
    [copy] = _rows_of(session, sevadar.id)
    if state == "voided":
        _void(session, copy)
        return
    if state == "missing":
        session.delete(copy)
        session.commit()
        return
    latest = _correct(session, sevadar, centre_id, copy, 5)
    if state == "corrected_twice":
        _correct(session, sevadar, centre_id, latest, 10)
    if state == "corrected_then_voided":
        _void(session, latest)


def _attendance_snapshot(session: Session, sevadar_id: str) -> list[tuple[object, ...]]:
    return [
        (row.id, row.deleted_at, row.void_reason, row.superseded_by_id)
        for row in _rows_of(session, sevadar_id)
    ]


def _reverse(
    session: Session, op: str, centre_id: str, record: AttendanceIntakeRecord, actor_id: str
) -> ActionResult:
    fresh = _fresh(session, record)
    if op == "undo":
        result = undo_records(
            session, centre_id=centre_id, rows=_refs([fresh]), actor_id=actor_id, reason="Wrong"
        )
    elif op == "delete":
        result = delete_records(
            session,
            centre_id=centre_id,
            rows=_refs([fresh]),
            actor_id=actor_id,
            reason_code="CONTRACTOR",
            reason_text=None,
        )
    else:
        assert fresh.current_decision_id is not None
        decision = session.get(AttendanceReconciliationDecision, fresh.current_decision_id)
        assert decision is not None and decision.action_id is not None
        result = undo_action(session, action_id=decision.action_id, actor_id=actor_id)
    session.commit()
    return result


@pytest.mark.integration
@pytest.mark.parametrize("op", REVERSE_OPS)
@pytest.mark.parametrize("state", ["voided", "missing", "corrected_then_voided"])
def test_reverse_proceeds_when_copy_no_longer_counts(
    migrated_session: Session, op: str, state: str
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)
    _change_copy(migrated_session, sevadar, centre.id, state)
    before = _attendance_snapshot(migrated_session, sevadar.id)

    result = _reverse(migrated_session, op, centre.id, record, actor_id)

    assert _skips(result) == []
    assert (result.deleted if op == "delete" else result.undone) == 1
    assert _attendance_snapshot(migrated_session, sevadar.id) == before
    assert [link.state for link in _links(migrated_session, record.id)] == ["REVERSED"]
    expected = IntakeRecordState.REJECTED if op == "delete" else IntakeRecordState.SUGGESTIONS_READY
    assert _fresh(migrated_session, record).state == expected


@pytest.mark.integration
@pytest.mark.parametrize("op", REVERSE_OPS)
@pytest.mark.parametrize("state", ["corrected", "corrected_twice"])
def test_reverse_refuses_when_copy_was_corrected(
    migrated_session: Session, op: str, state: str
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)
    _change_copy(migrated_session, sevadar, centre.id, state)
    before = _attendance_snapshot(migrated_session, sevadar.id)
    version = _fresh(migrated_session, record).row_version

    result = _reverse(migrated_session, op, centre.id, record, actor_id)

    assert _skips(result) == [(record.id, "attendance_corrected")]
    assert (result.undone, result.deleted, result.action_id) == (0, 0, None)
    assert _attendance_snapshot(migrated_session, sevadar.id) == before
    assert [link.state for link in _links(migrated_session, record.id)] == ["ACTIVE"]
    fresh = _fresh(migrated_session, record)
    assert (fresh.state, fresh.row_version) == (IntakeRecordState.PUBLISHED, version)


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_corrected_match_undoes_after_void_on_the_sevadar_record(
    authz_client, session: Session
) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    _match(session, centre.id, sevadar, [record], admin_id)
    authz_client.set_user(session.get(User, admin_id))
    [copy] = _rows_of(session, sevadar.id)
    corrected = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{copy.id}/correct",
        json={
            "reason": "Wrong start time",
            "start_time": "2024-03-05T09:05:00Z",
            "end_time": "2024-03-05T10:00:00Z",
        },
    )
    assert corrected.status_code == 200, corrected.text

    def undo() -> dict:
        fresh = _fresh(session, record)
        response = authz_client.post(
            f"{API}/attendance-intake/records/undo",
            json={
                "rows": [{"record_id": fresh.id, "row_version": fresh.row_version}],
                "reason": "Wrong person",
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    refused = undo()
    assert refused["skipped"] == [{"record_id": record.id, "reason": "attendance_corrected"}]
    voided = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{corrected.json()['id']}/void",
        json={"reason": "Not this sevadar"},
    )
    assert voided.status_code == 200, voided.text

    assert undo()["undone"] == 1
    assert [link.state for link in _links(session, record.id)] == ["REVERSED"]
    assert _attendance_list(authz_client, sevadar)["summary"]["total_sessions"] == 0


# --- delete and restore -----------------------------------------------------------------------


@pytest.mark.integration
def test_delete_published_row_undoes_match_first(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, sevadar, [record], actor_id)

    result = delete_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([_fresh(migrated_session, record)]),
        actor_id=actor_id,
        reason_code="CONTRACTOR",
        reason_text=None,
    )
    migrated_session.commit()

    assert result.deleted == 1
    fresh = _fresh(migrated_session, record)
    assert fresh.state == IntakeRecordState.REJECTED
    decision = migrated_session.get(AttendanceReconciliationDecision, fresh.current_decision_id)
    assert decision is not None
    assert decision.reason == "CONTRACTOR"
    [attendance] = _rows_of(migrated_session, sevadar.id)
    assert attendance.deleted_at is not None
    assert _links(migrated_session, record.id)[0].state == "REVERSED"
    audits = migrated_session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == record.id,
            AuditLog.action == "attendance.import.decision",
            AuditLog.correlation_id == result.action_id,
        )
    ).all()
    # Audit values are stored as text, so read the decision word from it.
    decisions = sorted(
        re.findall(r"'decision': '(\w+)'", " ".join(a.new_value or "" for a in audits))
    )
    assert decisions == ["REJECTED", "UNDO"]


@pytest.mark.integration
def test_invalid_row_can_be_deleted_and_restored(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    invalid = _row("1")
    invalid.parser_warnings = ["missing_checkin_time"]
    [record] = _upload(migrated_session, centre.id, actor_id, [invalid])
    assert record.state == IntakeRecordState.INVALID

    deleted = delete_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([record]),
        actor_id=actor_id,
        reason_code="TEST_OR_JUNK",
        reason_text=None,
    )
    migrated_session.commit()
    assert deleted.deleted == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.REJECTED
    restored = restore_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([_fresh(migrated_session, record)]),
        actor_id=actor_id,
    )
    migrated_session.commit()

    assert restored.restored == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.INVALID
    # Undo of the restore rejects the row again; restoring it once more still gives INVALID.
    assert restored.action_id is not None
    undone = undo_action(migrated_session, action_id=restored.action_id, actor_id=actor_id)
    migrated_session.commit()
    assert undone.deleted == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.REJECTED
    again = restore_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([_fresh(migrated_session, record)]),
        actor_id=actor_id,
    )
    migrated_session.commit()
    assert again.restored == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.INVALID


@pytest.mark.integration
def test_delete_other_needs_reason_text(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])

    with pytest.raises(HTTPException) as error:
        delete_records(
            migrated_session,
            centre_id=centre.id,
            rows=_refs([record]),
            actor_id=actor_id,
            reason_code="OTHER",
            reason_text="  ",
        )

    assert error.value.status_code == 422
    assert "reason" in error.value.detail
    assert _fresh(migrated_session, record).state != IntakeRecordState.REJECTED


@pytest.mark.integration
def test_restore_returns_row_to_queue(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    delete_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([record]),
        actor_id=actor_id,
        reason_code="OTHER",
        reason_text="Visitor from another centre",
    )
    migrated_session.commit()
    deleted = _fresh(migrated_session, record)
    assert deleted.state == IntakeRecordState.REJECTED

    result = restore_records(
        migrated_session, centre_id=centre.id, rows=_refs([deleted]), actor_id=actor_id
    )
    migrated_session.commit()

    assert result.restored == 1
    assert _fresh(migrated_session, record).state == IntakeRecordState.SUGGESTIONS_READY


# --- whole actions ----------------------------------------------------------------------------


@pytest.mark.integration
def test_undo_action_reverts_only_rows_still_in_action_state(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    records = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(3)],
    )
    matched = _match(migrated_session, centre.id, sevadar, records, actor_id)
    _undo(migrated_session, centre.id, [records[0]], actor_id)

    assert matched.action_id is not None
    result = undo_action(migrated_session, action_id=matched.action_id, actor_id=actor_id)
    migrated_session.commit()

    assert result.undone == 2
    assert _skips(result) == [(records[0].id, "wrong_state")]
    assert _live(migrated_session, sevadar.id) == []
    action = migrated_session.get(AttendanceImportAction, matched.action_id, populate_existing=True)
    assert action is not None
    assert action.undone_at is not None
    assert action.undone_by == actor_id
    with pytest.raises(HTTPException) as again:
        undo_action(migrated_session, action_id=matched.action_id, actor_id=actor_id)
    assert again.value.status_code == 409


@pytest.mark.integration
def test_tag_undo_restores_previous_values(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    plain, contractor, later = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [
            _row("1", first="Neha", last="Grewal", mobile="0433 000 111"),
            _row("2", first="Tom", last="Courier", mobile="0499 000 009", visitor="CONTRACTOR"),
            _row("3", first="Ann", last="Parcel", mobile="0499 000 010"),
        ],
    )
    assert (contractor.likely_contractor, contractor.likely_contractor_source) == (True, "AUTO")
    tagged = set_tag(
        migrated_session,
        centre_id=centre.id,
        record_ids=[plain.id, contractor.id, later.id],
        likely_contractor=True,
        actor_id=actor_id,
    )
    migrated_session.commit()
    set_tag(
        migrated_session,
        centre_id=centre.id,
        record_ids=[later.id],
        likely_contractor=False,
        actor_id=actor_id,
    )
    migrated_session.commit()

    assert tagged.tagged == 3
    assert tagged.action_id is not None
    result = undo_action(migrated_session, action_id=tagged.action_id, actor_id=actor_id)
    migrated_session.commit()

    assert result.tagged == 2
    assert _skips(result) == [(later.id, "changed")]
    tags = [
        (fresh.likely_contractor, fresh.likely_contractor_source)
        for fresh in (_fresh(migrated_session, record) for record in (plain, contractor, later))
    ]
    assert tags == [(False, None), (True, "AUTO"), (False, "OPERATOR")]


@pytest.mark.integration
def test_latest_action_is_newest_not_undone_of_that_operator(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    other_id = _admin(migrated_session, f"other-{new_uuid()[:8]}").id
    sevadar = _sevadar(migrated_session, centre.id)
    first, second, third = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(3)],
    )
    older = _match(migrated_session, centre.id, sevadar, [first], actor_id)
    newer = _match(migrated_session, centre.id, sevadar, [second], actor_id)
    _match(migrated_session, centre.id, sevadar, [third], other_id)

    found = latest_action(migrated_session, centre_id=centre.id, actor_id=actor_id)
    assert found is not None and found.id == newer.action_id
    assert newer.action_id is not None and older.action_id is not None
    undone = undo_action(migrated_session, action_id=newer.action_id, actor_id=actor_id)
    migrated_session.commit()

    found = latest_action(migrated_session, centre_id=centre.id, actor_id=actor_id)
    assert found is not None
    assert (found.id, found.kind, found.undo_of_action_id) == (
        undone.action_id,
        "UNDO_ACTION",
        newer.action_id,
    )


@pytest.mark.integration
def test_undo_action_refused_for_corrected_attendance_works_after_its_void(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    matched = _match(migrated_session, centre.id, sevadar, [record], actor_id)
    _change_copy(migrated_session, sevadar, centre.id, "corrected")
    assert matched.action_id is not None

    first = undo_action(migrated_session, action_id=matched.action_id, actor_id=actor_id)
    migrated_session.commit()

    assert (first.undone, first.action_id) == (0, None)
    assert _skips(first) == [(record.id, "attendance_corrected")]
    action = migrated_session.get(AttendanceImportAction, matched.action_id, populate_existing=True)
    assert action is not None and action.undone_at is None
    # The step the refusal names: void the corrected attendance on the record.
    [corrected] = _live(migrated_session, sevadar.id)
    _void(migrated_session, corrected)

    second = undo_action(migrated_session, action_id=matched.action_id, actor_id=actor_id)
    migrated_session.commit()

    assert second.undone == 1
    action = migrated_session.get(AttendanceImportAction, matched.action_id, populate_existing=True)
    assert action is not None and action.undone_at is not None
    assert [link.state for link in _links(migrated_session, record.id)] == ["REVERSED"]


@pytest.mark.integration
def test_undo_reopens_published_batch(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    records = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(2)],
    )

    def batch() -> AttendanceImportBatch:
        found = migrated_session.get(
            AttendanceImportBatch, records[0].batch_id, populate_existing=True
        )
        assert found is not None
        return found

    def reopened() -> bool:
        current = batch()
        return (current.status, current.closed_at, current.published_at) == (
            AttendanceImportBatchStatus.READY,
            None,
            None,
        )

    _match(migrated_session, centre.id, sevadar, records, actor_id)
    assert batch().status == AttendanceImportBatchStatus.PUBLISHED
    assert batch().closed_at is not None
    _undo(migrated_session, centre.id, [records[0]], actor_id)
    assert reopened()

    _match(migrated_session, centre.id, sevadar, [_fresh(migrated_session, records[0])], actor_id)
    assert batch().status == AttendanceImportBatchStatus.PUBLISHED
    delete_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([_fresh(migrated_session, records[0])]),
        actor_id=actor_id,
        reason_code="VISITOR",
        reason_text=None,
    )
    migrated_session.commit()
    assert batch().status == AttendanceImportBatchStatus.CLOSED
    restore_records(
        migrated_session,
        centre_id=centre.id,
        rows=_refs([_fresh(migrated_session, records[0])]),
        actor_id=actor_id,
    )
    migrated_session.commit()
    assert reopened()


@pytest.mark.integration
def test_one_action_recovers_after_a_row_integrity_error(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    broken, good = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row("1"), _row("2", at=CHECK_IN + timedelta(days=1))],
    )
    _match(migrated_session, centre.id, sevadar, [broken], actor_id)
    # Back in the queue with its link still active, so a second link for the row
    # breaks the one-active-link-per-row index inside the next action.
    migrated_session.execute(
        update(AttendanceIntakeRecord)
        .where(col(AttendanceIntakeRecord.id) == broken.id)
        .values(state=IntakeRecordState.SUGGESTIONS_READY)
    )
    migrated_session.commit()

    result = _match(
        migrated_session,
        centre.id,
        sevadar,
        [_fresh(migrated_session, broken), _fresh(migrated_session, good)],
        actor_id,
    )

    assert _skips(result) == [(broken.id, "changed")]
    assert result.matched == 1
    assert _fresh(migrated_session, good).state == IntakeRecordState.PUBLISHED
    assert _fresh(migrated_session, broken).state == IntakeRecordState.SUGGESTIONS_READY
    assert len(_links(migrated_session, broken.id)) == 1
    assert len(_live(migrated_session, sevadar.id)) == 2


# --- upload-time link (spec 6.5) --------------------------------------------------------------


@pytest.mark.integration
def test_upload_links_already_recorded_on_first_name_and_mobile_only(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    existing = _attendance(
        migrated_session, sevadar, centre.id, CHECK_IN, source=AttendanceSource.QR
    )

    records = _upload(migrated_session, centre.id, actor_id, [_row("1"), _row("2", first="Priya")])

    linked, other = records
    assert linked.state == IntakeRecordState.ALREADY_RECORDED
    assert other.state == IntakeRecordState.SUGGESTIONS_READY
    [link] = _links(migrated_session, linked.id)
    assert (link.state, link.created_attendance, link.attendance_id) == (
        "ACTIVE",
        False,
        existing.id,
    )
    decision = migrated_session.get(AttendanceReconciliationDecision, linked.current_decision_id)
    assert decision is not None
    assert (decision.decision.value, decision.reason, decision.actor_user_id) == (
        "MATCHED",
        "Found in SIMS at upload",
        actor_id,
    )
    action = migrated_session.get(AttendanceImportAction, decision.action_id)
    assert action is not None and action.kind == "UPLOAD_LINK"
    batch = attendance_reconciliation.AttendanceImportBatch
    summary = json.loads(migrated_session.get(batch, linked.batch_id).manifest_json)["summary"]
    assert (summary["already_in_sims"], summary["added"]) == (1, 1)
    assert [row.id for row in _rows_of(migrated_session, sevadar.id)] == [existing.id]


@pytest.mark.integration
def test_upload_link_needs_exactly_one_first_name_and_mobile_candidate(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    first = _sevadar(migrated_session, centre.id)
    _sevadar(migrated_session, centre.id, "Asha", "Kaur")
    _attendance(migrated_session, first, centre.id, CHECK_IN)

    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1", last="Gill")])

    assert record.state == IntakeRecordState.SUGGESTIONS_READY
    assert _links(migrated_session, record.id) == []
    assert migrated_session.exec(select(AttendanceImportAction)).all() == []


@pytest.mark.integration
def test_link_already_recorded_uses_typed_values_only(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    first, second = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row("1", mobile="0499 999 999"), _row("2", mobile="0499 999 998")],
    )
    existing = _attendance(migrated_session, sevadar, centre.id, CHECK_IN)
    action = AttendanceImportAction(
        centre_id=centre.id, actor_user_id=actor_id, kind="UPLOAD_LINK", summary_json="{}"
    )
    migrated_session.add(action)
    migrated_session.commit()
    signals = ("mobile_exact", "first_name_exact")

    corrected = link_already_recorded(
        migrated_session,
        record=_fresh(migrated_session, first),
        candidates=[RankedCandidate(sevadar.id, 0.9, signals, "corrected")],
        actor_id=actor_id,
        action_id=action.id,
    )
    typed = link_already_recorded(
        migrated_session,
        record=_fresh(migrated_session, second),
        candidates=[RankedCandidate(sevadar.id, 0.9, signals, "raw")],
        actor_id=actor_id,
        action_id=action.id,
    )
    migrated_session.commit()

    assert (corrected, typed) == (False, True)
    assert _fresh(migrated_session, first).state == IntakeRecordState.SUGGESTIONS_READY
    assert _links(migrated_session, first.id) == []
    linked = _fresh(migrated_session, second)
    assert linked.state == IntakeRecordState.ALREADY_RECORDED
    decision = migrated_session.get(AttendanceReconciliationDecision, linked.current_decision_id)
    assert decision is not None and decision.action_id == action.id
    assert _links(migrated_session, second.id)[0].attendance_id == existing.id


@pytest.mark.integration
def test_upload_already_recorded_checks_both_dst_readings(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    sevadar = _sevadar(migrated_session, centre.id)
    # 2:30 am on 05 Apr 2026 happens twice; SIMS keeps the first (15:30 UTC).
    second_reading = datetime(2026, 4, 4, 16, 30, tzinfo=UTC)
    existing = _attendance(migrated_session, sevadar, centre.id, second_reading)
    # 2:30 am on 06 Apr 2026 happens once (16:30 UTC); an hour later is not a second reading.
    _attendance(migrated_session, sevadar, centre.id, datetime(2026, 4, 5, 17, 30, tzinfo=UTC))
    raw = "\n".join(
        [
            CSV_HEADER,
            f"1,Asha,Singh,{MOBILE},,05/04/2026 2:30,,,,,,",
            f"2,Asha,Singh,{MOBILE},,06/04/2026 2:30,,,,,,",
        ]
    ).encode()

    batch = attendance_reconciliation.create_csv_import_batch(
        migrated_session,
        form=attendance_reconciliation.AttendanceCsvImportForm(centre_id=centre.id),
        raw_csv=raw,
        filename="dst.csv",
        actor_id=actor_id,
    )

    ambiguous, plain = _batch_records(migrated_session, batch.id)
    assert "ambiguous_dst_checkin" in json.loads(ambiguous.validation_warnings_json)
    assert ambiguous.state == IntakeRecordState.ALREADY_RECORDED
    assert _links(migrated_session, ambiguous.id)[0].attendance_id == existing.id
    assert plain.state == IntakeRecordState.SUGGESTIONS_READY


# --- routes -----------------------------------------------------------------------------------


def _route_user(session: Session, username: str, codes: set[str], centre_id: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    role = RoleModel(name=f"custom-{username}", label=username, owner_centre_id=centre_id)
    session.add_all([user, role])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def _attendance_list(authz_client, sevadar: Sevadar) -> dict:
    response = authz_client.get(f"{API}/sevadars/{sevadar.id}/attendance")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_match_creates_attendance_that_counts_at_once(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    admin = session.get(User, admin_id)
    sevadar = _sevadar(session, centre.id)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    authz_client.set_user(admin)
    before = _attendance_list(authz_client, sevadar)["summary"]["total_sessions"]

    response = authz_client.post(
        f"{API}/attendance-intake/records/{record.id}/match",
        json={"target_id": sevadar.id, "expected_row_version": record.row_version},
    )

    assert response.status_code == 200, response.text
    assert response.json()["matched"] == 1
    assert _attendance_list(authz_client, sevadar)["summary"]["total_sessions"] == before + 1
    assert _fresh(session, record).state == IntakeRecordState.PUBLISHED
    [link] = _links(session, record.id)
    assert (link.state, link.created_attendance) == ("ACTIVE", True)


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_match_without_checkout_has_no_duration(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    _match(session, centre.id, sevadar, [record], admin_id)
    authz_client.set_user(session.get(User, admin_id))

    [item] = _attendance_list(authz_client, sevadar)["items"]

    # The read shows end = start, which the sevadar page shows as "Not checked out".
    assert item["duration_minutes"] is None
    assert item["end_time"] == item["start_time"]


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_undo_subset_of_person_match_leaves_rest_matched(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(
        session,
        centre.id,
        admin_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(5)],
    )
    assert len({record.person_key for record in records}) == 1
    assert _match(session, centre.id, sevadar, records, admin_id).matched == 5
    chosen = [_fresh(session, record) for record in records[:2]]
    authz_client.set_user(session.get(User, admin_id))

    response = authz_client.post(
        f"{API}/attendance-intake/records/undo",
        json={
            "rows": [{"record_id": r.id, "row_version": r.row_version} for r in chosen],
            "reason": "Two check-ins belong to someone else",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["undone"] == 2
    states = [_fresh(session, record).state for record in records]
    assert states[:2] == [IntakeRecordState.SUGGESTIONS_READY] * 2
    assert states[2:] == [IntakeRecordState.PUBLISHED] * 3
    assert {_fresh(session, record).person_key for record in records[:2]} == {records[0].person_key}
    rows = _rows_of(session, sevadar.id)
    assert sum(row.deleted_at is not None for row in rows) == 2
    assert sum(row.deleted_at is None for row in rows) == 3


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_list_actions_includes_target_name(authz_client, session: Session) -> None:
    """The last action bar names the sevadar without a sevadar.read lookup."""
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id, "Rajesh", "Kumar")
    records = _upload(
        session,
        centre.id,
        admin_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(2)],
    )
    matched = _match(session, centre.id, sevadar, [records[0]], admin_id)
    deleted = delete_records(
        session,
        centre_id=centre.id,
        rows=_refs([records[1]]),
        actor_id=admin_id,
        reason_code="CONTRACTOR",
        reason_text=None,
    )
    session.commit()
    reader = _route_user(session, "actions-names", {"attendance_import.read"}, centre.id)
    authz_client.set_user(reader)

    response = authz_client.get(f"{API}/attendance-intake/actions", params={"mine": "false"})

    assert response.status_code == 200, response.text
    names = {item["id"]: item["target_name"] for item in response.json()}
    assert names[matched.action_id] == "Rajesh Kumar"
    assert names[deleted.action_id] is None


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_action_routes_need_their_permissions(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(
        session,
        centre.id,
        admin_id,
        [_row(str(day), at=CHECK_IN + timedelta(days=day)) for day in range(3)],
    )
    matched = _match(session, centre.id, sevadar, [records[0]], admin_id)
    bulk = _match(session, centre.id, sevadar, [records[1]], admin_id, kind="BULK_ASSIGN")
    deleted = delete_records(
        session,
        centre_id=centre.id,
        rows=_refs([records[2]]),
        actor_id=admin_id,
        reason_code="TEST_OR_JUNK",
        reason_text=None,
    )
    session.commit()
    reader = _route_user(session, "actions-reader", {"attendance_import.read"}, centre.id)
    matcher = _route_user(
        session,
        "actions-matcher",
        {"attendance_import.read", "attendance_import.match"},
        centre.id,
    )
    url = f"{API}/attendance-intake"
    rows = {"rows": [{"record_id": records[2].id, "row_version": 9}]}

    authz_client.set_user(reader)
    assert authz_client.get(f"{url}/actions").status_code == 200
    assert authz_client.post(f"{url}/records/undo", json={**rows, "reason": "x"}).status_code == 403
    assert authz_client.post(f"{url}/actions/{matched.action_id}/undo").status_code == 403

    authz_client.set_user(matcher)
    delete_body = {**rows, "reason_code": "VISITOR"}
    assert authz_client.post(f"{url}/records/delete", json=delete_body).status_code == 403
    assert authz_client.post(f"{url}/records/restore", json=rows).status_code == 403
    assert authz_client.post(f"{url}/actions/{deleted.action_id}/undo").status_code == 403
    assert authz_client.post(f"{url}/actions/{bulk.action_id}/undo").status_code == 403
    response = authz_client.post(f"{url}/actions/{matched.action_id}/undo")
    assert response.status_code == 200, response.text
    assert response.json()["undone"] == 1
    mine = authz_client.get(f"{url}/actions", params={"mine": "true", "limit": 5})
    assert mine.status_code == 200
    assert [item["kind"] for item in mine.json()] == ["UNDO_ACTION"]


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_import_permissions_at_another_centre_refuse_every_write(
    authz_client, session: Session
) -> None:
    centre, admin_id = _world(session)
    elsewhere = Centre(name="Elsewhere Centre", code=f"ACT-{new_uuid()[-8:].upper()}", state="VIC")
    session.add(elsewhere)
    session.commit()
    sevadar = _sevadar(session, centre.id)
    first, second = _upload(
        session, centre.id, admin_id, [_row("1"), _row("2", at=CHECK_IN + timedelta(days=1))]
    )
    matched = _match(session, centre.id, sevadar, [first], admin_id)
    all_codes = {
        "attendance_import.read",
        "attendance_import.upload",
        "attendance_import.match",
        "attendance_import.delete",
        "attendance_import.bulk",
    }
    outsider = _route_user(session, "actions-outsider", all_codes, elsewhere.id)
    authz_client.set_user(outsider)
    url = f"{API}/attendance-intake"
    rows = {"rows": [{"record_id": second.id, "row_version": 1}]}
    writes = [
        (
            f"{url}/records/{second.id}/match",
            {"target_id": sevadar.id, "expected_row_version": second.row_version},
        ),
        (f"{url}/records/undo", {**rows, "reason": "Wrong person"}),
        (f"{url}/records/delete", {**rows, "reason_code": "VISITOR"}),
        (f"{url}/records/restore", rows),
        (
            f"{url}/records/tag",
            {"record_ids": [second.id], "likely_contractor": True},
        ),
        (f"{url}/actions/{matched.action_id}/undo", None),
        (f"{url}/matching/run", {"record_ids": [second.id]}),
    ]

    for path, body in writes:
        assert authz_client.post(path, json=body).status_code == 403, path
    assert authz_client.get(f"{url}/actions").status_code == 403
    assert _fresh(session, second).state == IntakeRecordState.SUGGESTIONS_READY
    assert _fresh(session, first).state == IntakeRecordState.PUBLISHED


# --- counting ---------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_import_attendance_counts_as_distinct_days_everywhere(
    authz_client, session: Session
) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(
        session,
        centre.id,
        admin_id,
        [_row("1"), _row("2", at=CHECK_IN + timedelta(minutes=7))],
    )
    _match(session, centre.id, sevadar, records, admin_id)
    authz_client.set_user(session.get(User, admin_id))

    assert len(_live(session, sevadar.id)) == 2
    assert _attendance_list(authz_client, sevadar)["summary"]["total_sessions"] == 1
    report = build_sevadar_attendance_report(
        session, allowed_centres=None, centre_id=centre.id, search=None
    )
    [report_row] = [row for row in report.rows if row.sevadar_id == sevadar.id]
    assert report_row.attendance_count == 1


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_void_import_attendance_never_counts(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    sevadar = _sevadar(session, centre.id)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    _match(session, centre.id, sevadar, [record], admin_id)
    authz_client.set_user(session.get(User, admin_id))
    assert _attendance_list(authz_client, sevadar)["summary"]["total_sessions"] == 1

    _undo(session, centre.id, [record], admin_id)

    assert _attendance_list(authz_client, sevadar)["summary"]["total_sessions"] == 0
    report = build_sevadar_attendance_report(
        session, allowed_centres=None, centre_id=centre.id, search=None
    )
    assert [row for row in report.rows if row.sevadar_id == sevadar.id] == []


def _interstate_sevadar(session: Session) -> Sevadar:
    elsewhere = Centre(
        name="Sydney",
        code=f"ACT-{new_uuid()[-8:].upper()}",
        state="NSW",
        timezone="Australia/Sydney",
    )
    session.add(elsewhere)
    session.commit()
    return _sevadar(session, elsewhere.id)


@pytest.mark.integration
def test_interstate_match_links_existing_attendance_without_a_new_row(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    away = _interstate_sevadar(migrated_session)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    existing = _attendance(migrated_session, away, centre.id, CHECK_IN)

    result = _match(migrated_session, centre.id, away, [record], actor_id)

    assert (result.matched, result.already_recorded) == (0, 1)
    assert [row.id for row in _rows_of(migrated_session, away.id)] == [existing.id]
    assert _fresh(migrated_session, record).state == IntakeRecordState.ALREADY_RECORDED


@pytest.mark.integration
def test_undo_of_an_interstate_match_voids_the_row_at_this_centre(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    away = _interstate_sevadar(migrated_session)
    [record] = _upload(migrated_session, centre.id, actor_id, [_row("1")])
    _match(migrated_session, centre.id, away, [record], actor_id)

    result = _undo(migrated_session, centre.id, [record], actor_id)

    assert result.undone == 1
    [attendance] = _rows_of(migrated_session, away.id)
    assert attendance.centre_id == centre.id
    assert attendance.deleted_at is not None
    assert attendance.void_reason == "Import match undone"
