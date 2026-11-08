"""Plan 15 QR credential lifecycle and centre-policy coverage."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.file import File
from app.models.qr_credential import (
    QrCredential,
    QrCredentialKind,
    QrCredentialRevocationReason,
    QrCredentialStatus,
)
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.qr_credentials import (
    QrCredentialNotFound,
    issue_qr_credential,
    resolve_qr_credential,
    restore_previous_qr_credential,
    revoke_qr_credentials,
    utc_now,
)

pytestmark = [pytest.mark.unit, pytest.mark.security]
API = "/api/v1"


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_sevadar(session: Session, centre_id: str) -> Sevadar:
    if session.get(User, "test-actor") is None:
        session.add(User(id="test-actor", username="test-actor"))
        role = session.exec(
            select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)
        ).one()
        session.add(UserCentreRole(user_id="test-actor", role_id=role.id, centre_id=None))
        session.commit()
    sangat = Sangat(
        centre_id=centre_id,
        first_name="QR",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _make_user(session: Session, username: str, centre_id: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def test_new_opaque_qr_tokens_are_stored_raw_and_centre_scoped(session: Session) -> None:
    melbourne = _make_centre(session, "MEL")
    sydney = _make_centre(session, "SYD")
    sevadar = _make_sevadar(session, melbourne.id)

    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=melbourne.id,
        actor_id="test-actor",
    )
    session.commit()

    stored = session.exec(select(QrCredential)).one()
    assert stored.kind == QrCredentialKind.OPAQUE
    assert stored.id_qr_code == issued.token
    assert (
        resolve_qr_credential(
            session,
            token=issued.token,
            centre_id=melbourne.id,
        )
        == stored
    )
    assert (
        resolve_qr_credential(
            session,
            token=issued.token,
            centre_id=sydney.id,
        )
        is None
    )


@pytest.mark.parametrize("kind", [QrCredentialKind.OPAQUE, QrCredentialKind.LEGACY])
def test_raw_historical_qr_tokens_still_resolve(session: Session, kind: QrCredentialKind) -> None:
    centre = _make_centre(session, "LEGACY-QR")
    sevadar = _make_sevadar(session, centre.id)
    token = "historical-qr-token"
    credential = QrCredential(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        id_qr_code=token,
        kind=kind,
        status=QrCredentialStatus.ACTIVE,
        issued_at=utc_now(),
        active_key=sevadar.id if kind == QrCredentialKind.OPAQUE else None,
    )
    session.add(credential)
    session.commit()
    session.refresh(credential)
    assert credential.id_qr_code == token

    resolved = resolve_qr_credential(session, token=token, centre_id=centre.id)

    assert resolved is not None
    assert resolved.id == credential.id


def test_qr_replacement_restore_and_revoke_are_audited(session: Session) -> None:
    centre = _make_centre(session, "BNE")
    sevadar = _make_sevadar(session, centre.id)

    first = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    second = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()

    assert resolve_qr_credential(session, token=first.token, centre_id=centre.id) is None
    assert resolve_qr_credential(session, token=second.token, centre_id=centre.id) is not None

    restore_previous_qr_credential(session, sevadar_id=sevadar.id, actor_id="test-actor")
    session.commit()
    assert resolve_qr_credential(session, token=first.token, centre_id=centre.id) is not None
    assert resolve_qr_credential(session, token=second.token, centre_id=centre.id) is None
    with pytest.raises(QrCredentialNotFound):
        restore_previous_qr_credential(session, sevadar_id=sevadar.id, actor_id="test-actor")

    assert (
        revoke_qr_credentials(
            session,
            sevadar_id=sevadar.id,
            actor_id="test-actor",
            reason=QrCredentialRevocationReason.CARD_RETIRED.value,
        )
        == 1
    )
    session.commit()
    assert resolve_qr_credential(session, token=first.token, centre_id=centre.id) is None
    events = session.exec(select(AuditLog).where(AuditLog.entity_type == "qr_credential")).all()
    assert {event.action for event in events} >= {
        "qr_credential.issue",
        "qr_credential.restore",
        "qr_credential.revoke",
    }
    assert all(event.new_value in {None, "[REDACTED]"} for event in events)


def test_qr_resolver_requires_centre_scope_and_does_not_leak_tokens(authz_client, session):
    centre = _make_centre(session, "ADL")
    sevadar = _make_sevadar(session, centre.id)
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-reader", centre.id)
    authz_client.set_user(user)

    resolved = authz_client.post(
        f"{API}/qr-credentials/resolve",
        json={"token": issued.token, "centre_id": centre.id},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.headers["cache-control"] == "no-store"
    assert resolved.json()["sevadar_id"] == sevadar.id
    assert "token" not in resolved.json()

    query_token = authz_client.post(
        f"{API}/qr-credentials/resolve?token={issued.token}",
        json={"token": issued.token, "centre_id": centre.id},
    )
    assert query_token.status_code == 400
    assert query_token.headers["cache-control"] == "no-store"

    invalid = authz_client.post(
        f"{API}/qr-credentials/resolve",
        json={"token": "not-a-real-credential", "centre_id": centre.id},
    )
    assert invalid.status_code == 404
    assert invalid.headers["cache-control"] == "no-store"


def test_qr_preview_discovers_centre_and_returns_gate_checklist(authz_client, session):
    centre = _make_centre(session, "ADL-PREVIEW")
    sevadar = _make_sevadar(session, centre.id)
    photo = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="qr/profile.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    session.add(photo)
    sevadar.photo_file_id = photo.id
    session.add(sevadar)
    session.commit()
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-preview", centre.id)
    authz_client.set_user(user)

    preview = authz_client.post(
        f"{API}/qr-credentials/preview",
        json={"token": issued.token},
    )
    assert preview.status_code == 200, preview.text
    assert preview.headers["cache-control"] == "no-store"
    assert preview.json()["centre_id"] == centre.id
    assert preview.json()["centre_id"] == centre.id
    assert preview.json()["person"]["display_name"] == "QR Kaur"
    assert preview.json()["person"]["photo_url"].endswith(f"{photo.id}?variant=profile")
    assert preview.json()["gates"][0]["code"] == "CENTRE_POLICY"
    assert "token" not in preview.json()

    invalid = authz_client.post(
        f"{API}/qr-credentials/preview",
        json={"token": "not-a-real-preview-token"},
    )
    assert invalid.status_code == 404
    rejected = session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).all()
    assert rejected


def test_qr_preview_returns_full_name_when_preferred_name_is_shortened(authz_client, session):
    centre = _make_centre(session, "ADL-FULL-NAME")
    sevadar = _make_sevadar(session, centre.id)
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.first_name = "Aditi"
    sangat.last_name = "Shah"
    sangat.preferred_name = "Aditi"
    session.commit()
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-preview-full-name", centre.id)
    authz_client.set_user(user)

    preview = authz_client.post(
        f"{API}/qr-credentials/preview",
        json={"token": issued.token},
    )

    assert preview.status_code == 200, preview.text
    assert preview.json()["person"]["display_name"] == "Aditi Shah"


def test_qr_check_in_records_card_scan_and_rejects_replay(authz_client, session):
    centre = _make_centre(session, "MEL-CHECKIN")
    sevadar = _make_sevadar(session, centre.id)
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-check-in", centre.id)
    authz_client.set_user(user)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": issued.token, "centre_id": centre.id},
    )
    assert checked_in.status_code == 201, checked_in.text
    assert checked_in.headers["cache-control"] == "no-store"
    assert checked_in.json()["sevadar_id"] == sevadar.id
    assert checked_in.json()["source"] == "QR"
    assert checked_in.json()["capture_method"] == "CARD_SCAN"
    assert checked_in.json()["card_reference"]

    replay = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": issued.token, "centre_id": centre.id},
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == checked_in.json()["id"]


def test_qr_lifecycle_routes_return_only_new_tokens(authz_client, session):
    centre = _make_centre(session, "HOB")
    sevadar = _make_sevadar(session, centre.id)
    other_centre = _make_centre(session, "PER")
    other_sevadar = _make_sevadar(session, other_centre.id)
    first = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-writer", centre.id)
    authz_client.set_user(user)

    unsafe_reason = authz_client.post(
        f"{API}/qr-credentials/{sevadar.id}/revoke",
        json={"reason": first.token},
    )
    assert unsafe_reason.status_code == 422

    denied = authz_client.post(
        f"{API}/qr-credentials/{other_sevadar.id}/revoke",
        json={"reason": QrCredentialRevocationReason.MANUAL_REVOKE.value},
    )
    assert denied.status_code == 403

    regenerated = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/qr-code/regenerate", json={"reason_code": "CARD_LOST"}
    )
    assert regenerated.status_code == 200, regenerated.text
    assert regenerated.headers["cache-control"] == "no-store"
    second = regenerated.json()["qr_code"]
    assert second and second != first.token
    assert regenerated.json()["has_previous_qr_code"] is True

    reverted = authz_client.post(f"{API}/sevadars/{sevadar.id}/qr-code/revert")
    assert reverted.status_code == 200, reverted.text
    assert reverted.json()["qr_code"] is None
    assert reverted.json()["has_previous_qr_code"] is False

    revoked = authz_client.post(
        f"{API}/qr-credentials/{sevadar.id}/revoke",
        json={"reason": QrCredentialRevocationReason.CARD_RETIRED.value},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {"revoked_count": 1}


def test_qr_value_column_is_id_qr_code(session: Session) -> None:
    columns = {
        column["name"] for column in inspect(session.get_bind()).get_columns("qr_credential")
    }
    assert "id_qr_code" in columns
    assert "token_digest" not in columns

    centre = _make_centre(session, "RENAMED-QR")
    sevadar = _make_sevadar(session, centre.id)
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id="test-actor"
    )
    session.commit()

    resolved = resolve_qr_credential(session, token=issued.token, centre_id=centre.id)
    assert resolved is not None
    assert resolved.id_qr_code == issued.token
