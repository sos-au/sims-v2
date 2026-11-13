"""Attendance intake centre scope and sensitive-field authorisation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlmodel import Session, select

from app.models.attendance_reconciliation import (
    AttendanceImportBatchCreate,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceSubjectKind,
)
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import attendance_reconciliation

API = "/api/v1/attendance-intake"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit, pytest.mark.regression]


def _make_centre(session: Session, code: str, *, is_active: bool = True) -> Centre:
    centre = Centre(name=f"Intake {code}", code=code, is_active=is_active)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str | None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_record(
    session: Session, centre: Centre, actor: User, revision: str
) -> AttendanceIntakeRecord:
    batch = attendance_reconciliation.create_import_batch(
        session,
        body=AttendanceImportBatchCreate(
            centre_id=centre.id,
            source_system="intake-test",
            source_issuer=f"intake-test-{revision}",
            source_revision=revision,
            rows=[
                AttendanceImportRow(
                    source_row_reference="row-1",
                    first_name="Asha",
                    last_name="Singh",
                    mobile="0400 111 222",
                    email="asha@example.invalid",
                    centre_location="Sensitive Centre",
                    vaccination_status="PRIVATE",
                    visitor_status="SEVADAR",
                    company_name="Sensitive Company",
                    signed_declaration="TRUE",
                    event_time=datetime(2026, 8, 19, 10, tzinfo=UTC),
                    payload={"declaration": "TRUE"},
                )
            ],
        ),
        actor_id=actor.id,
    )
    return session.exec(
        select(AttendanceIntakeRecord).where(AttendanceIntakeRecord.batch_id == batch.id)
    ).one()


def test_scoped_operator_cannot_read_foreign_intake(authz_client, session: Session) -> None:
    own = _make_centre(session, "INTAKE-OWN")
    foreign = _make_centre(session, "INTAKE-FOR")
    seed_actor = _make_user(session, "intake-scope-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    operator = _make_user(session, "intake-scope")
    own_record = _make_record(session, own, seed_actor, "own-revision")
    foreign_record = _make_record(session, foreign, seed_actor, "foreign-revision")
    _assign(session, operator, Role.COORDINATOR, own.id)
    authz_client.set_user(operator)

    own_records = authz_client.get(f"{API}/records", params={"centre_id": own.id})
    foreign_records = authz_client.get(f"{API}/records", params={"centre_id": foreign.id})
    foreign_batches = authz_client.get(f"{API}/batches", params={"centre_id": foreign.id})
    foreign_detail = authz_client.get(f"{API}/records/{foreign_record.id}")

    assert own_records.status_code == 200
    assert [row["id"] for row in own_records.json()] == [own_record.id]
    assert foreign_records.status_code == 403
    assert foreign_batches.status_code == 403
    assert foreign_detail.status_code == 403


def test_direct_role_cannot_read_inactive_centre_intake(authz_client, session: Session) -> None:
    inactive = _make_centre(session, "INTAKE-IN", is_active=False)
    seed_actor = _make_user(session, "intake-inactive-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    operator = _make_user(session, "intake-inactive")
    record = _make_record(session, inactive, seed_actor, "inactive-revision")
    _assign(session, operator, Role.COORDINATOR, inactive.id)
    authz_client.set_user(operator)

    records = authz_client.get(f"{API}/records", params={"centre_id": inactive.id})
    detail = authz_client.get(f"{API}/records/{record.id}")

    assert records.status_code == 403
    assert detail.status_code == 403


def test_read_only_attendance_user_cannot_read_raw_intake_fields(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "INTAKE-RAW")
    seed_actor = _make_user(session, "intake-viewer-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    viewer = _make_user(session, "intake-viewer")
    record = _make_record(session, centre, seed_actor, "raw-revision")
    session.add(
        AttendanceMatchCandidate(
            intake_record_id=record.id,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id="candidate-id",
            score=0.9,
            signals_json='["mobile_exact"]',
            algorithm_version="test",
        )
    )
    session.commit()
    _assign(session, viewer, Role.VIEWER, centre.id)
    authz_client.set_user(viewer)

    response = authz_client.get(f"{API}/records/{record.id}")

    assert response.status_code == 200
    payload = response.json()
    for field in (
        "raw_first_name",
        "raw_last_name",
        "raw_mobile",
        "raw_email",
        "raw_centre_location",
        "raw_vaccination_status",
        "raw_visitor_status",
        "raw_company_name",
        "raw_signed_declaration",
        "normalised_name",
        "normalised_mobile",
        "normalised_email",
    ):
        assert payload[field] is None
    assert payload["event_time"] == "2026-08-19T10:00:00Z"
    assert payload["candidates"] == []


def test_attendance_operator_can_read_raw_intake_fields(authz_client, session: Session) -> None:
    centre = _make_centre(session, "INTAKE-OP")
    seed_actor = _make_user(session, "intake-operator-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    operator = _make_user(session, "intake-operator")
    record = _make_record(session, centre, seed_actor, "operator-revision")
    _assign(session, operator, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(operator)

    response = authz_client.get(f"{API}/records/{record.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["raw_first_name"] == "Asha"
    assert payload["raw_mobile"] == "0400 111 222"
    assert payload["raw_email"] == "asha@example.invalid"
    assert payload["raw_signed_declaration"] == "TRUE"
    assert payload["normalised_name"] == "asha singh"
