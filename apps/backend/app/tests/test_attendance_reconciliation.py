"""Decision 022 attendance intake and reconciliation behaviour."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, select

from app.models.attendance import SevadarAttendance
from app.models.attendance_intake import (
    TemporaryCardAssignment,
    TemporaryCardIssueRequest,
    TemporarySubjectCreate,
)
from app.models.attendance_reconciliation import (
    MAX_IMPORT_ROWS,
    AttendanceDecisionCommand,
    AttendanceImportBatchCreate,
    AttendanceImportBatchStatus,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectKind,
    IntakeRecordState,
    ReconciliationDecisionType,
    TemporaryCardTransitionCommand,
    TemporaryCardTransitionType,
)
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva_area import Event, EventType
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import attendance_reconciliation

pytestmark = pytest.mark.integration


def _world(session: Session) -> tuple[Centre, str, Sevadar]:
    centre = Centre(name="Import Centre", code=f"IMP-{new_uuid()[-8:].upper()}", state="VIC")
    other_centre = Centre(name="Other Centre", code=f"IMP-{new_uuid()[-8:].upper()}", state="NSW")
    user = User(username=f"import-{new_uuid()[:8]}", email=f"{new_uuid()}@example.invalid")
    session.add_all([centre, other_centre, user])
    session.flush()
    event_type = EventType(code=f"TEST-{new_uuid()[:8]}", name="Test attendance event")
    session.add(event_type)
    session.flush()
    session.add_all(
        [
            Event(id="event-card", centre_id=centre.id, event_type_id=event_type.id, name="Card"),
            Event(id="event-cas", centre_id=centre.id, event_type_id=event_type.id, name="CAS"),
        ]
    )
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Asha",
        last_name="Singh",
        mobile="0400000001",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        email="asha@example.invalid",
    )
    session.add(sevadar)
    session.commit()
    return centre, user.id, sevadar


def _batch_body(
    centre_id: str,
    *,
    source_revision: str = "2026-08-19",
    source_issuer: str = "register-v1",
    logical_event_key: str = "row-1",
    event_end_time: datetime | None = None,
) -> AttendanceImportBatchCreate:
    return AttendanceImportBatchCreate(
        centre_id=centre_id,
        source_system="legacy-register",
        source_issuer=source_issuer,
        source_revision=source_revision,
        rows=[
            AttendanceImportRow(
                source_row_reference="row-1",
                first_name="Asha",
                last_name="Singh",
                mobile="0400000001",
                email="asha@example.invalid",
                event_time=datetime(2026, 8, 19, 10, tzinfo=UTC),
                event_end_time=event_end_time,
                logical_event_key=logical_event_key,
                payload={"source": "register", "event": logical_event_key},
            )
        ],
    )


def test_import_decision_publish_is_durable_and_idempotent(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session, body=_batch_body(centre.id), actor_id=actor_id
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    assert record.state == IntakeRecordState.SUGGESTIONS_READY

    command = AttendanceDecisionCommand(
        expected_row_version=record.row_version,
        decision=ReconciliationDecisionType.MATCHED,
        target_kind=AttendanceSubjectKind.PERMANENT,
        target_id=sevadar.id,
        idempotency_key="decision-key-000001",
    )
    decision = attendance_reconciliation.decide_record(
        migrated_session, record_id=record.id, body=command, actor_id=actor_id
    )
    replay = attendance_reconciliation.decide_record(
        migrated_session, record_id=record.id, body=command, actor_id=actor_id
    )
    assert replay.id == decision.id
    assert migrated_session.exec(select(AttendanceReconciliationDecision)).all() == [decision]

    published = attendance_reconciliation.publish_record(
        migrated_session, record_id=record.id, actor_id=actor_id
    )
    replayed = attendance_reconciliation.publish_record(
        migrated_session, record_id=record.id, actor_id=actor_id
    )
    assert published["replayed"] is False
    assert replayed["replayed"] is True
    assert migrated_session.exec(select(SevadarAttendance)).one().source.value == "IMPORT"


def test_publish_compare_and_swap_rejects_stale_decision(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="publish-cas"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    attendance_reconciliation.decide_record(
        migrated_session,
        record_id=record.id,
        body=AttendanceDecisionCommand(
            expected_row_version=record.row_version,
            decision=ReconciliationDecisionType.MATCHED,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id=sevadar.id,
            idempotency_key="publish-cas-decision-1",
        ),
        actor_id=actor_id,
    )
    record_id = record.id
    fired = False

    def change_record_before_publish_cas(
        connection, cursor, statement, parameters, context, executemany
    ) -> None:
        nonlocal fired
        if not fired and "current_decision_id" in statement:
            cursor.execute(
                "UPDATE attendance_intake_record SET row_version = row_version + 1 WHERE id = ?",
                (record_id,),
            )
            fired = True

    engine = migrated_session.get_bind()
    event.listen(engine, "before_cursor_execute", change_record_before_publish_cas)
    try:
        with pytest.raises(HTTPException, match="decision changed") as error:
            attendance_reconciliation.publish_record(
                migrated_session, record_id=record_id, actor_id=actor_id
            )
    finally:
        event.remove(engine, "before_cursor_execute", change_record_before_publish_cas)

    assert error.value.status_code == 409
    assert migrated_session.exec(select(SevadarAttendance)).all() == []
    migrated_session.refresh(record)
    assert record.state == IntakeRecordState.MATCHED


def test_email_can_supply_optional_matching_signal(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    body = AttendanceImportBatchCreate(
        centre_id=centre.id,
        source_system="legacy-register",
        source_issuer="register-v1",
        source_revision="email-match-2026-08-19",
        rows=[
            AttendanceImportRow(
                source_row_reference="row-email",
                email="asha@example.invalid",
                event_time=datetime(2026, 8, 19, 9, 0, tzinfo=UTC),
            )
        ],
    )

    batch = attendance_reconciliation.create_import_batch(
        migrated_session, body=body, actor_id=actor_id
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()

    assert record.state == IntakeRecordState.SUGGESTIONS_READY
    candidate = migrated_session.exec(
        select(AttendanceMatchCandidate).where(
            AttendanceMatchCandidate.intake_record_id == record.id
        )
    ).one()
    assert '"email_exact"' in candidate.signals_json


def test_temporary_subject_decision_keeps_provisional_identity(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="2026-08-20"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    decision = attendance_reconciliation.decide_record(
        migrated_session,
        record_id=record.id,
        body=AttendanceDecisionCommand(
            expected_row_version=record.row_version,
            decision=ReconciliationDecisionType.TEMPORARY_SUBJECT,
            target_kind=AttendanceSubjectKind.TEMPORARY,
            idempotency_key="temporary-key-00001",
        ),
        actor_id=actor_id,
    )
    assert decision.target_id is not None
    assert (
        attendance_reconciliation.publish_record(
            migrated_session, record_id=record.id, actor_id=actor_id
        )["replayed"]
        is False
    )


def test_temporary_subject_decision_rejects_permanent_target(
    migrated_session: Session,
) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="temporary-permanent-target"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()

    with pytest.raises(HTTPException, match="require a temporary target") as error:
        attendance_reconciliation.decide_record(
            migrated_session,
            record_id=record.id,
            body=AttendanceDecisionCommand(
                expected_row_version=record.row_version,
                decision=ReconciliationDecisionType.TEMPORARY_SUBJECT,
                target_kind=AttendanceSubjectKind.PERMANENT,
                target_id=sevadar.id,
                idempotency_key="temporary-permanent-target-1",
            ),
            actor_id=actor_id,
        )
    assert error.value.status_code == 422
    assert migrated_session.exec(select(AttendanceReconciliationDecision)).all() == []


def test_decision_rejects_target_from_other_centre(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    other = Centre(name="Target Centre", code=f"IMP-{new_uuid()[-8:].upper()}", state="QLD")
    migrated_session.add(other)
    migrated_session.flush()
    other_sangat = Sangat(
        centre_id=other.id,
        first_name="Other",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(other_sangat)
    migrated_session.flush()
    other_sevadar = Sevadar(sangat_id=other_sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(other_sevadar)
    migrated_session.commit()
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="2026-08-21"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()

    with pytest.raises(HTTPException) as error:
        attendance_reconciliation.decide_record(
            migrated_session,
            record_id=record.id,
            body=AttendanceDecisionCommand(
                expected_row_version=record.row_version,
                decision=ReconciliationDecisionType.MATCHED,
                target_kind=AttendanceSubjectKind.PERMANENT,
                target_id=other_sevadar.id,
                idempotency_key="cross-centre-key-0001",
            ),
            actor_id=actor_id,
        )
    assert error.value.status_code == 422


def test_temporary_card_transition_is_idempotent(migrated_session: Session) -> None:
    from app.services import temporary_subject

    centre, actor_id, _ = _world(migrated_session)
    subject = temporary_subject.create_temporary_subject(
        migrated_session,
        body=TemporarySubjectCreate(centre_id=centre.id, first_name="Unknown"),
        actor_id=actor_id,
    )
    issued = temporary_subject.issue_temporary_card(
        migrated_session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(
            centre_id=centre.id,
            event_id="event-card",
            session_key="session-card",
            idempotency_key="card-issue-key-0001",
        ),
        actor_id=actor_id,
    )
    issue_replay = temporary_subject.issue_temporary_card(
        migrated_session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(
            centre_id=centre.id,
            event_id="event-card",
            session_key="session-card",
            idempotency_key="card-issue-key-0001",
        ),
        actor_id=actor_id,
    )
    assert issue_replay.bearer_token == issued.bearer_token
    assert issue_replay.replayed is True
    command = TemporaryCardTransitionCommand(
        centre_id=centre.id,
        transition=TemporaryCardTransitionType.RETURN,
        idempotency_key="card-return-key-0001",
    )
    result = attendance_reconciliation.transition_temporary_card(
        migrated_session,
        assignment_id=issued.assignment_id,
        body=command,
        actor_id=actor_id,
    )
    replay = attendance_reconciliation.transition_temporary_card(
        migrated_session,
        assignment_id=issued.assignment_id,
        body=command,
        actor_id=actor_id,
    )
    assert result == replay
    assert result["status"] == "RETURNED"
    with pytest.raises(HTTPException, match="idempotency payload changed"):
        attendance_reconciliation.transition_temporary_card(
            migrated_session,
            assignment_id=issued.assignment_id,
            body=command.model_copy(update={"transition": TemporaryCardTransitionType.REVOKE}),
            actor_id=actor_id,
        )


def test_temporary_card_transition_uses_revision_cas(
    migrated_session: Session,
) -> None:
    from app.services import temporary_subject

    centre, actor_id, _ = _world(migrated_session)
    subject = temporary_subject.create_temporary_subject(
        migrated_session,
        body=TemporarySubjectCreate(centre_id=centre.id, first_name="Unknown"),
        actor_id=actor_id,
    )
    issued = temporary_subject.issue_temporary_card(
        migrated_session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(
            centre_id=centre.id,
            event_id="event-cas",
            session_key="session-cas",
            idempotency_key="card-cas-issue-0001",
        ),
        actor_id=actor_id,
    )
    stale_session = Session(migrated_session.get_bind(), expire_on_commit=False)
    try:
        stale_assignment = stale_session.get(TemporaryCardAssignment, issued.assignment_id)
        assert stale_assignment is not None
        stale_session.commit()
        attendance_reconciliation.transition_temporary_card(
            migrated_session,
            assignment_id=issued.assignment_id,
            body=TemporaryCardTransitionCommand(
                centre_id=centre.id,
                transition=TemporaryCardTransitionType.RETURN,
                idempotency_key="card-cas-return-0001",
            ),
            actor_id=actor_id,
        )

        with pytest.raises(HTTPException, match="changed; refresh"):
            attendance_reconciliation.transition_temporary_card(
                stale_session,
                assignment_id=issued.assignment_id,
                body=TemporaryCardTransitionCommand(
                    centre_id=centre.id,
                    transition=TemporaryCardTransitionType.REVOKE,
                    idempotency_key="card-cas-revoke-0001",
                ),
                actor_id=actor_id,
            )
    finally:
        stale_session.close()


def test_attendance_csv_parser_maps_supplied_export() -> None:
    csv_data = (
        "ID,first name,last name,phone number,center location,checkin time,"
        "checkout time,email address,vaccination status,visitor status,company name,"
        "signed declaration\n"
        "001,Alex,Sample,0491 570 006,Example Centre,01/01/2025 09:00,01/01/2025 09:30,"
        ",Unspecified,SEVADAR,Example Company,TRUE\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(
        csv_data, timezone=ZoneInfo("Australia/Melbourne")
    ).rows

    assert len(rows) == 1
    assert rows[0].source_row_reference == "001"
    assert rows[0].centre_location == "Example Centre"
    assert rows[0].event_time == datetime(2024, 12, 31, 22, tzinfo=UTC)
    assert rows[0].payload["signed declaration"] == "TRUE"


def test_attendance_csv_parser_accepts_tab_delimited_export() -> None:
    csv_data = (
        "ID\tfirst name\tlast name\tphone number\tcenter location\tcheckin time\t"
        "checkout time\temail address\tvaccination status\tvisitor status\tcompany name\t"
        "signed declaration\n"
        "001\tAlex\tSample\t0491 570 006\tExample Centre\t01/01/2025 09:00\t01/01/2025 09:30\t"
        "\tUnspecified\tSEVADAR\tExample Company\tTRUE\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data).rows

    assert rows[0].last_name == "Sample"


def test_attendance_csv_parser_allows_ignored_columns_to_be_absent() -> None:
    csv_data = (
        "ID,first name,last name,phone number,checkin time,checkout time\n"
        "001,Alex,Sample,0491 570 006,01/01/2025 09:00,01/01/2025 09:30\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data).rows

    assert rows[0].email is None
    assert rows[0].company_name is None


def test_attendance_csv_parser_allows_checkout_column_to_be_absent() -> None:
    csv_data = (
        "ID,first name,last name,phone number,checkin time\n"
        "001,Alex,Sample,0491 570 006,01/01/2025 09:00\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data).rows

    assert rows[0].event_time is None
    assert "invalid_checkin_time" in rows[0].parser_warnings
    assert rows[0].event_end_time is None


def test_attendance_csv_parser_rejects_missing_header() -> None:
    with pytest.raises(ValueError, match="CSV headers missing"):
        attendance_reconciliation.parse_attendance_csv(b"ID,first name\n1,Asha\n")


def test_attendance_csv_parser_enforces_row_cap_during_parsing() -> None:
    header = "ID,first name,last name,phone number,checkin time\n"
    rows = "".join(
        f"row-{number},Alex,Sample,0491 570 006,01/01/2025 09:00\n"
        for number in range(MAX_IMPORT_ROWS + 1)
    )

    with pytest.raises(ValueError, match=f"more than {MAX_IMPORT_ROWS} rows"):
        attendance_reconciliation.parse_attendance_csv((header + rows).encode())


def test_csv_import_batch_retains_source_payload_and_hash(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    csv_data = (
        "ID,first name,last name,phone number,center location,checkin time,"
        "checkout time,email address,vaccination status,visitor status,company name,"
        "signed declaration\n"
        f"001,Alex,Sample,0491 570 006,{centre.name},01/01/2025 09:00,"
        "01/01/2025 09:30,,Unspecified,SEVADAR,Example Company,TRUE\n"
    ).encode()

    batch = attendance_reconciliation.create_csv_import_batch(
        migrated_session,
        form=attendance_reconciliation.AttendanceCsvImportForm(
            centre_id=centre.id,
            source_revision="2025-09-16",
        ),
        raw_csv=csv_data,
        filename="attendance-export.csv",
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()

    assert batch.valid_count == 1
    assert batch.invalid_count == 0
    assert batch.source_file_hash == hashlib.sha256(csv_data).hexdigest()
    assert record.raw_centre_location == centre.name
    assert record.raw_vaccination_status == "Unspecified"
    assert record.raw_visitor_status == "SEVADAR"
    assert record.raw_company_name == "Example Company"
    assert record.raw_signed_declaration == "TRUE"
    assert '"signed declaration":"TRUE"' in record.raw_payload_json
    assert '"format":"csv"' in batch.manifest_json


def test_decision_idempotency_rejects_changed_payload(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="decision-payload"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    command = AttendanceDecisionCommand(
        expected_row_version=record.row_version,
        decision=ReconciliationDecisionType.MATCHED,
        target_kind=AttendanceSubjectKind.PERMANENT,
        target_id=sevadar.id,
        idempotency_key="decision-payload-key-1",
    )
    attendance_reconciliation.decide_record(
        migrated_session, record_id=record.id, body=command, actor_id=actor_id
    )

    with pytest.raises(HTTPException, match="idempotency payload changed") as error:
        attendance_reconciliation.decide_record(
            migrated_session,
            record_id=record.id,
            body=command.model_copy(update={"reason": "changed"}),
            actor_id=actor_id,
        )
    assert error.value.status_code == 409
    assert len(migrated_session.exec(select(AttendanceReconciliationDecision)).all()) == 1


def test_decision_compare_and_swap_rejects_stale_writer(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="decision-cas"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    stale_version = record.row_version
    first = AttendanceDecisionCommand(
        expected_row_version=stale_version,
        decision=ReconciliationDecisionType.MATCHED,
        target_kind=AttendanceSubjectKind.PERMANENT,
        target_id=sevadar.id,
        idempotency_key="decision-cas-key-0001",
    )
    attendance_reconciliation.decide_record(
        migrated_session, record_id=record.id, body=first, actor_id=actor_id
    )

    with pytest.raises(HTTPException) as error:
        attendance_reconciliation.decide_record(
            migrated_session,
            record_id=record.id,
            body=first.model_copy(update={"idempotency_key": "decision-cas-key-0002"}),
            actor_id=actor_id,
        )
    assert error.value.status_code == 409
    assert len(migrated_session.exec(select(AttendanceReconciliationDecision)).all()) == 1


def test_invalid_record_cannot_receive_decision_or_publish(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    body = _batch_body(centre.id, source_revision="invalid-row")
    body.rows[0].parser_warnings = ["missing_checkin_time"]
    batch = attendance_reconciliation.create_import_batch(
        migrated_session, body=body, actor_id=actor_id
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    assert record.state == IntakeRecordState.INVALID
    command = AttendanceDecisionCommand(
        expected_row_version=record.row_version,
        decision=ReconciliationDecisionType.MATCHED,
        target_kind=AttendanceSubjectKind.PERMANENT,
        target_id=sevadar.id,
        idempotency_key="invalid-row-decision-1",
    )
    with pytest.raises(HTTPException, match="Invalid intake record"):
        attendance_reconciliation.decide_record(
            migrated_session, record_id=record.id, body=command, actor_id=actor_id
        )
    with pytest.raises(HTTPException, match="Invalid intake record"):
        attendance_reconciliation.publish_record(
            migrated_session, record_id=record.id, actor_id=actor_id
        )
    assert migrated_session.exec(select(AttendanceReconciliationDecision)).all() == []
    assert migrated_session.exec(select(SevadarAttendance)).all() == []


def test_publish_sets_import_checkout_on_both_attendance_columns(
    migrated_session: Session,
) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    checkout = datetime(2026, 8, 19, 11, tzinfo=UTC)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="import-checkout", event_end_time=checkout),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    attendance_reconciliation.decide_record(
        migrated_session,
        record_id=record.id,
        body=AttendanceDecisionCommand(
            expected_row_version=record.row_version,
            decision=ReconciliationDecisionType.MATCHED,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id=sevadar.id,
            idempotency_key="import-checkout-decision-1",
        ),
        actor_id=actor_id,
    )
    attendance_reconciliation.publish_record(
        migrated_session, record_id=record.id, actor_id=actor_id
    )
    attendance = migrated_session.exec(select(SevadarAttendance)).one()
    assert attendance.end_time == checkout
    assert attendance.event_end_time == checkout


def test_logical_event_dedup_is_scoped_by_source_issuer(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    checkout = datetime(2026, 8, 19, 11, tzinfo=UTC)
    records: list[AttendanceIntakeRecord] = []
    for revision, issuer in (
        ("dedup-issuer-a-1", "issuer-a"),
        ("dedup-issuer-a-2", "issuer-a"),
        ("dedup-issuer-b-1", "issuer-b"),
    ):
        batch = attendance_reconciliation.create_import_batch(
            migrated_session,
            body=_batch_body(
                centre.id,
                source_revision=revision,
                source_issuer=issuer,
                logical_event_key=(
                    "same-logical-event-2" if revision.endswith("a-2") else "same-logical-event"
                ),
                event_end_time=checkout,
            ),
            actor_id=actor_id,
        )
        records.append(
            migrated_session.exec(
                select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
            ).one()
        )

    for index, record in enumerate(records):
        attendance_reconciliation.decide_record(
            migrated_session,
            record_id=record.id,
            body=AttendanceDecisionCommand(
                expected_row_version=record.row_version,
                decision=ReconciliationDecisionType.MATCHED,
                target_kind=AttendanceSubjectKind.PERMANENT,
                target_id=sevadar.id,
                idempotency_key=f"dedup-decision-key-{index:04d}",
            ),
            actor_id=actor_id,
        )
    first = attendance_reconciliation.publish_record(
        migrated_session, record_id=records[0].id, actor_id=actor_id
    )
    # Upload now refuses a second live row with the same event key, so the guard in
    # publish is reached by moving the second row onto the key after the first is withdrawn.
    records[0].state = IntakeRecordState.WITHDRAWN
    migrated_session.flush()
    records[1].logical_event_key = "same-logical-event"
    migrated_session.commit()
    with pytest.raises(HTTPException, match="already linked"):
        attendance_reconciliation.publish_record(
            migrated_session, record_id=records[1].id, actor_id=actor_id
        )
    other_issuer = attendance_reconciliation.publish_record(
        migrated_session, record_id=records[2].id, actor_id=actor_id
    )
    assert first["replayed"] is False
    assert other_issuer["replayed"] is False
    assert len(migrated_session.exec(select(SevadarAttendance)).all()) == 2


def test_purge_redacts_published_closed_import_data(migrated_session: Session) -> None:
    centre, actor_id, sevadar = _world(migrated_session)
    batch = attendance_reconciliation.create_import_batch(
        migrated_session,
        body=_batch_body(centre.id, source_revision="purge-published"),
        actor_id=actor_id,
    )
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()
    attendance_reconciliation.decide_record(
        migrated_session,
        record_id=record.id,
        body=AttendanceDecisionCommand(
            expected_row_version=record.row_version,
            decision=ReconciliationDecisionType.MATCHED,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id=sevadar.id,
            idempotency_key="purge-published-decision-1",
        ),
        actor_id=actor_id,
    )
    attendance_reconciliation.publish_record(
        migrated_session, record_id=record.id, actor_id=actor_id
    )
    record = migrated_session.get(AttendanceIntakeRecord, record.id)
    batch = migrated_session.get(type(batch), batch.id)
    record.purge_after = datetime(2025, 8, 1, tzinfo=UTC)
    batch.status = AttendanceImportBatchStatus.CLOSED
    batch.closed_at = datetime(2025, 8, 1, tzinfo=UTC)
    migrated_session.add_all([record, batch])
    migrated_session.commit()

    assert (
        attendance_reconciliation.purge_expired_intake_data(
            migrated_session, now=datetime(2026, 8, 20, tzinfo=UTC)
        )
        == 1
    )
    record = migrated_session.get(AttendanceIntakeRecord, record.id)
    decision = migrated_session.exec(select(AttendanceReconciliationDecision)).one()
    candidate = migrated_session.exec(select(AttendanceMatchCandidate)).one()
    assert record.raw_first_name is None
    assert record.normalised_name is None
    assert record.raw_payload_json == '{"purged":true}'
    assert decision.evidence_snapshot_json == '{"purged":true}'
    assert candidate.signals_json == '{"purged":true}'
    assert len(migrated_session.exec(select(SevadarAttendance)).all()) == 1


CSV_HEADER = (
    "ID,first name,last name,phone number,center location,checkin time,checkout time,"
    "email address,vaccination status,visitor status,company name,signed declaration"
)
MELBOURNE = ZoneInfo("Australia/Melbourne")


def _csv_line(
    row_id: str = "123",
    first: str = "Raj",
    last: str = "Kumar",
    mobile: str = "0412 345 678",
    checkin: str = "05/03/2022 8:04",
    checkout: str = "",
    location: str = "",
) -> str:
    return f"{row_id},{first},{last},{mobile},{location},{checkin},{checkout},,,,,"


def _csv(*lines: str) -> bytes:
    return ("\n".join([CSV_HEADER, *lines]) + "\n").encode()


def _parse(*lines: str) -> attendance_reconciliation.ParsedCsv:
    return attendance_reconciliation.parse_attendance_csv(_csv(*lines), timezone=MELBOURNE)


def _upload(
    session: Session, centre_id: str, actor_id: str, raw: bytes, filename: str
) -> attendance_reconciliation.AttendanceImportBatch:
    return attendance_reconciliation.create_csv_import_batch(
        session,
        form=attendance_reconciliation.AttendanceCsvImportForm(centre_id=centre_id),
        raw_csv=raw,
        filename=filename,
        actor_id=actor_id,
    )


def test_csv_same_id_different_checkin_are_two_events() -> None:
    parsed = _parse(
        _csv_line(checkin="05/03/2022 8:04"),
        _csv_line(checkin="05/03/2024 9:10"),
    )

    assert [row.logical_event_key for row in parsed.rows] == [
        "123@2022-03-04T21:04Z",
        "123@2024-03-04T22:10Z",
    ]
    assert parsed.duplicates_in_file == 0


def test_csv_identical_duplicate_counted_not_rejected() -> None:
    parsed = _parse(_csv_line(), _csv_line())

    assert len(parsed.rows) == 1
    assert parsed.duplicates_in_file == 1


def test_csv_conflicting_duplicate_keeps_first_with_variant() -> None:
    parsed = _parse(_csv_line(last="Kumar"), _csv_line(last="Kumari"))

    assert len(parsed.rows) == 1
    row = parsed.rows[0]
    assert row.last_name == "Kumar"
    assert "conflicting_duplicate_in_file" in row.parser_warnings
    assert len(row.payload["variants"]) == 1
    assert row.payload["variants"][0]["last name"] == "Kumari"


def test_only_missing_checkin_is_invalid(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = _csv(
        _csv_line("1", last="", checkin="05/03/2022 8:04"),
        _csv_line("2", mobile="", checkin="05/03/2022 8:05"),
        _csv_line("3", location="Somewhere Else", checkin="05/03/2022 8:06"),
        _csv_line("4", first="", checkin="05/03/2022 8:07"),
        _csv_line("5", checkin=""),
    )
    batch = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")
    states = {
        record.source_row_reference: record.state
        for record in migrated_session.exec(
            select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
        ).all()
    }

    for row_id in ("1", "2", "3", "4"):
        assert states[row_id] in (
            IntakeRecordState.SUGGESTIONS_READY,
            IntakeRecordState.UNMATCHED,
        )
    assert states["5"] == IntakeRecordState.INVALID


def test_repeated_dst_hour_takes_first_occurrence() -> None:
    parsed = _parse(
        _csv_line("1", checkin="05/04/2026 2:30"),
        _csv_line("2", checkin="04/10/2026 2:30"),
    )

    repeated, skipped = parsed.rows
    assert repeated.event_time == datetime(2026, 4, 4, 15, 30, tzinfo=UTC)
    assert "ambiguous_dst_checkin" in repeated.parser_warnings
    assert skipped.event_time is None
    assert "nonexistent_local_time" in skipped.parser_warnings
    assert "nonexistent_local_time" in attendance_reconciliation.BLOCKING_WARNINGS


def test_checkout_before_checkin_dropped_with_warning() -> None:
    parsed = _parse(_csv_line(checkin="05/03/2022 9:00", checkout="05/03/2022 8:00"))

    row = parsed.rows[0]
    assert row.event_end_time is None
    assert row.event_time is not None
    assert "checkout_before_checkin" in row.parser_warnings


def test_corrected_columns_are_stored_and_normalised(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = (
        CSV_HEADER
        + ",corrected first name,corrected last name,corrected phone number,"
        + "corrected email address\n"
        + _csv_line()
        + ",Rajesh, KUMAR ,0412 345 679,Raj@Example.TEST\n"
    ).encode()
    batch = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")
    record = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()

    assert record.corrected_first_name == "Rajesh"
    assert record.corrected_last_name == "KUMAR"
    assert record.corrected_mobile == "0412 345 679"
    assert record.corrected_email == "Raj@Example.TEST"
    assert record.corrected_normalised_name == "rajesh kumar"
    assert record.corrected_normalised_mobile == "412345679"
    assert record.corrected_normalised_email == "raj@example.test"
    assert record.source_issuer == "attendance-csv"
    assert record.person_key is not None


def test_same_id_two_checkins_keep_original_reference(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = _csv(_csv_line(checkin="05/03/2022 8:04"), _csv_line(checkin="05/03/2024 9:10"))
    batch = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")

    records = migrated_session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).all()
    assert [record.source_row_reference for record in records] == ["123", "123"]
    assert sorted(record.logical_event_key for record in records) == [
        "123@2022-03-04T21:04Z",
        "123@2024-03-04T22:10Z",
    ]


def test_reupload_skips_rows_already_in_queue(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    line_a = _csv_line("1", checkin="05/03/2022 8:04")
    line_b = _csv_line("2", checkin="05/03/2022 8:05")
    _upload(migrated_session, centre.id, actor_id, _csv(line_a), "a.csv")
    batch = _upload(migrated_session, centre.id, actor_id, _csv(line_a, line_b), "b.csv")

    summary = json.loads(batch.manifest_json)["summary"]
    assert summary["rows_in_file"] == 2
    assert summary["already_in_queue"] == 1
    assert summary["added"] == 1
    assert summary["already_in_sims"] == 0
    assert summary["duplicates_in_file"] == 0
    assert summary["unreadable"] == 0


def test_same_file_twice_returns_existing_batch(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = _csv(_csv_line())
    first = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")
    second = _upload(migrated_session, centre.id, actor_id, raw, "renamed.csv")

    assert first.id == second.id


def test_upload_without_source_revision_uses_file_name_and_time(
    migrated_session: Session,
) -> None:
    centre, actor_id, _ = _world(migrated_session)
    batch = _upload(migrated_session, centre.id, actor_id, _csv(_csv_line()), "history.csv")

    assert re.fullmatch(
        r"history\.csv \d{4}-\d\d-\d\d \d\d:\d\d:\d\dZ [0-9a-f]{8}", batch.source_revision
    )
    assert batch.source_revision.endswith(batch.source_file_hash[:8])


def _records(session: Session, batch_id: str) -> list[AttendanceIntakeRecord]:
    return list(
        session.exec(
            select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch_id)
        ).all()
    )


def test_upload_with_nothing_new_closes_batch(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    line = _csv_line()
    _upload(migrated_session, centre.id, actor_id, _csv(line), "a.csv")
    batch = _upload(
        migrated_session, centre.id, actor_id, _csv(line, line, _csv_line("9")), "b.csv"
    )
    nothing = _upload(migrated_session, centre.id, actor_id, _csv(line, line), "c.csv")

    assert batch.status == AttendanceImportBatchStatus.READY
    assert nothing.status == AttendanceImportBatchStatus.CLOSED
    assert nothing.closed_at is not None
    summary = json.loads(nothing.manifest_json)["summary"]
    assert summary["already_in_queue"] == 1
    assert summary["duplicates_in_file"] == 1
    assert summary["added"] == 0


def test_blank_source_id_warns_and_keys_by_content(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    parsed = _parse(_csv_line(row_id=""))
    row = parsed.rows[0]
    assert "missing_source_id" in row.parser_warnings
    assert row.source_row_reference.startswith("blank-")
    assert row.logical_event_key == f"{row.source_row_reference}@2022-03-04T21:04Z"
    assert "missing_source_id" not in attendance_reconciliation.BLOCKING_WARNINGS

    _upload(migrated_session, centre.id, actor_id, _csv(_csv_line(row_id="")), "a.csv")
    second = _upload(
        migrated_session,
        centre.id,
        actor_id,
        _csv(_csv_line(row_id=""), _csv_line(row_id="", first="Sam", mobile="0499 999 999")),
        "b.csv",
    )
    summary = json.loads(second.manifest_json)["summary"]
    assert summary["already_in_queue"] == 1
    assert summary["added"] == 1
    assert len(_records(migrated_session, second.id)) == 1


def test_two_blank_id_people_at_same_minute_are_two_rows() -> None:
    parsed = _parse(_csv_line(row_id=""), _csv_line(row_id="", first="Sam", mobile="0499 999 999"))

    assert len(parsed.rows) == 2
    assert parsed.duplicates_in_file == 0


def test_different_files_in_same_second_do_not_collide(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    first = _upload(migrated_session, centre.id, actor_id, _csv(_csv_line("1")), "same.csv")
    second = _upload(migrated_session, centre.id, actor_id, _csv(_csv_line("2")), "same.csv")

    assert first.source_revision != second.source_revision


def test_same_revision_refusal_names_action_reason_and_fix(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    form = attendance_reconciliation.AttendanceCsvImportForm(
        centre_id=centre.id, source_revision="fixed-revision"
    )
    attendance_reconciliation.create_csv_import_batch(
        migrated_session,
        form=form,
        raw_csv=_csv(_csv_line("1")),
        filename="a.csv",
        actor_id=actor_id,
    )
    with pytest.raises(HTTPException) as error:
        attendance_reconciliation.create_csv_import_batch(
            migrated_session,
            form=form,
            raw_csv=_csv(_csv_line("2")),
            filename="b.csv",
            actor_id=actor_id,
        )

    assert error.value.status_code == 409
    assert "could not be saved" in error.value.detail
    assert "Upload the file again" in error.value.detail


def test_equivalent_text_is_a_duplicate_not_a_conflict() -> None:
    parsed = _parse(
        _csv_line(checkin="05/03/2022 8:04", last="Kumar"),
        _csv_line(checkin="05/03/2022 08:04", last="KUMAR", mobile="+61 412 345 678"),
    )

    assert len(parsed.rows) == 1
    assert parsed.duplicates_in_file == 1
    assert "conflicting_duplicate_in_file" not in parsed.rows[0].parser_warnings
    assert "variants" not in parsed.rows[0].payload


def test_unreadable_mobile_is_stored_with_warning(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    batch = _upload(
        migrated_session, centre.id, actor_id, _csv(_csv_line(mobile="4.12E+08")), "a.csv"
    )
    record = _records(migrated_session, batch.id)[0]

    assert "unreadable_mobile" in json.loads(record.validation_warnings_json)
    assert record.state != IntakeRecordState.INVALID


def test_unparseable_checkin_is_invalid(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    batch = _upload(
        migrated_session, centre.id, actor_id, _csv(_csv_line(checkin="not a date")), "a.csv"
    )
    record = _records(migrated_session, batch.id)[0]

    assert record.state == IntakeRecordState.INVALID
    assert "invalid_checkin_time" in json.loads(record.validation_warnings_json)


def test_ambiguous_dst_checkout_warns(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = _csv(_csv_line(checkin="05/04/2026 1:30", checkout="05/04/2026 2:30"))
    batch = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")
    record = _records(migrated_session, batch.id)[0]

    assert "ambiguous_dst_checkout" in json.loads(record.validation_warnings_json)
    assert record.event_end_time == datetime(2026, 4, 4, 15, 30, tzinfo=UTC)


def test_conflicting_duplicate_survives_upload_with_variant(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    raw = _csv(_csv_line(last="Kumar"), _csv_line(last="Kumari"))
    batch = _upload(migrated_session, centre.id, actor_id, raw, "a.csv")
    record = _records(migrated_session, batch.id)[0]

    assert "conflicting_duplicate_in_file" in json.loads(record.validation_warnings_json)
    assert json.loads(record.raw_payload_json)["payload"]["variants"][0]["last name"] == "Kumari"


def test_event_key_refusal_is_scoped_per_issuer(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    for revision, issuer in (("r-a", "issuer-a"), ("r-b", "issuer-b")):
        attendance_reconciliation.create_import_batch(
            migrated_session,
            body=_batch_body(
                centre.id,
                source_revision=revision,
                source_issuer=issuer,
                logical_event_key="shared-key",
            ),
            actor_id=actor_id,
        )
    keys = migrated_session.exec(
        select(AttendanceIntakeRecord.source_issuer).where(
            AttendanceIntakeRecord.logical_event_key == "shared-key"
        )
    ).all()

    assert sorted(keys) == ["issuer-a", "issuer-b"]
