"""Decision 022 attendance intake and reconciliation behaviour."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.attendance import SevadarAttendance
from app.models.attendance_intake import TemporaryCardIssueRequest, TemporarySubjectCreate
from app.models.attendance_reconciliation import (
    AttendanceDecisionCommand,
    AttendanceImportBatchCreate,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectKind,
    IntakeRecordState,
    ReconciliationDecisionType,
    TemporaryCardTransitionType,
)
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevdarStatus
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
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Asha",
        last_name="Singh",
        mobile="0400000001",
        email="asha@example.invalid",
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevdarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    return centre, user.id, sevadar


def _batch_body(
    centre_id: str, *, source_revision: str = "2026-08-19"
) -> AttendanceImportBatchCreate:
    return AttendanceImportBatchCreate(
        centre_id=centre_id,
        source_system="legacy-register",
        source_issuer="register-v1",
        source_revision=source_revision,
        rows=[
            AttendanceImportRow(
                source_row_reference="row-1",
                first_name="Asha",
                last_name="Singh",
                mobile="0400000001",
                email="asha@example.invalid",
                event_time=datetime(2026, 8, 19, 10, tzinfo=UTC),
                payload={"source": "register"},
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


def test_decision_rejects_target_from_other_centre(migrated_session: Session) -> None:
    centre, actor_id, _ = _world(migrated_session)
    other = Centre(name="Target Centre", code=f"IMP-{new_uuid()[-8:].upper()}", state="QLD")
    migrated_session.add(other)
    migrated_session.flush()
    other_sangat = Sangat(centre_id=other.id, first_name="Other")
    migrated_session.add(other_sangat)
    migrated_session.flush()
    other_sevadar = Sevadar(sangat_id=other_sangat.id, status=SevdarStatus.ACTIVE)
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
    from app.models.attendance_reconciliation import TemporaryCardTransitionCommand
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
        body=TemporaryCardIssueRequest(centre_id=centre.id, idempotency_key="card-issue-key-0001"),
        actor_id=actor_id,
    )
    issue_replay = temporary_subject.issue_temporary_card(
        migrated_session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(centre_id=centre.id, idempotency_key="card-issue-key-0001"),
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


def test_attendance_csv_parser_maps_supplied_export() -> None:
    csv_data = (
        "ID,first name,last name,phone number,center location,checkin time,"
        "checkout time,email address,vaccination status,visitor status,company name,"
        "signed declaration\n"
        "001,Alex,Sample,0491 570 006,Example Centre,01/01/2025 09:00,01/01/2025 09:30,"
        ",Unspecified,SEVADAR,Example Company,TRUE\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data)

    assert len(rows) == 1
    assert rows[0].source_row_reference == "001"
    assert rows[0].centre_location == "Example Centre"
    assert rows[0].event_time == datetime(2025, 1, 1, 9, 0)
    assert rows[0].payload["signed declaration"] == "TRUE"


def test_attendance_csv_parser_accepts_tab_delimited_export() -> None:
    csv_data = (
        "ID\tfirst name\tlast name\tphone number\tcenter location\tcheckin time\t"
        "checkout time\temail address\tvaccination status\tvisitor status\tcompany name\t"
        "signed declaration\n"
        "001\tAlex\tSample\t0491 570 006\tExample Centre\t01/01/2025 09:00\t01/01/2025 09:30\t"
        "\tUnspecified\tSEVADAR\tExample Company\tTRUE\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data)

    assert rows[0].last_name == "Sample"


def test_attendance_csv_parser_allows_ignored_columns_to_be_absent() -> None:
    csv_data = (
        "ID,first name,last name,phone number,checkin time,checkout time\n"
        "001,Alex,Sample,0491 570 006,01/01/2025 09:00,01/01/2025 09:30\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data)

    assert rows[0].email is None
    assert rows[0].company_name is None


def test_attendance_csv_parser_allows_checkout_column_to_be_absent() -> None:
    csv_data = (
        "ID,first name,last name,phone number,checkin time\n"
        "001,Alex,Sample,0491 570 006,01/01/2025 09:00\n"
    ).encode()

    rows = attendance_reconciliation.parse_attendance_csv(csv_data)

    assert rows[0].event_time == datetime(2025, 1, 1, 9, 0)
    assert rows[0].event_end_time is None


def test_attendance_csv_parser_rejects_missing_header() -> None:
    with pytest.raises(ValueError, match="CSV headers missing"):
        attendance_reconciliation.parse_attendance_csv(b"ID,first name\n1,Asha\n")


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
