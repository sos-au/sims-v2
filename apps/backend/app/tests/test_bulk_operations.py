"""Plan 30 selected exports, profile archives and card preflight."""

from __future__ import annotations

import ast
import io
import json
from typing import Any
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes import bulk_operations as bulk_routes
from app.api.routes.bulk_operations import _require_totp
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import IdCardTemplate
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import AuthSession, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.services import id_card_paper_print, privileged_assurance
from app.services.bulk_operations import archive_entry_name
from app.services.mfa_totp import ASSURANCE_PASSWORD
from app.tests.export_assertions import UUID_RE, assert_no_uuid_in_download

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
        gender=GenderEnum.FEMALE,
        status=SangatStatus.ACTIVE,
        birth_year=1990,
    )
    session.add(person)
    session.commit()
    session.refresh(person)
    return person


def _sevadar(session: Session, centre_id: str, first_name: str) -> Sevadar:
    person = _sangat(session, centre_id, first_name)
    sevadar = Sevadar(sangat_id=person.id, status=SevadarStatus.ACTIVE, birth_year=1990)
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
    assert_no_uuid_in_download(response)
    assert "X-Generation-Id" not in response.headers
    assert response.headers["X-Selection-Revision"]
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


def test_bulk_permission_denial_audits_redacted_scope(authz_client, session: Session) -> None:
    target = _centre(session, "DENIED-TARGET")
    user_centre = _centre(session, "DENIED-USER")
    user = _admin(session, user_centre.id, "bulk-denied-admin")
    selected = _sangat(session, target.id, "Denied")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": target.id, "ids": [selected.id]},
    )

    assert response.status_code == 403
    denial = session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.denied")).one()
    assert denial.centre_id is None
    assert ast.literal_eval(denial.old_value) == {
        "centre_id": "<redacted>",
        "selection_count": 1,
    }


def test_selected_csv_rejects_changed_selection(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "STALE")
    user = _admin(session, centre.id, "bulk-stale-admin")
    selected = _sangat(session, centre.id, "Stale")
    authz_client.set_user(user)
    original_build = bulk_routes.build_sangat_list_export

    def build_then_mutate(db: Session, **kwargs: Any) -> Any:
        result = original_build(db, **kwargs)
        selected.first_name = "Changed after export"
        selected.updated_at = utc_now()
        session.add(selected)
        session.flush()
        return result

    monkeypatch.setattr(bulk_routes, "build_sangat_list_export", build_then_mutate)
    response = authz_client.post(
        f"{API}/sangat/bulk/export",
        json={"centre_id": centre.id, "ids": [selected.id]},
    )

    assert response.status_code == 409
    assert not session.exec(select(AuditLog).where(AuditLog.action == "sangat.export")).all()
    assert session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.failed")).all()


def test_totp_denial_audits_centre_and_selection_count(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "TOTP-DENIED")
    user = _admin(session, centre.id, "bulk-totp-admin")
    now = utc_now()
    auth_session = AuthSession(
        user_id=user.id,
        token_digest="token-digest",
        csrf_token="csrf-token",
        assurance_level=ASSURANCE_PASSWORD,
        user_security_version=user.security_version,
        idle_expires_at=now,
        expires_at=now,
    )
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)

    with pytest.raises(HTTPException) as exc_info:
        _require_totp(
            session,
            user,
            auth_session,
            permission="sangat.export",
            centre_id=centre.id,
            selection_count=3,
        )

    assert exc_info.value.status_code == 403
    denial = session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.denied")).one()
    assert denial.centre_id == centre.id
    assert ast.literal_eval(denial.old_value) == {"selection_count": 3}


