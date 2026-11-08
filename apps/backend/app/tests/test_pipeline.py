"""Focused Pipeline lifecycle tests."""

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.pipeline import counts_as_sevadar, create_pipeline_for_sangat

pytestmark = pytest.mark.unit


def test_counts_as_sevadar_excludes_pipeline_status() -> None:
    assert counts_as_sevadar(SevadarStatus.ACTIVE) is True
    assert counts_as_sevadar(SevadarStatus.PIPELINE) is False
    assert counts_as_sevadar("Pipeline") is False
    assert counts_as_sevadar(None) is False


def test_create_pipeline_for_sangat_stores_only_pipeline_fields(session: Session):
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    sangat = Sangat(
        centre_id=centre.id, first_name="Amrita", last_name="Singh", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    user = User(username="pipeline-creator", email="pipeline-creator@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()

    sevadar = create_pipeline_for_sangat(
        session,
        sangat.id,
        centre.id,
        1990,
        "Engineer",
        user.id,
    )

    stored = session.exec(select(Sevadar).where(Sevadar.id == sevadar.id)).one()
    assert stored.status is SevadarStatus.PIPELINE
    assert stored.birth_year == 1990
    assert stored.current_occupation == "Engineer"
    assert stored.email is None
    assert stored.induction_completed is False


def test_waitlist_conversion_changes_only_default_queue(session: Session):
    from app.models.waitlist import WaitlistEntry, WaitlistStatus, WaitlistType
    from app.services.pipeline import apply_waitlist_checkbox

    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Amrita",
        last_name="Singh",
        title="MR",
        gender="FEMALE",
        mobile="0400000000",
    )
    session.add(sangat)
    satsang = WaitlistType(code="SATSANG", name="Satsang")
    other = WaitlistType(code="OTHER", name="Other")
    session.add(satsang)
    session.add(other)
    session.flush()
    user = User(username="pipeline-admin", email="pipeline-admin@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.add(
        WaitlistEntry(
            sangat_id=sangat.id,
            waitlist_type_id=other.id,
            centre_id=centre.id,
            original_waitlisted_at=date.today(),
        )
    )
    session.commit()

    result = apply_waitlist_checkbox(
        session,
        sangat.id,
        centre.id,
        True,
        {"birth_year": 1990, "current_occupation": "Engineer"},
        user.id,
    )
    assert result.on_waitlist is True
    assert result.sevadar is not None
    session.commit()

    apply_waitlist_checkbox(session, sangat.id, centre.id, False, None, user.id)
    session.commit()
    rows = session.exec(select(WaitlistEntry).where(WaitlistEntry.sangat_id == sangat.id)).all()
    by_type = {row.waitlist_type_id: row for row in rows}
    assert by_type[other.id].status is WaitlistStatus.WAITING
    assert by_type[other.id].deleted_at is None
    assert by_type[satsang.id].status is WaitlistStatus.REMOVED
    assert by_type[satsang.id].deleted_at is not None

    reactivated = apply_waitlist_checkbox(session, sangat.id, centre.id, True, {}, user.id)
    assert reactivated.sevadar is not None
    assert reactivated.sevadar.birth_year == 1990
    assert reactivated.sevadar.current_occupation == "Engineer"
    assert reactivated.sevadar.email is None


def test_under_fourteen_pipeline_requires_parent_contact(session: Session):
    from app.models.sevadar import EmergencyContact, EmergencyContactRelationship
    from app.services.pipeline import is_full_application_complete

    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Young",
        last_name="Person",
        title="MR",
        gender="MALE",
        mobile="0400000000",
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.PIPELINE,
        birth_year=date.today().year - 10,
        current_occupation="Student",
        email="young@example.com",
    )
    session.add(sevadar)
    session.commit()

    assert is_full_application_complete(session, sevadar.id) is False
    session.add(
        EmergencyContact(
            sevadar_id=sevadar.id,
            name="Parent Person",
            phone="0400000001",
            relationship=EmergencyContactRelationship.PARENT,
        )
    )
    session.commit()
    assert is_full_application_complete(session, sevadar.id) is True


