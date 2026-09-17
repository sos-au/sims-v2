"""Plan 07 target-centre permission regression coverage."""

from __future__ import annotations

from io import BytesIO

import pytest
from sqlmodel import Session, select

from app.models.attendance_intake import TemporaryAttendanceSubject
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Target {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_scoped_actor(session: Session, centre_x: Centre, centre_y: Centre) -> User:
    user = User(username="target-permissions", email="target-permissions@example.invalid")
    session.add(user)
    session.commit()
    session.refresh(user)

    admin_role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN)).one()
    viewer_role = session.exec(select(RoleModel).where(RoleModel.name == Role.VIEWER)).one()
    session.add_all(
        [
            UserCentreRole(user_id=user.id, role_id=admin_role.id, centre_id=centre_x.id),
            UserCentreRole(user_id=user.id, role_id=viewer_role.id, centre_id=centre_y.id),
        ]
    )
    session.commit()
    return user


def test_attendance_intake_mutation_requires_target_centre_write(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-ATT-X")
    centre_y = _make_centre(session, "TARGET-ATT-Y")
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    response = authz_client.post(
        f"{API}/attendance-intake/batches",
        data={"centre_id": centre_y.id, "source_revision": "target-revision"},
        files={
            "file": (
                "attendance.csv",
                BytesIO(
                    b"ID,First Name,Last Name,Phone Number,Checkin Time\n"
                    b"row-1,Asha,Kaur,0400111222,19/08/2026 10:00\n"
                ),
                "text/csv",
            )
        },
    )

    assert response.status_code == 403


def test_centre_mutations_require_target_centre_write(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-CENTRE-X")
    centre_y = _make_centre(session, "TARGET-CENTRE-Y")
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    updated = authz_client.patch(f"{API}/centres/{centre_y.id}", json={"name": "No access"})
    deactivated = authz_client.post(
        f"{API}/centres/{centre_y.id}/deactivate",
        json={"reason": "No access"},
    )

    assert updated.status_code == 403
    assert deactivated.status_code == 403


def test_duplicate_review_requires_target_centre_write(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-DUP-X")
    centre_y = _make_centre(session, "TARGET-DUP-Y")
    existing = Sangat(
        centre_id=centre_y.id,
        first_name="Asha",
        last_name="Kaur",
        mobile="0400111222",
        gender=GenderEnum.FEMALE,
    )
    session.add(existing)
    session.commit()
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    response = authz_client.post(
        f"{API}/sangat/duplicate-candidates",
        json={
            "centre_id": centre_y.id,
            "first_name": "Asha",
            "last_name": "Kaur",
            "mobile": "0400111222",
            "email": "asha@example.invalid",
        },
    )

    assert response.status_code == 403


def test_certificate_waiver_requires_target_centre_write(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-CERT-X")
    centre_y = _make_centre(session, "TARGET-CERT-Y")
    sangat = Sangat(
        centre_id=centre_y.id,
        first_name="Bala",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    certificate_type = CertificateType(centre_id=centre_y.id, name="Police Check", code="POLICE")
    session.add_all([sevadar, certificate_type])
    session.flush()
    certificate = SevadarCertificate(
        sevadar_id=sevadar.id,
        certificate_type_id=certificate_type.id,
    )
    session.add(certificate)
    session.commit()
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    response = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/certificates/{certificate.id}/waive",
        json={"waiver_note": "No access"},
    )

    assert response.status_code == 403


def test_temporary_subject_mutations_require_target_centre_write(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-TEMP-X")
    centre_y = _make_centre(session, "TARGET-TEMP-Y")
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    response = authz_client.post(
        f"{API}/temporary-subjects",
        json={"centre_id": centre_y.id, "first_name": "No access"},
    )

    assert response.status_code == 403


def test_temporary_subject_readers_receive_redacted_identity(authz_client, session) -> None:
    centre_x = _make_centre(session, "TARGET-READ-X")
    centre_y = _make_centre(session, "TARGET-READ-Y")
    subject = TemporaryAttendanceSubject(
        centre_id=centre_y.id,
        first_name="Sensitive",
        last_name="Subject",
        mobile="0400 111 222",
        email="sensitive@example.invalid",
    )
    session.add(subject)
    session.commit()
    actor = _make_scoped_actor(session, centre_x, centre_y)
    authz_client.set_user(actor)

    response = authz_client.get(f"{API}/temporary-subjects", params={"centre_id": centre_y.id})

    assert response.status_code == 200
    payload = response.json()["items"][0]
    assert payload["first_name"] is None
    assert payload["last_name"] is None
    assert payload["mobile"] is None
    assert payload["email"] is None
