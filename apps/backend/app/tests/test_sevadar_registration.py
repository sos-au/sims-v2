"""Sevadar registration profile-field coverage."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from pydantic import ValidationError
from sqlmodel import Session, select

from app.api.routes.sevadars import SevadarRegister
from app.main import MAX_SEVADAR_JSON_BYTES
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole


def test_malformed_emergency_contact_decision_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SevadarRegister.model_validate(
            {
                "centre_id": "centre-1",
                "first_name": "Synthetic",
                "gender": "FEMALE",
                "duplicate_field_decisions": {
                    "emergency_contacts": [
                        {
                            "contact": {"name": "Alex", "phone": "0400333444"},
                            "decision": [],
                        }
                    ]
                },
            }
        )


def test_register_email_and_occupation_are_optional_and_blank_becomes_none() -> None:
    omitted = SevadarRegister.model_validate(
        {
            "centre_id": "centre-1",
            "first_name": "Synthetic",
            "last_name": "Person",
            "suburb": "Clayton",
            "gender": "FEMALE",
        }
    )
    blank = SevadarRegister.model_validate(
        {
            "centre_id": "centre-1",
            "first_name": "Synthetic",
            "last_name": "Person",
            "suburb": "Clayton",
            "gender": "FEMALE",
            "email": "  ",
            "current_occupation": "",
        }
    )
    for body in (omitted, blank):
        assert body.email is None
        assert body.current_occupation is None


pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _make_centre(session: Session) -> Centre:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session) -> User:
    user = User(username="sevadar-admin", email="sevadar-admin@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_sevadar_creation_issues_qr_and_returns_sangat_fields(authz_client, session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Amrita",
            "middle_name": "Kaur",
            "last_name": "Singh",
            "title": "OTHER",
            "gender": "FEMALE",
            "suburb": "Carlton",
            "contact_preference": "NO",
            "comments": "Call after 6 pm",
            "mobile": "0400000000",
            "birth_year": 1990,
            "email": "amrita@example.com",
            "current_occupation": "Nurse",
            "status": "Active",
        },
    )

    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    created = response.json()
    assert created["title"] == "OTHER"
    assert created["middle_name"] == "Kaur"
    assert created["contact_preference"] == "NO"
    assert created["comments"] == "Call after 6 pm"
    assert created["human_ref"].startswith("SVD-MEL-")
    assert created["sangat_human_ref"].startswith("SGT-MEL-")
    assert "qr_code" not in created
    assert created["qr_credential_id"]

    profile = authz_client.get(f"{API}/sevadars/{created['id']}")

    assert profile.status_code == 200, profile.text
    data = profile.json()
    assert data["centre_id"] == centre.id
    assert data["centre_name"] == "Melbourne"
    assert data["title"] == "OTHER"
    assert data["middle_name"] == "Kaur"
    assert data["contact_preference"] == "NO"
    assert data["comments"] == "Call after 6 pm"
    assert data["human_ref"] == created["human_ref"]
    assert data["sangat_human_ref"] == created["sangat_human_ref"]
    listed = authz_client.get(f"{API}/sevadars", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["human_ref"] == created["human_ref"]
    assert "qr_code" not in data
    assert data["qr_credential_id"] == created["qr_credential_id"]

    sangat = Sangat(
        centre_id=centre.id,
        first_name="Direct",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)

    direct_response = authz_client.post(
        f"{API}/sevadars",
        json={"sangat_id": sangat.id, "status": "Pipeline"},
    )

    assert direct_response.status_code == 201, direct_response.text
    assert direct_response.headers["cache-control"] == "no-store"
    assert direct_response.json()["status"] == "Pipeline"
    assert "qr_code" not in direct_response.json()

    active_sangat = Sangat(
        centre_id=centre.id,
        first_name="Direct Active",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(active_sangat)
    session.commit()
    active_response = authz_client.post(
        f"{API}/sevadars",
        json={"sangat_id": active_sangat.id, "status": "Active"},
    )
    assert active_response.status_code == 422, active_response.text
    assert "full registration route" in active_response.json()["detail"]


def test_register_with_family_id_links_existing_family_without_creating_one(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    family = Family(centre_id=centre.id, suburb="Carlton")
    session.add(family)
    session.commit()
    session.refresh(family)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Existing",
            "last_name": "Family",
            "gender": "FEMALE",
            "family_id": family.id,
            "status": "Pipeline",
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["suburb"] == "Carlton"
    assert len(session.exec(select(Family)).all()) == 1
    links = session.exec(select(FamilySangat).where(FamilySangat.family_id == family.id)).all()
    assert len(links) == 1


def test_register_existing_family_uses_family_suburb_for_duplicate_matching(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    centre.duplicate_match_threshold = 100
    session.add(centre)
    session.commit()
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    candidate = Sangat(
        centre_id=centre.id,
        first_name="Exact",
        last_name="Match",
        mobile="0400111222",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id, suburb="Carlton")
    session.add_all([candidate, family])
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=candidate.id))
    session.commit()

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Exact",
            "last_name": "Match",
            "gender": "FEMALE",
            "mobile": "0400111222",
            "family_id": family.id,
            "status": "Pipeline",
        },
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "DUPLICATE_REVIEW_REQUIRED"
    assert detail["candidates"][0]["score"] == 100


def test_register_with_family_id_and_suburb_is_rejected(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Both",
            "last_name": "Choices",
            "gender": "FEMALE",
            "family_id": "family-existing",
            "suburb": "Carlton",
            "status": "Pipeline",
        },
    )

    assert response.status_code == 422, response.text
    assert "family_id or suburb" in response.json()["detail"][0]["msg"]


def test_register_without_family_id_creates_family(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "New",
            "last_name": "Family",
            "gender": "FEMALE",
            "suburb": "Carlton",
            "status": "Pipeline",
        },
    )

    assert response.status_code == 201, response.text
    family_rows = session.exec(select(Family)).all()
    assert len(family_rows) == 1
    links = session.exec(
        select(FamilySangat).where(FamilySangat.family_id == family_rows[0].id)
    ).all()
    assert len(links) == 1


def test_register_with_invalid_or_wrong_centre_family_is_rejected(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    other = Centre(name="Other Centre", code="OTH", state="VIC")
    session.add(other)
    session.commit()
    session.refresh(other)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    family = Family(centre_id=other.id, suburb="Carlton")
    session.add(family)
    session.commit()
    session.refresh(family)

    invalid = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Invalid",
            "last_name": "Family",
            "gender": "FEMALE",
            "family_id": "00000000-0000-7000-8000-000000000001",
            "status": "Pipeline",
        },
    )
    wrong_centre = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Wrong",
            "last_name": "Centre",
            "gender": "FEMALE",
            "family_id": family.id,
            "status": "Pipeline",
        },
    )

    assert invalid.status_code == 422, invalid.text
    assert wrong_centre.status_code == 422, wrong_centre.text
    assert invalid.json()["detail"] == "family_id must reference a family in the selected centre."
    assert wrong_centre.json()["detail"] == invalid.json()["detail"]


def test_status_change_rejects_open_attendance_without_checkout(authz_client, session: Session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sangat = Sangat(centre_id=centre.id, first_name="Checked", last_name="In")
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.flush()
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=datetime(2026, 8, 1, 9),
    )
    session.add(attendance)
    session.commit()

    response = authz_client.patch(f"{API}/sevadars/{sevadar.id}", json={"status": "Closed"})

    assert response.status_code == 422, response.text
    assert (
        response.json()["detail"]
        == "This sevadar is checked in. Check the sevadar out before you change the status."
    )
    session.refresh(sevadar)
    session.refresh(attendance)
    assert sevadar.status is SevadarStatus.ACTIVE
    assert attendance.end_time is None


def test_duplicate_use_existing_honours_leave_unchanged_suburb(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Existing",
        last_name="Person",
        mobile="0400000000",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id, suburb="Oldtown")
    session.add_all([sangat, family])
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id))
    session.commit()

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Existing",
            "last_name": "Person",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "email": "submitted@example.com",
            "suburb": "Newtown",
            "status": "Pipeline",
            "duplicate_action": "USE_EXISTING",
            "duplicate_candidate_id": sangat.id,
            "duplicate_score": 90,
            "duplicate_field_decisions": {
                "name": "LEAVE_UNCHANGED",
                "mobile": "LEAVE_UNCHANGED",
                "email": "LEAVE_UNCHANGED",
                "suburb": "LEAVE_UNCHANGED",
                "emergency_contacts": {},
            },
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["email"] is None
    assert response.json()["sangat_id"] == sangat.id
    assert response.json()["suburb"] == "Oldtown"


def test_duplicate_registration_redacts_cross_centre_details(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    other = Centre(name="Other Centre", code="OTH")
    session.add(other)
    session.flush()
    user = _make_user(session)
    _assign(session, user, centre.id)
    candidate = Sangat(
        centre_id=other.id,
        first_name="Cross",
        last_name="Centre",
        mobile="0400 111 222",
        gender=GenderEnum.FEMALE,
    )
    session.add(candidate)
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Cross",
            "last_name": "Centre",
            "gender": "FEMALE",
            "mobile": "0400111222",
            "suburb": "Carlton",
            "status": "Pipeline",
        },
    )

    assert response.status_code == 409, response.text
    payload = next(
        item
        for item in response.json()["detail"]["candidates"]
        if item["candidate_id"] == candidate.id
    )
    assert payload["centre_id"] == other.id
    assert payload["first_name"] is None
    assert payload["mobile"] is None


def test_sevadar_chunked_request_body_is_bounded(client):
    payload = iter([b"{" + b'"first_name":"' + b"x" * MAX_SEVADAR_JSON_BYTES + b'"}'])

    response = client.post(
        f"{API}/sevadars",
        content=payload,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413


def test_sevadar_document_upload_is_not_json_bounded(client):
    response = client.post(
        f"{API}/sevadars/not-a-real-sevadar/documents",
        content=b"x" * (MAX_SEVADAR_JSON_BYTES + 1),
        headers={"content-type": "application/octet-stream"},
    )

    assert response.status_code == 401


def test_complete_direct_application_creates_active_sevadar(authz_client, session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Complete",
            "last_name": "Application",
            "title": "OTHER",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "suburb": "Carlton",
            "birth_year": 1990,
            "current_occupation": "Engineer",
            "email": "complete@example.com",
            "status": "Active",
            "emergency_contacts": [],
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "Active"


def test_active_registration_allows_blank_email_and_occupation(authz_client, session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Optional",
            "last_name": "Fields",
            "title": "OTHER",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "suburb": "Carlton",
            "birth_year": 1990,
            "email": "  ",
            "current_occupation": "",
            "status": "Active",
            "emergency_contacts": [],
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "Active"
    assert body["email"] is None
    assert body["current_occupation"] is None


def test_manual_active_update_requires_complete_under_fourteen_application(
    authz_client, session: Session
):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    created = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Young",
            "last_name": "Applicant",
            "title": "OTHER",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "suburb": "Carlton",
            "birth_year": date.today().year - 10,
            "current_occupation": "Student",
            "email": "young@example.com",
            "status": "Pipeline",
        },
    )
    assert created.status_code == 201, created.text
    sevadar_id = created.json()["id"]

    rejected = authz_client.patch(f"{API}/sevadars/{sevadar_id}", json={"status": "Active"})
    assert rejected.status_code == 422, rejected.text
    detail = rejected.json()["detail"]
    assert "before setting status to Active" in detail
    assert "Parent or guardian emergency contact" in detail
    assert authz_client.get(f"{API}/sevadars/{sevadar_id}").json()["status"] == "Pipeline"

    completed = authz_client.patch(
        f"{API}/sevadars/{sevadar_id}",
        json={
            "status": "Active",
            "emergency_contacts": [
                {
                    "name": "Parent Applicant",
                    "phone": "0400000001",
                    "relationship": "PARENT",
                }
            ],
        },
    )

    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "Active"


def test_direct_active_registration_rejects_incomplete_application(authz_client, session: Session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Incomplete",
            "last_name": "Applicant",
            "gender": "FEMALE",
            "status": "Active",
            "suburb": "Carlton",
        },
    )
    assert response.status_code == 422, response.text
