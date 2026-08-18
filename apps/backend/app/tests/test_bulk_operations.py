"""Plan 30 selected exports, profile archives and card preflight."""

from __future__ import annotations

import io
import json
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.id_card import IdCardTemplate
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.bulk_operations import archive_entry_name

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _centre(session: Session, code: str) -> Centre:
    centre = Centre(
        name=f"Centre {code}",
        code=code,
        state="VIC",
        street_address="1 Test Street",
        suburb="Melbourne",
        postcode="3000",
    )
    session.add(centre)
    session.commit()
    session.refresh(centre)
    session.add(
        IdCardTemplate(
            centre_id=centre.id,
            template_key="PERMANENT",
            version="v1",
            sos_label="Emergency",
            return_address_label="Return to",
            badgy_barcode_template="SIMS-{token}",
            badgy_local_root="C:/SIMS",
            card_id_column="Text5",
            is_approved=True,
            is_active=True,
        )
    )
    session.commit()
    return centre


def _admin(session: Session, centre_id: str, username: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def _sangat(session: Session, centre_id: str, first_name: str) -> Sangat:
    person = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Selected",
        gender=GenderEnum.F,
        birth_year=1990,
    )
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def _sevadar(session: Session, centre_id: str, first_name: str) -> Sevadar:
    person = _sangat(session, centre_id, first_name)
    sevadar = Sevadar(sangat_id=person.id, status=SevdarStatus.ACTIVE, birth_year=1990)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def test_selected_csv_exports_are_bounded_and_scope_checked(authz_client, session: Session) -> None:
    centre = _centre(session, "BULK")
    other = _centre(session, "OTHER")
    user = _admin(session, centre.id, "bulk-admin")
    selected = _sangat(session, centre.id, "Included")
    outside = _sangat(session, other.id, "Outside")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": centre.id, "ids": [selected.id, outside.id, new_uuid()]},
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Selection-Included"] == "1"
    assert response.headers["X-Selection-Excluded"] == "2"
    assert "Included" in response.text
    assert "Outside" not in response.text

    duplicate = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": centre.id, "ids": [selected.id, selected.id]},
    )
    assert duplicate.status_code == 422

    inaccessible_only = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": centre.id, "ids": [outside.id]},
    )
    assert inaccessible_only.status_code == 422
    assert inaccessible_only.json()["detail"]["selection"]["excluded"] == [
        {"id": "<redacted>", "reason": "not_available"}
    ]
    assert session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.denied")).all()

    invalid_id = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": centre.id, "ids": ["x" * 37]},
    )
    assert invalid_id.status_code == 422


def test_selected_profile_archive_contains_manifest(authz_client, session: Session) -> None:
    centre = _centre(session, "PROF")
    user = _admin(session, centre.id, "bulk-profile-admin")
    first = _sevadar(session, centre.id, "First")
    second = _sevadar(session, centre.id, "Second")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/bulk/profile-export",
        json={"centre_id": centre.id, "ids": [first.id, second.id]},
    )

    assert response.status_code == 200, response.text
    with ZipFile(io.BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = set(archive.namelist())
    assert len(manifest["included"]) == 2
    assert all(name in names for name in manifest["included"])
    assert response.headers["X-Selection-Included"] == "2"
    assert session.exec(
        select(AuditLog).where(AuditLog.entity_type == "sevadar_profile_bulk_export")
    ).all()


def test_card_preflight_reports_missing_photo_without_writing(
    authz_client, session: Session
) -> None:
    centre = _centre(session, "CARD")
    user = _admin(session, centre.id, "bulk-card-admin")
    sevadar = _sevadar(session, centre.id, "NoPhoto")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["eligible_ids"] == []
    assert payload["excluded"] == [{"id": sevadar.id, "reason": "missing_photo"}]
    assert session.exec(select(AuditLog).where(AuditLog.action == "id_card.preflight")).all()

    sevadar.photo_file_id = "missing-file"
    session.add(sevadar)
    session.commit()
    stale_photo = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )
    assert stale_photo.status_code == 200
    assert stale_photo.json()["excluded"] == [{"id": sevadar.id, "reason": "missing_photo"}]


def test_profile_archive_overflow_is_reported_and_audited(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "OVERFLOW")
    user = _admin(session, centre.id, "bulk-overflow-admin")
    sevadar = _sevadar(session, centre.id, "Overflow")
    authz_client.set_user(user)

    def raise_overflow(*args: object, **kwargs: object) -> bytes:
        raise ValueError("Profile archive exceeds the 25 MB limit.")

    monkeypatch.setattr("app.api.routes.bulk_operations.build_profile_archive", raise_overflow)
    response = authz_client.post(
        f"{API}/sevadars/bulk/profile-export",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 413
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "sevadar.profile.export.failed")
    ).all()


def test_selected_csv_failure_is_audited(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "CSV-FAIL")
    user = _admin(session, centre.id, "bulk-csv-fail-admin")
    selected = _sangat(session, centre.id, "CsvFailure")
    authz_client.set_user(user)

    def raise_failure(*args: object, **kwargs: object) -> object:
        raise RuntimeError("export failed")

    monkeypatch.setattr("app.api.routes.bulk_operations.build_sangat_list_export", raise_failure)
    with pytest.raises(RuntimeError, match="export failed"):
        authz_client.post(
            f"{API}/sangat/bulk/export",
            json={"centre_id": centre.id, "ids": [selected.id]},
        )

    assert session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.failed")).all()


def test_profile_archive_entry_names_cannot_escape_archive_root() -> None:
    name = archive_entry_name("../../profile.pdf", "../../record")
    assert "/" not in name
    assert "\\" not in name


def test_card_preflight_requires_approved_template(authz_client, session: Session) -> None:
    centre = _centre(session, "NO-TEMPLATE")
    user = _admin(session, centre.id, "bulk-template-admin")
    sevadar = _sevadar(session, centre.id, "NoTemplate")
    template = session.exec(
        select(IdCardTemplate).where(IdCardTemplate.centre_id == centre.id)
    ).one()
    session.delete(template)
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 422
    assert session.exec(select(AuditLog).where(AuditLog.action == "id_card.preflight.failed")).all()