def test_selected_profile_archive_contains_manifest(authz_client, session: Session) -> None:
    centre = _centre(session, "PROF")
    other = _centre(session, "PROF-OTHER")
    user = _admin(session, centre.id, "bulk-profile-admin")
    first = _sevadar(session, centre.id, "First")
    second = _sevadar(session, centre.id, "Second")
    outside = _sevadar(session, other.id, "Outside")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/bulk/profile-export",
        json={"centre_id": centre.id, "ids": [first.id, second.id, outside.id]},
    )

    assert response.status_code == 200, response.text
    assert_no_uuid_in_download(response)
    assert "X-Generation-Id" not in response.headers
    with ZipFile(io.BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = archive.namelist()
    assert "selection_input_revision" in manifest
    assert len(manifest["included"]) == 2
    assert manifest["excluded"] == [{"id": "<redacted>", "reason": "not_available"}]
    assert all(name in names for name in manifest["included"])
    assert all(UUID_RE.search(name.encode()) is None for name in names)
    assert all(
        UUID_RE.search(json.dumps(item).encode()) is None
        for item in manifest.get("excluded", [])
    )
    assert response.headers["X-Selection-Included"] == "2"
    assert session.exec(
        select(AuditLog).where(AuditLog.entity_type == "sevadar_profile_bulk_export")
    ).all()


def test_card_preflight_reports_missing_photo_without_writing(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "CARD")
    user = _admin(session, centre.id, "bulk-card-admin")
    sevadar = _sevadar(session, centre.id, "NoPhoto")
    authz_client.set_user(user)
    preflight_calls: list[list[str]] = []
    original_preflight = id_card_paper_print.preflight_paper_print_selection

    def track_preflight(
        db: Session, *, centre_id: str, sevadar_ids: list[str]
    ) -> list[dict[str, object]]:
        preflight_calls.append(sevadar_ids)
        return original_preflight(db, centre_id=centre_id, sevadar_ids=sevadar_ids)

    monkeypatch.setattr(id_card_paper_print, "preflight_paper_print_selection", track_preflight)

    response = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["eligible_ids"] == []
    assert payload["excluded"] == [{"id": sevadar.id, "reason": "missing_photo"}]
    assert session.exec(select(AuditLog).where(AuditLog.action == "id_card.preflight")).all()
    assert preflight_calls == [[sevadar.id]]

    photo = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="missing-file",
        content_type="image/jpeg",
    )
    session.add(photo)
    session.commit()
    session.refresh(photo)
    sevadar.photo_file_id = photo.id
    session.add(sevadar)
    session.commit()
    stale_photo = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )
    assert stale_photo.status_code == 200
    assert stale_photo.json()["excluded"] == [{"id": sevadar.id, "reason": "missing_photo"}]
    assert preflight_calls == [[sevadar.id], [sevadar.id]]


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


def test_profile_render_failure_excludes_only_failed_profile(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = _centre(session, "RENDER-FAIL")
    user = _admin(session, centre.id, "bulk-render-fail-admin")
    sevadar = _sevadar(session, centre.id, "RenderFailure")
    authz_client.set_user(user)

    def raise_failure(*args: object, **kwargs: object) -> bytes:
        raise LookupError("profile data cannot be rendered")

    monkeypatch.setattr("app.api.routes.bulk_operations.render_sevadar_profile_pdf", raise_failure)
    response = authz_client.post(
        f"{API}/sevadars/bulk/profile-export",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["excluded"] == [
        {"id": "<redacted>", "reason": "render_failed"}
    ]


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
    name = archive_entry_name("../../profile.pdf")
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


def test_card_preflight_rejects_invalid_badgy_fields(authz_client, session: Session) -> None:
    centre = _centre(session, "BADGY-INVALID")
    user = _admin(session, centre.id, "bulk-badgy-invalid-admin")
    sevadar = _sevadar(session, centre.id, "BadgyInvalid")
    template = session.exec(
        select(IdCardTemplate).where(IdCardTemplate.centre_id == centre.id)
    ).one()
    template.badgy_barcode_template = "invalid"
    session.add(template)
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sevadars/bulk/id-card-preflight",
        json={"centre_id": centre.id, "ids": [sevadar.id]},
    )

    assert response.status_code == 422
    assert session.exec(select(AuditLog).where(AuditLog.action == "id_card.preflight.failed")).all()
