"""QR check-out and preview parity route coverage."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

import app.api.routes.qr_credentials as qr_routes
from app.core.time import centre_today, utc_now
from app.models.attendance import AttendanceCaptureMethod, AttendanceSource, SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.operational_placement import PlacementCreate
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import operational_placement as placement_service
from app.services.qr_credentials import issue_qr_credential

pytestmark = [pytest.mark.unit, pytest.mark.security]
API = "/api/v1"
BUSY_TEXT = (
    "Check out cannot be completed because SIMS is busy with another request. "
    "Wait a few seconds, then try again."
)
NO_OPEN_TEXT = (
    "Check out cannot be completed because this sevadar has no open check-in today. "
    "Check the sevadar in first, then try again."
)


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
    sangat = Sangat(centre_id=centre_id, first_name="QR", last_name="Test")
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _make_user(
    session: Session, username: str, centre_id: str, role_name: Role = Role.CENTRE_ADMIN
) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role = session.exec(select(RoleModel).where(RoleModel.name == role_name.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def _issue(session: Session, centre_id: str) -> tuple[Sevadar, str]:
    sevadar = _make_sevadar(session, centre_id)
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre_id,
        actor_id="test-actor",
    )
    session.commit()
    return sevadar, issued.token


def test_qr_check_out_closes_open_session_and_returns_record(authz_client, session: Session):
    centre = _make_centre(session, "QR-OUT")
    sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out", centre.id)
    authz_client.set_user(user)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )
    assert checked_in.status_code == 201, checked_in.text

    checked_out = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert checked_out.status_code == 200, checked_out.text
    assert checked_out.headers["cache-control"] == "no-store"
    assert checked_out.json()["id"] == checked_in.json()["id"]
    assert checked_out.json()["sevadar_id"] == sevadar.id
    assert checked_out.json()["end_time"] is not None
    assert checked_out.json()["event_end_time"] is not None
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.check_out")
    ).first()


def test_qr_check_out_uses_open_placement_centre_for_lookup_and_audit(
    authz_client, session: Session
):
    home = _make_centre(session, "QR-PLACEMENT-HOME")
    operational = _make_centre(session, "QR-PLACEMENT-OPS")
    sevadar, token = _issue(session, home.id)
    placement_service.create_placement(
        session,
        sevadar_id=sevadar.id,
        body=PlacementCreate(centre_id=operational.id, reason="QR checkout"),
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-check-out-placement", home.id)
    centre_admin = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=centre_admin.id, centre_id=operational.id))
    session.commit()
    authz_client.set_user(user)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": operational.id},
    )
    assert checked_in.status_code == 201, checked_in.text

    checked_out = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": home.id},
    )

    assert checked_out.status_code == 200, checked_out.text
    audit = session.exec(
        select(AuditLog).where(
            AuditLog.action == "attendance.checkout",
            AuditLog.entity_id == checked_in.json()["id"],
        )
    ).one()
    assert audit.centre_id == operational.id


def test_profile_checkout_and_today_use_open_placement_centre_without_query_centre(
    authz_client, session: Session
):
    home = _make_centre(session, "PROFILE-PLACEMENT-HOME")
    operational = _make_centre(session, "PROFILE-PLACEMENT-OPS")
    sevadar, token = _issue(session, home.id)
    placement_service.create_placement(
        session,
        sevadar_id=sevadar.id,
        body=PlacementCreate(centre_id=operational.id, reason="Profile checkout"),
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "profile-check-out-placement", operational.id)
    authz_client.set_user(user)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": operational.id},
    )
    assert checked_in.status_code == 201, checked_in.text

    today = authz_client.get(f"{API}/sevadars/{sevadar.id}/attendance/today")
    assert today.status_code == 200, today.text
    assert today.json()["status"] == "CHECKED_IN"
    checked_out = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance/checkout")

    assert checked_out.status_code == 200, checked_out.text
    audit = session.exec(
        select(AuditLog).where(
            AuditLog.action == "attendance.checkout",
            AuditLog.entity_id == checked_in.json()["id"],
        )
    ).one()
    assert audit.centre_id == operational.id


def test_qr_check_out_lock_contention_is_retryable_and_audited(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _make_centre(session, "QR-BUSY")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-busy", centre.id)
    authz_client.set_user(user)

    def raise_busy(_db, _sevadar_id):
        raise OperationalError("UPDATE sevadar", {}, RuntimeError("database is locked"))

    monkeypatch.setattr(qr_routes, "lock_active_sevadar", raise_busy)
    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": BUSY_TEXT}
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).first()


def test_qr_check_out_open_row_select_contention_is_retryable_and_audited(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _make_centre(session, "QR-SELECT-BUSY")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-select-busy", centre.id)
    authz_client.set_user(user)

    def raise_busy(_db, **_kwargs):
        raise OperationalError("SELECT attendance", {}, RuntimeError("database is locked"))

    monkeypatch.setattr(qr_routes, "_open_attendance_row", raise_busy)
    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": BUSY_TEXT}
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).first()


def test_qr_check_out_update_contention_is_retryable_and_audited(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _make_centre(session, "QR-UPDATE-BUSY")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-update-busy", centre.id)
    authz_client.set_user(user)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )
    assert checked_in.status_code == 201, checked_in.text
    original_execute = session.execute

    def raise_update_busy(statement, *args, **kwargs):
        if "UPDATE sevadar_attendance SET end_time" in str(statement):
            raise OperationalError("UPDATE attendance", {}, RuntimeError("database is locked"))
        return original_execute(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", raise_update_busy)
    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": BUSY_TEXT}
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).first()
    row = session.get(SevadarAttendance, checked_in.json()["id"])
    assert row is not None
    assert row.end_time is None


def test_qr_check_out_status_rejection_is_audited_and_preserved(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _make_centre(session, "QR-INACTIVE")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-inactive", centre.id)
    authz_client.set_user(user)

    def reject_inactive(_db, _sevadar_id):
        raise HTTPException(
            status_code=409,
            detail="Sevadar is not active",
            headers={"X-Rejection-Reason": "inactive"},
        )

    monkeypatch.setattr(qr_routes, "lock_active_sevadar", reject_inactive)
    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Sevadar is not active"}
    assert response.headers["x-rejection-reason"] == "inactive"
    assert response.headers["cache-control"] == "no-store"
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).first()


def test_qr_check_out_without_open_session_returns_exact_conflict(authz_client, session: Session):
    centre = _make_centre(session, "QR-NONE")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-none", centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": NO_OPEN_TEXT}
    assert session.exec(select(SevadarAttendance)).all() == []


def test_qr_check_out_requires_attendance_qr(authz_client, session: Session):
    centre = _make_centre(session, "QR-READ")
    _sevadar, token = _issue(session, centre.id)
    viewer = _make_user(session, "qr-check-out-viewer", centre.id, Role.VIEWER)
    authz_client.set_user(viewer)

    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 403


def test_qr_check_out_rejects_query_token(authz_client, session: Session):
    centre = _make_centre(session, "QR-QUERY")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-query", centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/qr-credentials/check-out?token={token}",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 400
    assert response.headers["cache-control"] == "no-store"


def test_qr_check_out_unknown_token_records_rejected_resolution(authz_client, session: Session):
    centre = _make_centre(session, "QR-UNKNOWN")
    user = _make_user(session, "qr-check-out-unknown", centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": "not-a-real-credential", "centre_id": centre.id},
    )

    assert response.status_code == 404
    assert response.json() == {
        "detail": (
            "Check out cannot be completed because SIMS does not recognise this QR code. "
            "Ask the sevadar for their current card, or find the sevadar by name, "
            "then try again."
        )
    }
    rejected = session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).all()
    assert rejected


def test_qr_check_out_respects_centre_scope(authz_client, session: Session):
    centre = _make_centre(session, "QR-SCOPE-A")
    foreign = _make_centre(session, "QR-SCOPE-B")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-check-out-scope", foreign.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )
    assert response.status_code == 403


def test_qr_preview_uses_accessible_operational_centre(authz_client, session: Session):
    home = _make_centre(session, "QR-PREVIEW-HOME")
    operational = _make_centre(session, "QR-PREVIEW-OPS")
    sevadar, token = _issue(session, home.id)
    placement_service.create_placement(
        session,
        sevadar_id=sevadar.id,
        body=PlacementCreate(centre_id=operational.id, reason="QR preview"),
        actor_id="test-actor",
    )
    session.commit()
    user = _make_user(session, "qr-preview-ops", operational.id)
    authz_client.set_user(user)

    preview = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})

    assert preview.status_code == 200, preview.text
    assert preview.json()["centre_id"] == operational.id


def test_qr_preview_attendance_timestamp_only_for_open_session(authz_client, session: Session):
    centre = _make_centre(session, "QR-PREVIEW-TIME")
    _sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-preview-time", centre.id)
    authz_client.set_user(user)

    before = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})
    assert before.status_code == 200, before.text
    assert before.json()["attendance_status"] == "NONE"
    assert before.json()["attendance_started_at"] is None

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )
    assert checked_in.status_code == 201, checked_in.text

    open_preview = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})
    assert open_preview.status_code == 200, open_preview.text
    assert open_preview.json()["attendance_status"] == "CHECKED_IN"
    assert open_preview.json()["attendance_started_at"] is not None

    closed = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )
    assert closed.status_code == 200, closed.text
    after = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})
    assert after.status_code == 200, after.text
    assert after.json()["attendance_status"] == "CHECKED_OUT"
    assert after.json()["attendance_started_at"] is None


def test_qr_preview_non_active_status_is_not_allowed(authz_client, session: Session):
    centre = _make_centre(session, "QR-PREVIEW-BLOCKED")
    sevadar, token = _issue(session, centre.id)
    sevadar.status = SevadarStatus.BLOCKED
    session.add(sevadar)
    session.commit()
    user = _make_user(session, "qr-preview-blocked", centre.id)
    authz_client.set_user(user)

    preview = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})

    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["person_status"] == "Blocked"
    assert body["blocked_reason"]
    assert body["can_check_in"] is False
    assert body["blocked_reason"] != "Sevadar is not active"


def test_qr_check_out_replaced_code_returns_410(authz_client, session: Session):
    from app.models.qr_credential import QrCredential, QrCredentialStatus

    centre = _make_centre(session, "QR-REPL")
    _sevadar, token = _issue(session, centre.id)
    credential = session.exec(select(QrCredential).where(QrCredential.id_qr_code == token)).one()
    credential.status = QrCredentialStatus.REPLACED
    credential.active_key = None
    session.add(credential)
    session.commit()
    authz_client.set_user(_make_user(session, "qr-check-out-repl", centre.id))

    response = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 410
    assert response.json() == {
        "detail": (
            "This card has been replaced and is no longer active. "
            "Please return it to the admin office."
        )
    }
    assert response.headers["cache-control"] == "no-store"
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).all()


def test_qr_check_in_response_hides_details_from_qr_only_user(authz_client, session: Session):
    centre = _make_centre(session, "QR-HIDE")
    _sevadar, token = _issue(session, centre.id)
    scanner = _make_user(session, "qr-only-scanner", centre.id, Role.QR_CHECKIN)
    authz_client.set_user(scanner)

    response = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )

    assert response.status_code == 201, response.text
    assert response.json()["seva_area"] is None
    assert response.json()["manual_reason"] is None


def _open_v1_row(
    session: Session, sevadar: Sevadar, centre_id: str, at: datetime, day: date
) -> str:
    row = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre_id,
        start_time=at,
        event_time=at,
        business_day=day,
        source=AttendanceSource.LEGACY,
        capture_method=AttendanceCaptureMethod.IMPORT,
    )
    session.add(row)
    session.commit()
    return row.id


def _still_open(session: Session, attendance_id: str) -> bool:
    session.expire_all()
    row = session.get(SevadarAttendance, attendance_id)
    return row is not None and row.end_time is None


def test_qr_check_in_ignores_open_v1_row_from_earlier_today(authz_client, session: Session):
    centre = _make_centre(session, "QR-V1-IN")
    sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-v1-check-in", centre.id)
    authz_client.set_user(user)
    today = centre_today(session, centre.id)
    v1_id = _open_v1_row(session, sevadar, centre.id, utc_now() - timedelta(hours=2), today)

    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )

    assert checked_in.status_code == 201, checked_in.text
    assert checked_in.json()["id"] != v1_id
    assert checked_in.json()["source"] == "QR"
    assert checked_in.json()["business_day"] == today.isoformat()
    assert _still_open(session, v1_id)


def test_qr_check_out_closes_live_session_not_later_open_v1_row(authz_client, session: Session):
    centre = _make_centre(session, "QR-V1-OUT")
    sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-v1-check-out", centre.id)
    authz_client.set_user(user)
    checked_in = authz_client.post(
        f"{API}/qr-credentials/check-in",
        json={"token": token, "centre_id": centre.id},
    )
    assert checked_in.status_code == 201, checked_in.text
    live = session.get(SevadarAttendance, checked_in.json()["id"])
    assert live is not None and live.event_time is not None and live.business_day is not None
    # Later than the live session, so a reader that ignores the source would pick it.
    v1_at = live.event_time + timedelta(minutes=1)
    v1_id = _open_v1_row(session, sevadar, centre.id, v1_at, live.business_day)

    checked_out = authz_client.post(
        f"{API}/qr-credentials/check-out",
        json={"token": token, "centre_id": centre.id},
    )

    assert checked_out.status_code == 200, checked_out.text
    assert checked_out.json()["id"] == live.id
    assert checked_out.json()["end_time"] is not None
    assert _still_open(session, v1_id)


def test_open_v1_row_today_is_not_a_live_check_in(authz_client, session: Session):
    centre = _make_centre(session, "QR-V1-STATUS")
    sevadar, token = _issue(session, centre.id)
    user = _make_user(session, "qr-v1-status", centre.id)
    authz_client.set_user(user)
    v1_id = _open_v1_row(session, sevadar, centre.id, utc_now(), centre_today(session, centre.id))

    preview = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})
    today = authz_client.get(f"{API}/sevadars/{sevadar.id}/attendance/today")
    checkout = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance/checkout")

    assert preview.status_code == 200, preview.text
    assert preview.json()["attendance_status"] == "NONE"
    assert preview.json()["attendance_started_at"] is None
    assert today.status_code == 200, today.text
    assert today.json()["status"] == "NONE"
    assert checkout.status_code == 409
    assert checkout.json() == {"detail": "No open check-in for today"}
    assert _still_open(session, v1_id)
