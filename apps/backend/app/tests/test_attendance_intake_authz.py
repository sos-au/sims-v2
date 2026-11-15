"""Attendance intake centre scope and sensitive-field authorisation."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO

import pytest
from sqlmodel import Session, select

from app.models.attendance_reconciliation import (
    AttendanceImportBatchCreate,
    AttendanceImportRow,
    AttendanceIntakeRecord,
)
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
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


def _assign_codes(session: Session, user: User, codes: set[str], centre_id: str) -> None:
    role = RoleModel(name=f"custom-{user.username}", label=user.username, owner_centre_id=centre_id)
    session.add(role)
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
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
    _assign_codes(session, operator, {"attendance_import.read"}, own.id)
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
    _assign_codes(session, operator, {"attendance_import.read"}, inactive.id)
    authz_client.set_user(operator)

    records = authz_client.get(f"{API}/records", params={"centre_id": inactive.id})
    detail = authz_client.get(f"{API}/records/{record.id}")

    assert records.status_code == 403
    assert detail.status_code == 403


def test_attendance_read_without_import_read_is_refused(authz_client, session: Session) -> None:
    centre = _make_centre(session, "INTAKE-RAW")
    seed_actor = _make_user(session, "intake-viewer-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    reader = _make_user(session, "intake-reader")
    record = _make_record(session, centre, seed_actor, "raw-revision")
    _assign_codes(session, reader, {"attendance.read"}, centre.id)
    authz_client.set_user(reader)

    for path in ("/records", "/batches"):
        response = authz_client.get(f"{API}{path}", params={"centre_id": centre.id})
        assert response.status_code == 403, path
    assert authz_client.get(f"{API}/records/{record.id}").status_code == 403


def test_national_viewer_cannot_read_import_rows(authz_client, session: Session) -> None:
    centre = _make_centre(session, "INTAKE-NV")
    seed_actor = _make_user(session, "intake-nv-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    viewer = _make_user(session, "intake-nv")
    record = _make_record(session, centre, seed_actor, "nv-revision")
    _assign(session, viewer, Role.NATIONAL_VIEWER, None)
    authz_client.set_user(viewer)

    assert authz_client.get(f"{API}/records", params={"centre_id": centre.id}).status_code == 403
    assert authz_client.get(f"{API}/batches", params={"centre_id": centre.id}).status_code == 403
    assert authz_client.get(f"{API}/records/{record.id}").status_code == 403


def test_upload_needs_upload_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "INTAKE-UP")
    reader = _make_user(session, "intake-up-reader")
    _assign_codes(session, reader, {"attendance_import.read"}, centre.id)
    authz_client.set_user(reader)
    csv = (
        b"ID,first name,last name,phone number,checkin time\n"
        b"001,Alex,Sample,0491 570 006,01/01/2025 09:00\n"
    )

    response = authz_client.post(
        f"{API}/batches",
        data={"centre_id": centre.id, "source_revision": "r1"},
        files={"file": ("a.csv", BytesIO(csv), "text/csv")},
    )

    assert response.status_code == 403


def test_attendance_operator_can_read_raw_intake_fields(authz_client, session: Session) -> None:
    centre = _make_centre(session, "INTAKE-OP")
    seed_actor = _make_user(session, "intake-operator-seed")
    _assign(session, seed_actor, Role.NATIONAL_ADMIN, None)
    operator = _make_user(session, "intake-operator")
    record = _make_record(session, centre, seed_actor, "operator-revision")
    _assign(session, operator, Role.NATIONAL_ADMIN, None)
    authz_client.set_user(operator)

    response = authz_client.get(f"{API}/records/{record.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["raw_first_name"] == "Asha"
    assert payload["raw_mobile"] == "0400 111 222"
    assert payload["raw_email"] == "asha@example.invalid"
    assert payload["raw_signed_declaration"] == "TRUE"
    assert payload["normalised_name"] == "asha singh"
