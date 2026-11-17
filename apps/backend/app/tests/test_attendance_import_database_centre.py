"""The import routes take no centre from the client: they always use the database centre."""

from __future__ import annotations

from io import BytesIO

import pytest
from sqlmodel import Session, select

from app.models.attendance_reconciliation import AttendanceImportBatch, IntakeRecordState
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.user import User
from app.services.attendance_import_actions import set_tag
from app.tests.test_attendance_import_actions import (
    API,
    CSV_HEADER,
    _route_user,
    _row,
    _sevadar,
    _upload,
    _world,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

URL = f"{API}/attendance-intake"
NO_HOME_CENTRE = (
    "Attendance import is not available: this database has no home centre set. "
    "Ask the system administrator to set it."
)
CSV = (
    f"{CSV_HEADER}\n9001,Asha,Singh,0400 000 001,Actions Centre,5/3/2024 20:00,,,,SEVADAR,,\n"
).encode()
ALL_CODES = {
    "attendance_import.read",
    "attendance_import.upload",
    "attendance_import.match",
    "attendance_import.delete",
    "attendance_import.bulk",
}


def _other_centre(session: Session) -> Centre:
    other = Centre(name="Other Centre", code=f"OTH-{new_uuid()[-8:].upper()}", state="VIC")
    session.add(other)
    session.commit()
    return other


def test_import_routes_use_database_centre(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    other = _other_centre(session)
    sevadar = _sevadar(session, centre.id)
    [seed] = _upload(session, centre.id, admin_id, [_row("seed")])
    authz_client.set_user(session.get(User, admin_id))

    uploaded = authz_client.post(
        f"{URL}/batches",
        data={"centre_id": other.id},
        files={"file": ("a.csv", BytesIO(CSV), "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["centre_id"] == centre.id
    batch = session.get(AttendanceImportBatch, uploaded.json()["id"])
    assert batch is not None and batch.centre_id == centre.id

    summary = authz_client.get(f"{URL}/summary", params={"centre_id": other.id})
    assert summary.status_code == 200, summary.text
    assert summary.json()["total_rows"] == 2

    table = authz_client.get(f"{URL}/people-table", params={"centre_id": other.id})
    assert table.status_code == 200, table.text
    assert table.json()["total"] == 1

    assigned = authz_client.post(
        f"{URL}/bulk/assign",
        json={
            "centre_id": other.id,
            "target_id": sevadar.id,
            "rows": [{"record_id": seed.id, "row_version": seed.row_version}],
        },
    )
    assert assigned.status_code == 200, assigned.text
    session.refresh(seed)
    assert seed.state == IntakeRecordState.PUBLISHED


def test_import_refuses_without_database_centre(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    sevadar = _sevadar(session, centre.id)
    tagged = set_tag(
        session,
        centre_id=centre.id,
        record_ids=[record.id],
        likely_contractor=True,
        actor_id=admin_id,
    )
    session.commit()
    rows = [{"record_id": record.id, "row_version": record.row_version}]
    authz_client.set_user(session.get(User, admin_id))
    for setting in session.exec(select(DatabaseCentre)).all():
        session.delete(setting)
    session.commit()

    calls = [
        authz_client.get(f"{URL}/summary"),
        authz_client.get(f"{URL}/people-table"),
        authz_client.get(f"{URL}/records"),
        authz_client.get(f"{URL}/actions"),
        authz_client.post(f"{URL}/batches", files={"file": ("a.csv", BytesIO(CSV), "text/csv")}),
        authz_client.post(
            f"{URL}/records/tag", json={"record_ids": [record.id], "likely_contractor": True}
        ),
        authz_client.post(f"{URL}/matching/run", json={}),
        authz_client.post(f"{URL}/bulk/assign", json={"target_id": sevadar.id, "rows": rows}),
        authz_client.post(f"{URL}/records/undo", json={"rows": rows, "reason": "Wrong person"}),
        authz_client.post(f"{URL}/actions/{tagged.action_id}/undo"),
    ]

    for response in calls:
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == NO_HOME_CENTRE


def test_import_refuses_permission_on_other_centre_only(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    other = _other_centre(session)
    [record] = _upload(session, centre.id, admin_id, [_row("1")])
    outsider = _route_user(session, "database-centre-outsider", ALL_CODES, other.id)
    authz_client.set_user(outsider)

    assert authz_client.get(f"{URL}/summary", params={"centre_id": other.id}).status_code == 403
    assert authz_client.get(f"{URL}/people-table").status_code == 403
    assert authz_client.get(f"{URL}/records/{record.id}").status_code == 403
    upload = authz_client.post(
        f"{URL}/batches",
        data={"centre_id": other.id},
        files={"file": ("a.csv", BytesIO(CSV), "text/csv")},
    )
    assert upload.status_code == 403
    tag = authz_client.post(
        f"{URL}/records/tag",
        json={"centre_id": other.id, "record_ids": [record.id], "likely_contractor": True},
    )
    assert tag.status_code == 403


def test_summary_has_centre_name(authz_client, session: Session) -> None:
    centre, admin_id = _world(session)
    authz_client.set_user(session.get(User, admin_id))

    response = authz_client.get(f"{URL}/summary")

    assert response.status_code == 200, response.text
    assert response.json()["centre_name"] == centre.name