def test_sangat_waitlist_creation_creates_pipeline(authz_client, session: Session):
    from app.models.waitlist import WaitlistType

    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    session.add(WaitlistType(code="SATSANG", name="Satsang"))
    user = User(username="sangat-admin", email="sangat-admin@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        "/api/v1/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Waitlisted",
            "last_name": "Person",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
            "waitlist": {
                "on_waitlist": True,
                "birth_year": 1990,
                "current_occupation": "Engineer",
            },
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["sevadar"]["status"] == "Pipeline"
    stored = session.exec(select(Sevadar).where(Sevadar.sangat_id == body["id"])).one()
    assert stored.email is None

    detail = authz_client.get(f"/api/v1/sangat/{body['id']}")
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["sevadar"]["status"] == "Pipeline"
    assert detail_body["is_sevadar"] is False
    assert detail_body["sevadar_id"] == stored.id
    assert detail_body["on_waitlist"] is True
    assert detail_body["sevadar"]["birth_year"] == 1990
    assert detail_body["sevadar"]["current_occupation"] == "Engineer"

    listed = authz_client.get("/api/v1/sangat", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    list_item = next(item for item in listed.json()["items"] if item["id"] == body["id"])
    assert list_item["is_sevadar"] is False

    legacy_response = authz_client.post(
        "/api/v1/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Legacy",
            "last_name": "Payload",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
            "waitlist": {
                "on_waitlist": True,
                "birth_year": 1990,
                "current_occupation": "Engineer",
                "email": "legacy@example.com",
            },
        },
    )
    assert legacy_response.status_code == 422, legacy_response.text


def test_reused_sangat_applies_requested_waitlist(authz_client, session: Session):
    from app.models.waitlist import WaitlistType

    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    candidate = Sangat(
        centre_id=centre.id,
        first_name="Existing",
        last_name="Person",
        mobile="0400000000",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id, suburb="Carlton")
    session.add_all([centre, candidate, family])
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=candidate.id))
    session.add(WaitlistType(code="SATSANG", name="Satsang"))
    user = User(username="reuse-admin", email="reuse-admin@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        "/api/v1/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Existing",
            "last_name": "Person",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "family_id": family.id,
            "duplicate_action": "USE_EXISTING",
            "duplicate_candidate_id": candidate.id,
            "duplicate_score": 100,
            "duplicate_field_decisions": {"name": "KEEP_EXISTING", "mobile": "KEEP_EXISTING"},
            "waitlist": {
                "on_waitlist": True,
                "birth_year": 1990,
                "current_occupation": "Engineer",
            },
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["id"] == candidate.id


def test_reused_sangat_preserves_existing_email_without_waitlist_email(
    authz_client, session: Session
):
    from app.models.waitlist import WaitlistType

    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    candidate = Sangat(
        centre_id=centre.id,
        first_name="Existing",
        last_name="Email",
        mobile="0400000000",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id, suburb="Carlton")
    session.add_all([centre, candidate, family, WaitlistType(code="SATSANG", name="Satsang")])
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=candidate.id))
    session.add(
        Sevadar(
            sangat_id=candidate.id,
            status=SevadarStatus.PIPELINE,
            birth_year=1985,
            current_occupation="Existing occupation",
            email="existing@example.com",
        )
    )
    user = User(username="reviewed-email-admin", email="reviewed-email-admin@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        "/api/v1/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Existing",
            "last_name": "Email",
            "gender": "FEMALE",
            "mobile": "0400000000",
            "family_id": family.id,
            "duplicate_action": "USE_EXISTING",
            "duplicate_candidate_id": candidate.id,
            "duplicate_score": 100,
            "duplicate_field_decisions": {"name": "KEEP_EXISTING"},
            "waitlist": {
                "on_waitlist": True,
                "birth_year": 1990,
                "current_occupation": "Submitted occupation",
            },
        },
    )

    assert response.status_code == 201, response.text
    stored = session.exec(select(Sevadar).where(Sevadar.sangat_id == candidate.id)).one()
    assert stored.email == "existing@example.com"
