"""Plan 15 QR credential lifecycle and centre-policy coverage."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import IdCard, IdCardStatus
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
    inactive_code_message,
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


def test_qr_lifecycle_routes_never_return_tokens(authz_client, session):
    centre = _make_centre(session, "HOB")
    sevadar = _make_sevadar(session, centre.id)
    first = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-writer", centre.id)
    authz_client.set_user(user)

    regenerated = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/qr-code/regenerate", json={"reason_code": "CARD_LOST"}
    )
    assert regenerated.status_code == 200, regenerated.text
    assert regenerated.headers["cache-control"] == "no-store"
    assert "qr_code" not in regenerated.json()
    assert regenerated.json()["qr_credential_id"] != first.credential.id
    assert regenerated.json()["has_previous_qr_code"] is True

    reverted = authz_client.post(f"{API}/sevadars/{sevadar.id}/qr-code/revert")
    assert reverted.status_code == 200, reverted.text
    assert "qr_code" not in reverted.json()
    assert reverted.json()["has_previous_qr_code"] is False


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


REVOKED_TEXT = "Card revoked. Please see the admin office for details."
REPLACED_TEXT = (
    "This card has been replaced and is no longer active. Please return it to the admin office."
)
SCAN_ROUTES = ("resolve", "preview", "check-in", "check-out")


def _closed_code(
    session: Session,
    centre_id: str,
    *,
    row_status: IdCardStatus | None,
    code_status: QrCredentialStatus,
    kind: QrCredentialKind = QrCredentialKind.OPAQUE,
) -> tuple[Sevadar, str]:
    sevadar = _make_sevadar(session, centre_id)
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre_id, actor_id="test-actor"
    )
    credential = issued.credential
    credential.kind = kind
    credential.status = code_status
    if code_status != QrCredentialStatus.ACTIVE:
        credential.active_key = None
    session.add(credential)
    if row_status is not None:
        session.add(
            IdCard(
                centre_id=centre_id,
                sevadar_id=sevadar.id,
                status=row_status,
                issued_at=utc_now(),
                qr_credential_id=credential.id,
            )
        )
    session.commit()
    return sevadar, issued.token


def _scan(authz_client, route: str, token: str, centre_id: str):
    body = {"token": token} if route == "preview" else {"token": token, "centre_id": centre_id}
    return authz_client.post(f"{API}/qr-credentials/{route}", json=body)


@pytest.mark.parametrize("route", SCAN_ROUTES)
@pytest.mark.parametrize(
    ("row_status", "code_status", "expected"),
    [
        (IdCardStatus.REVOKED, QrCredentialStatus.REVOKED, REVOKED_TEXT),
        (IdCardStatus.RETURNED, QrCredentialStatus.REVOKED, REVOKED_TEXT),
        (IdCardStatus.DAMAGED_RETURNED, QrCredentialStatus.REPLACED, REPLACED_TEXT),
        (IdCardStatus.LOST, QrCredentialStatus.REPLACED, REPLACED_TEXT),
        (IdCardStatus.REPLACED, QrCredentialStatus.REPLACED, REPLACED_TEXT),
        (IdCardStatus.CANCELLED, QrCredentialStatus.REPLACED, REPLACED_TEXT),
    ],
)
def test_closed_card_code_scan_returns_410_with_the_approved_message(
    authz_client, session, route, row_status, code_status, expected
):
    centre = _make_centre(session, "GON")
    sevadar, token = _closed_code(
        session, centre.id, row_status=row_status, code_status=code_status
    )
    authz_client.set_user(_make_user(session, "qr-scanner", centre.id))

    response = _scan(authz_client, route, token, centre.id)

    assert response.status_code == 410, response.text
    assert response.json() == {"detail": expected}
    assert response.headers["cache-control"] == "no-store"
    assert sevadar.id not in response.text
    assert token not in response.text
    assert "Kaur" not in response.text
    rejected = session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).all()
    assert rejected


def test_revoked_code_scan_returns_410_with_revoked_message(authz_client, session):
    centre = _make_centre(session, "REV")
    _, token = _closed_code(
        session,
        centre.id,
        row_status=IdCardStatus.REVOKED,
        code_status=QrCredentialStatus.REVOKED,
    )
    authz_client.set_user(_make_user(session, "qr-rev", centre.id))

    response = _scan(authz_client, "resolve", token, centre.id)

    assert response.status_code == 410
    assert response.json()["detail"] == REVOKED_TEXT


def test_replaced_code_scan_returns_410_with_replaced_message(authz_client, session):
    centre = _make_centre(session, "RPL")
    _, token = _closed_code(
        session, centre.id, row_status=None, code_status=QrCredentialStatus.REPLACED
    )
    authz_client.set_user(_make_user(session, "qr-rpl", centre.id))

    response = _scan(authz_client, "resolve", token, centre.id)

    assert response.status_code == 410
    assert response.json()["detail"] == REPLACED_TEXT


def test_cancelled_new_card_scan_shows_replaced_message(authz_client, session):
    centre = _make_centre(session, "CNL")
    _, token = _closed_code(
        session,
        centre.id,
        row_status=IdCardStatus.CANCELLED,
        code_status=QrCredentialStatus.REVOKED,
    )
    authz_client.set_user(_make_user(session, "qr-cnl", centre.id))

    response = _scan(authz_client, "resolve", token, centre.id)

    assert response.status_code == 410
    assert response.json()["detail"] == REPLACED_TEXT


def test_legacy_replaced_code_shows_replaced_message(authz_client, session):
    centre = _make_centre(session, "LGC")
    _, token = _closed_code(
        session,
        centre.id,
        row_status=None,
        code_status=QrCredentialStatus.REPLACED,
        kind=QrCredentialKind.LEGACY,
    )
    authz_client.set_user(_make_user(session, "qr-lgc", centre.id))

    response = _scan(authz_client, "resolve", token, centre.id)

    assert response.status_code == 410
    assert response.json()["detail"] == REPLACED_TEXT


def test_revoked_card_code_after_issue_new_card_still_shows_revoked_message(authz_client, session):
    centre = _make_centre(session, "ISN")
    sevadar, old_token = _closed_code(
        session,
        centre.id,
        row_status=IdCardStatus.REVOKED,
        code_status=QrCredentialStatus.REVOKED,
    )
    old_row = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    new_code = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id="test-actor"
    )
    new_row = IdCard(
        centre_id=centre.id,
        sevadar_id=sevadar.id,
        status=IdCardStatus.DRAFT,
        issued_at=utc_now(),
        qr_credential_id=new_code.credential.id,
        replaces_id=old_row.id,
        active_key=sevadar.id,
    )
    session.add(new_row)
    session.flush()
    old_row.replaced_by_id = new_row.id
    session.add(old_row)
    session.commit()
    authz_client.set_user(_make_user(session, "qr-isn", centre.id))

    old = _scan(authz_client, "resolve", old_token, centre.id)
    new = _scan(authz_client, "resolve", new_code.token, centre.id)

    assert old.status_code == 410
    assert old.json()["detail"] == REVOKED_TEXT
    assert new.status_code == 200


def test_unknown_code_scan_still_404(authz_client, session):
    centre = _make_centre(session, "UNK")
    authz_client.set_user(_make_user(session, "qr-unk", centre.id))

    response = _scan(authz_client, "resolve", "no-such-code", centre.id)

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "Scan QR code cannot be completed because SIMS does not recognise this QR code. "
        "Ask the sevadar for their current card, or find the sevadar by name, then try again."
    )
    assert response.headers["cache-control"] == "no-store"


def test_expired_code_scan_is_plain_404(authz_client, session):
    centre = _make_centre(session, "EXP")
    _, token = _closed_code(
        session, centre.id, row_status=None, code_status=QrCredentialStatus.EXPIRED
    )
    authz_client.set_user(_make_user(session, "qr-exp", centre.id))

    assert _scan(authz_client, "resolve", token, centre.id).status_code == 404


@pytest.mark.parametrize(
    ("route", "action"),
    [
        ("resolve", "Scan QR code"),
        ("preview", "Scan QR code"),
        ("check-in", "Check in"),
        ("check-out", "Check out"),
    ],
)
def test_inactive_code_from_other_centre_is_plain_404(authz_client, session, route, action):
    home = _make_centre(session, "HOM")
    other = _make_centre(session, "OTH")
    _, token = _closed_code(
        session,
        home.id,
        row_status=IdCardStatus.REVOKED,
        code_status=QrCredentialStatus.REVOKED,
    )
    authz_client.set_user(_make_user(session, "qr-other", other.id))

    response = _scan(authz_client, route, token, other.id)

    assert response.status_code == 404
    assert response.json()["detail"] == (
        f"{action} cannot be completed because SIMS does not recognise this QR code. "
        "Ask the sevadar for their current card, or find the sevadar by name, then try again."
    )
    assert inactive_code_message(session, token=token, centre_id=other.id) is None
    assert inactive_code_message(session, token=token, centre_id=home.id) == REVOKED_TEXT


def test_scan_response_has_no_name(authz_client, session):
    centre = _make_centre(session, "NAM")
    _, token = _closed_code(
        session,
        centre.id,
        row_status=IdCardStatus.REVOKED,
        code_status=QrCredentialStatus.REVOKED,
    )
    authz_client.set_user(_make_user(session, "qr-nam", centre.id))

    response = _scan(authz_client, "resolve", token, centre.id)

    assert "Kaur" not in response.text


def test_closed_code_scan_is_still_audited(authz_client, session):
    centre = _make_centre(session, "AUD")
    _, token = _closed_code(
        session,
        centre.id,
        row_status=IdCardStatus.REVOKED,
        code_status=QrCredentialStatus.REVOKED,
    )
    authz_client.set_user(_make_user(session, "qr-aud", centre.id))

    assert _scan(authz_client, "resolve", token, centre.id).status_code == 410

    rejected = session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).all()
    assert rejected


def test_resolve_refusal_messages_use_the_message_standard(authz_client, session):
    centre = _make_centre(session, "MSG")
    user = _make_user(session, "qr-msg", centre.id)
    authz_client.set_user(user)

    missing_centre = authz_client.post(
        f"{API}/qr-credentials/resolve", json={"token": "x", "centre_id": "no-such-centre"}
    )

    assert missing_centre.status_code == 404
    assert missing_centre.json()["detail"] == (
        "Scan QR code cannot be completed because the centre you chose does not exist in SIMS. "
        "Choose a centre from the list, then try again."
    )


def test_resolve_rate_limit_message_uses_the_message_standard(authz_client, session):
    from app.services.qr_credentials import RESOLUTION_MAX_REQUESTS

    centre = _make_centre(session, "RTE")
    authz_client.set_user(_make_user(session, "qr-rte", centre.id))
    for _ in range(RESOLUTION_MAX_REQUESTS):
        assert _scan(authz_client, "resolve", "no-such-code", centre.id).status_code == 404

    response = _scan(authz_client, "resolve", "no-such-code", centre.id)

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "Scan QR code cannot be completed because too many QR codes were scanned in a short "
        "time. Wait one minute, then try again."
    )


def test_check_in_unknown_code_message_names_check_in(authz_client, session):
    centre = _make_centre(session, "CIU")
    authz_client.set_user(_make_user(session, "qr-ciu", centre.id))

    response = _scan(authz_client, "check-in", "no-such-code", centre.id)

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "Check in cannot be completed because SIMS does not recognise this QR code. "
        "Ask the sevadar for their current card, or find the sevadar by name, then try again."
    )


def test_check_in_unknown_seva_area_message(authz_client, session):
    centre = _make_centre(session, "CIA")
    _, token = _closed_code(
        session, centre.id, row_status=None, code_status=QrCredentialStatus.ACTIVE
    )
    authz_client.set_user(_make_user(session, "qr-cia", centre.id))

    response = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id, "seva_area_id": "no-such-area"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "Check in cannot be completed because the seva area you chose does not exist in SIMS. "
        "Choose a seva area from the list, then try again."
    )


def test_preview_unknown_code_message_names_scan(authz_client, session):
    centre = _make_centre(session, "PVU")
    authz_client.set_user(_make_user(session, "qr-pvu", centre.id))

    response = _scan(authz_client, "preview", "no-such-code", centre.id)

    assert response.status_code == 404
    assert response.json()["detail"].startswith(
        "Scan QR code cannot be completed because SIMS does not recognise this QR code."
    )
