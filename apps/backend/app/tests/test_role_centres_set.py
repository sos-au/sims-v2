"""Set a role's centres in one save: new centres granted, unticked centres revoked."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, text
from sqlmodel import Session, select

from app.core.time import as_utc, utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"
REASON = "Match the centres this person covers."


def _centre(
    session: Session, code: str, *, parent_id: str | None = None, active: bool = True
) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, parent_centre_id=parent_id)
    centre.is_active = active
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _user(session: Session, name: str) -> User:
    user = User(username=name, email=f"{name}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _role(session: Session, role: Role) -> RoleModel:
    return session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()


def _grant(
    session: Session,
    user: User,
    role: Role | RoleModel,
    centre_id: str | None = None,
    *,
    all_centres: bool = False,
    expires_at: datetime | None = None,
) -> UserCentreRole:
    role_row = role if isinstance(role, RoleModel) else _role(session, role)
    row = UserCentreRole(
        user_id=user.id,
        role_id=role_row.id,
        centre_id=centre_id,
        all_centres=all_centres,
        expires_at=expires_at,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _national_admin(session: Session, name: str = "nat-admin", **grant) -> User:
    admin = _user(session, name)
    _grant(session, admin, Role.NATIONAL_ADMIN, **grant)
    return admin


def _set(client, user: User, role: RoleModel, **body):
    payload = {"reason": REASON, **body}
    return client.put(f"{API}/users/{user.id}/roles/{role.id}/centres", json=payload)


def _held(session: Session, user: User, role: RoleModel) -> list[UserCentreRole]:
    session.expire_all()
    return list(
        session.exec(
            select(UserCentreRole).where(
                UserCentreRole.user_id == user.id,
                UserCentreRole.role_id == role.id,
                UserCentreRole.revoked_at.is_(None),
            )
        ).all()
    )


def _audits(session: Session, user: User, action: str) -> list[AuditLog]:
    return list(
        session.exec(
            select(AuditLog).where(AuditLog.entity_id == user.id, AuditLog.action == action)
        ).all()
    )


def _ids(items: list[dict]) -> list[str]:
    return sorted(item["id"] for item in items)


def test_tour_coordinator_requires_explicit_host_grant(authz_client, session, monkeypatch):
    from app.core.config import settings

    mel = _centre(session, "MEL")
    other = _centre(session, "ADL")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:ADL")
    target = _user(session, "tour-target")
    role = _role(session, Role.TOUR_COORDINATOR)
    authz_client.set_user(_national_admin(session))
    catalogue = authz_client.get(f"{API}/roles/catalogue")
    assert catalogue.status_code == 200, catalogue.text
    hosts = catalogue.json()["tour_host_centre_ids"]
    assert mel.id in hosts and other.id not in hosts
    assert _set(authz_client, target, role, all_centres=True).status_code == 422
    assert _set(authz_client, target, role, centre_ids=[mel.id, other.id]).status_code == 422
    assert not _held(session, target, role)
    response = _set(authz_client, target, role, centre_ids=[mel.id])
    assert response.status_code == 200, response.text
    assert [item.centre_id for item in _held(session, target, role)] == [mel.id]


def test_set_adds_new_centres_only(authz_client, session: Session):
    mel = _centre(session, "MEL")
    syd = _centre(session, "SYD")
    admin = _national_admin(session)
    target = _user(session, "add-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id, syd.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["centre_id"] for item in body["granted"]] == [syd.id]
    assert _ids(body["unchanged"]) == [kept.id]
    assert body["revoked"] == []
    assert sorted(row.centre_id or "" for row in _held(session, target, qr)) == sorted(
        [mel.id, syd.id]
    )
    assert len(_audits(session, target, "user.role_grant")) == 1


def test_set_removes_unticked_centres(authz_client, session: Session):
    mel = _centre(session, "RMEL")
    syd = _centre(session, "RSYD")
    admin = _national_admin(session)
    target = _user(session, "remove-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    dropped = _grant(session, target, qr, syd.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body["revoked"]) == [dropped.id]
    assert body["revoked"][0]["revoked_at"] is not None
    assert _ids(body["unchanged"]) == [kept.id]
    assert body["granted"] == []
    assert [row.id for row in _held(session, target, qr)] == [kept.id]
    assert session.get(UserCentreRole, dropped.id).revoked_by == admin.id
    [audit] = _audits(session, target, "user.role_revoke")
    assert audit.reason == REASON
    assert audit.centre_id == syd.id
    assert json.loads(audit.old_value or "{}")["assignment_id"] == dropped.id


def test_set_switches_all_centres_to_per_centre(authz_client, session: Session):
    mel = _centre(session, "WMEL")
    syd = _centre(session, "WSYD")
    admin = _national_admin(session)
    target = _user(session, "switch-per-centre")
    qr = _role(session, Role.QR_CHECKIN)
    everywhere = _grant(session, target, qr, all_centres=True)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id, syd.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body["revoked"]) == [everywhere.id]
    assert sorted(item["centre_id"] for item in body["granted"]) == sorted([mel.id, syd.id])
    assert not any(item["all_centres"] for item in body["granted"])
    held = _held(session, target, qr)
    assert sorted(row.centre_id or "" for row in held) == sorted([mel.id, syd.id])
    assert len(_audits(session, target, "user.role_revoke")) == 1
    assert len(_audits(session, target, "user.role_grant")) == 2


def test_set_switches_per_centre_to_all_centres(authz_client, session: Session):
    mel = _centre(session, "PMEL")
    syd = _centre(session, "PSYD")
    admin = _national_admin(session)
    target = _user(session, "switch-all")
    qr = _role(session, Role.QR_CHECKIN)
    first = _grant(session, target, qr, mel.id)
    second = _grant(session, target, qr, syd.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, all_centres=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body["revoked"]) == sorted([first.id, second.id])
    [granted] = body["granted"]
    assert granted["all_centres"] is True and granted["centre_id"] is None
    [held] = _held(session, target, qr)
    assert held.all_centres is True
    assert len(_audits(session, target, "user.role_revoke")) == 2


def test_set_no_change_returns_unchanged_and_writes_nothing(authz_client, session: Session):
    mel = _centre(session, "NMEL")
    syd = _centre(session, "NSYD")
    admin = _national_admin(session)
    target = _user(session, "no-change")
    qr = _role(session, Role.QR_CHECKIN)
    first = _grant(session, target, qr, mel.id)
    second = _grant(session, target, qr, syd.id)
    authz_client.set_user(admin)
    audit_count = select(func.count()).select_from(AuditLog).where(AuditLog.entity_id == target.id)
    grant_count = select(func.count()).select_from(UserCentreRole)
    before = (session.exec(audit_count).one(), session.exec(grant_count).one())

    response = _set(authz_client, target, qr, centre_ids=[syd.id, mel.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["granted"] == [] and body["revoked"] == []
    assert _ids(body["unchanged"]) == sorted([first.id, second.id])
    assert (session.exec(audit_count).one(), session.exec(grant_count).one()) == before
    assert len(_held(session, target, qr)) == 2


def test_set_empty_selection_refused(authz_client, session: Session):
    mel = _centre(session, "EMEL")
    admin = _national_admin(session)
    target = _user(session, "empty-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[])

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert "cannot be completed because no centre was chosen" in detail
    assert "use Revoke" in detail
    assert [row.id for row in _held(session, target, qr)] == [kept.id]
    both = _set(authz_client, target, qr, centre_ids=[mel.id], all_centres=True)
    assert both.status_code == 422, both.text
    assert [row.id for row in _held(session, target, qr)] == [kept.id]


def test_centre_admin_cannot_remove_outside_own_centres(authz_client, session: Session):
    mel = _centre(session, "OMEL")
    syd = _centre(session, "OSYD")
    cadmin = _user(session, "cadmin-own")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    target = _user(session, "outside-target")
    qr = _role(session, Role.QR_CHECKIN)
    _grant(session, target, qr, mel.id)
    far = _grant(session, target, qr, syd.id)
    authz_client.set_user(cadmin)

    # Choosing Sydney needs role.assign there, held or not; the refusal does not name it.
    refused = _set(authz_client, target, qr, centre_ids=[mel.id, syd.id])

    assert refused.status_code == 403, refused.text
    detail = refused.json()["detail"]
    assert 'Giving "QR check-in" at a centre outside your centres cannot be' in detail
    assert "Centre OSYD" not in detail
    [denial] = _audits(session, target, "user.role_grant.denied")
    assert "missing_role_assign_permission" in (denial.new_value or "")
    # Without Sydney the save changes nothing this admin governs.
    unchanged = _set(authz_client, target, qr, centre_ids=[mel.id])
    assert "Centre OSYD" not in unchanged.text and far.id not in unchanged.text
    assert far.id in [row.id for row in _held(session, target, qr)]
    assert _audits(session, target, "user.role_revoke") == []


def test_centre_admin_save_leaves_hidden_centres_alone(authz_client, session: Session):
    mel = _centre(session, "HMEL")
    bne = _centre(session, "HBNE")
    syd = _centre(session, "HSYD")
    cadmin = _user(session, "cadmin-hidden")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    _grant(session, cadmin, Role.CENTRE_ADMIN, bne.id)
    target = _user(session, "hidden-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    dropped = _grant(session, target, qr, bne.id)
    hidden = _grant(session, target, qr, syd.id)
    authz_client.set_user(cadmin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body["revoked"]) == [dropped.id]
    assert _ids(body["unchanged"]) == [kept.id] and body["granted"] == []
    assert hidden.id not in response.text and "Centre HSYD" not in response.text
    held = {row.id for row in _held(session, target, qr)}
    assert held == {kept.id, hidden.id}
    [audit] = _audits(session, target, "user.role_revoke")
    assert audit.centre_id == bne.id


def test_centre_admin_can_remove_at_own_centre_for_multi_centre_user(
    authz_client, session: Session
):
    mel = _centre(session, "MMEL")
    syd = _centre(session, "MSYD")
    per = _centre(session, "MPER")
    cadmin = _user(session, "cadmin-multi")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    _grant(session, cadmin, Role.CENTRE_ADMIN, syd.id)
    target = _user(session, "multi-target")
    _grant(session, target, Role.VIEWER, per.id)
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    dropped = _grant(session, target, qr, syd.id)
    # The Revoke button allows both: access outside this admin's centres, an inactive account.
    target.is_active = False
    session.add(target)
    session.commit()
    authz_client.set_user(cadmin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 200, response.text
    assert _ids(response.json()["revoked"]) == [dropped.id]
    assert [row.id for row in _held(session, target, qr)] == [kept.id]
    [audit] = _audits(session, target, "user.role_revoke")
    assert audit.reason == REASON and audit.centre_id == syd.id


def test_save_with_adds_still_applies_target_scope(authz_client, session: Session):
    mel = _centre(session, "GMEL")
    syd = _centre(session, "GSYD")
    bne = _centre(session, "GBNE")
    per = _centre(session, "GPER")
    cadmin = _user(session, "cadmin-adds")
    for centre in (mel, syd, bne):
        _grant(session, cadmin, Role.CENTRE_ADMIN, centre.id)
    target = _user(session, "adds-target")
    outside = _grant(session, target, Role.VIEWER, per.id)
    qr = _role(session, Role.QR_CHECKIN)
    _grant(session, target, qr, mel.id)
    _grant(session, target, qr, syd.id)
    authz_client.set_user(cadmin)
    body = {"centre_ids": [mel.id, bne.id]}

    refused = _set(authz_client, target, qr, **body)
    assert refused.status_code == 403, refused.text
    assert "this user has access outside your centres" in refused.json()["detail"]

    outside.revoked_at = utc_now()
    target.is_active = False
    session.add_all([outside, target])
    session.commit()
    inactive = _set(authz_client, target, qr, **body)
    assert inactive.status_code == 409, inactive.text
    assert "this account is inactive" in inactive.json()["detail"]

    held = _held(session, target, qr)
    assert sorted(row.centre_id or "" for row in held) == sorted([mel.id, syd.id])
    assert _audits(session, target, "user.role_revoke") == []
    assert _audits(session, target, "user.role_grant") == []


def test_centre_admin_cannot_change_all_centres_grant(authz_client, session: Session):
    mel = _centre(session, "AMEL")
    syd = _centre(session, "ASYD")
    cadmin = _user(session, "cadmin-all")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    _grant(session, cadmin, Role.CENTRE_ADMIN, syd.id)
    qr = _role(session, Role.QR_CHECKIN)
    target = _user(session, "all-target")
    kept = _grant(session, target, qr, mel.id)
    dropped = _grant(session, target, qr, syd.id)
    everywhere = _grant(session, target, qr, all_centres=True)
    authz_client.set_user(cadmin)

    # Unticking Sydney leaves the all-centres grant alone and does not show it.
    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 200, response.text
    assert _ids(response.json()["revoked"]) == [dropped.id]
    assert _ids(response.json()["unchanged"]) == [kept.id]
    assert everywhere.id not in response.text
    assert {row.id for row in _held(session, target, qr)} == {kept.id, everywhere.id}


def test_all_centres_request_needs_national_assigner_even_when_held(authz_client, session: Session):
    mel = _centre(session, "NMEL")
    syd = _centre(session, "NSYD")
    cadmin = _user(session, "cadmin-side-door")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    _grant(session, cadmin, Role.CENTRE_ADMIN, syd.id)
    qr = _role(session, Role.QR_CHECKIN)
    target = _user(session, "side-door-target")
    _grant(session, target, qr, mel.id)
    _grant(session, target, qr, all_centres=True)
    before = {row.id for row in _held(session, target, qr)}
    authz_client.set_user(cadmin)

    response = _set(authz_client, target, qr, all_centres=True)

    assert response.status_code == 403, response.text
    detail = response.json()["detail"]
    assert 'Giving "QR check-in" at all centres cannot be completed because' in detail
    assert "permission to give roles at national level" in detail
    [denial] = _audits(session, target, "user.role_grant.denied")
    assert "missing_role_assign_permission" in (denial.new_value or "")
    assert {row.id for row in _held(session, target, qr)} == before
    assert _audits(session, target, "user.role_revoke") == []
    assert _audits(session, target, "user.role_grant") == []


def test_set_never_revokes_grant_at_inactive_centre(authz_client, session: Session):
    mel = _centre(session, "IMEL")
    syd = _centre(session, "ISYD")
    closed = _centre(session, "IOFF", active=False)
    child = _centre(session, "IOFFK", parent_id=closed.id)
    admin = _national_admin(session)
    target = _user(session, "inactive-centre-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    dropped = _grant(session, target, qr, syd.id)
    at_closed = _grant(session, target, qr, closed.id)
    at_child = _grant(session, target, qr, child.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(body["revoked"]) == [dropped.id]
    assert _ids(body["unchanged"]) == sorted([kept.id, at_closed.id, at_child.id])
    held = {row.id for row in _held(session, target, qr)}
    assert held == {kept.id, at_closed.id, at_child.id}


def test_final_national_admin_guard_applies(authz_client, session: Session):
    mel = _centre(session, "FMEL")
    caller = _national_admin(session, "nat-expiring", expires_at=utc_now() + timedelta(days=30))
    final = _user(session, "nat-final")
    national = _role(session, Role.NATIONAL_ADMIN)
    final_grant = _grant(session, final, national)
    authz_client.set_user(caller)
    revoke = authz_client.request(
        "DELETE", f"{API}/users/{final.id}/roles/{final_grant.id}", json={"reason": REASON}
    )
    assert revoke.status_code == 409, revoke.text

    # National roles only add, so a save can never remove the final administrator.
    kept = _set(authz_client, final, national)
    assert kept.status_code == 200, kept.text
    assert kept.json()["revoked"] == [] and kept.json()["granted"] == []
    assert _ids(kept.json()["unchanged"]) == [final_grant.id]
    moved = _set(authz_client, final, national, centre_ids=[mel.id])
    assert moved.status_code == 422, moved.text
    assert "a national role already applies at every centre" in moved.json()["detail"]
    assert [row.id for row in _held(session, final, national)] == [final_grant.id]
    assert _audits(session, final, "user.role_revoke") == []


def test_set_is_all_or_nothing(authz_client, session: Session):
    mel = _centre(session, "XMEL")
    syd = _centre(session, "XSYD")
    closed = _centre(session, "XOFF", active=False)
    admin = _national_admin(session)
    target = _user(session, "atomic-target")
    qr = _role(session, Role.QR_CHECKIN)
    _grant(session, target, qr, mel.id)
    _grant(session, target, qr, syd.id)
    authz_client.set_user(admin)

    # Removing Sydney passes its checks; giving the closed centre does not.
    response = _set(authz_client, target, qr, centre_ids=[mel.id, closed.id])

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert 'Giving "QR check-in" at Centre XOFF cannot be completed because' in detail
    held = _held(session, target, qr)
    assert sorted(row.centre_id or "" for row in held) == sorted([mel.id, syd.id])
    assert _audits(session, target, "user.role_revoke") == []
    assert _audits(session, target, "user.role_grant") == []


def test_set_rolls_back_when_database_refuses_a_grant(authz_client, session: Session):
    mel = _centre(session, "DMEL")
    syd = _centre(session, "DSYD")
    admin = _national_admin(session)
    target = _user(session, "database-target")
    qr = _role(session, Role.QR_CHECKIN)
    dropped = _grant(session, target, qr, syd.id)
    # Stands in for the overlap trigger refusing an insert after the checks passed.
    session.execute(
        text(
            "CREATE TRIGGER refuse_test_grant BEFORE INSERT ON user_centre_role "
            f"WHEN NEW.centre_id = '{mel.id}' "
            "BEGIN SELECT RAISE(ABORT, 'refused by test'); END"
        )
    )
    session.commit()
    authz_client.set_user(admin)

    response = _set(authz_client, target, qr, centre_ids=[mel.id])

    assert response.status_code == 409, response.text
    assert "cannot be completed because" in response.json()["detail"]
    assert [row.id for row in _held(session, target, qr)] == [dropped.id]
    assert _audits(session, target, "user.role_revoke") == []
    assert _audits(session, target, "user.role_grant") == []


def test_new_dates_apply_to_new_grants_only(authz_client, session: Session):
    mel = _centre(session, "TMEL")
    syd = _centre(session, "TSYD")
    admin = _national_admin(session)
    target = _user(session, "dates-target")
    qr = _role(session, Role.QR_CHECKIN)
    kept = _grant(session, target, qr, mel.id)
    kept_from = kept.valid_from
    start = utc_now() + timedelta(days=2)
    end = start + timedelta(days=30)
    authz_client.set_user(admin)

    response = _set(
        authz_client,
        target,
        qr,
        centre_ids=[mel.id, syd.id],
        valid_from=start.isoformat(),
        expires_at=end.isoformat(),
    )

    assert response.status_code == 200, response.text
    [granted] = response.json()["granted"]
    added = session.get(UserCentreRole, granted["id"])
    assert added is not None and added.centre_id == syd.id
    assert abs(as_utc(added.valid_from) - start) < timedelta(seconds=1)
    assert added.expires_at is not None
    assert abs(as_utc(added.expires_at) - end) < timedelta(seconds=1)
    session.refresh(kept)
    assert kept.expires_at is None
    assert kept.valid_from == kept_from


def test_national_and_custom_roles_add_only(authz_client, session: Session):
    own = _centre(session, "COWN")
    other = _centre(session, "COTH")
    admin = _national_admin(session)
    target = _user(session, "add-only-target")
    national = _role(session, Role.NATIONAL_VIEWER)
    authz_client.set_user(admin)

    first = _set(authz_client, target, national)
    assert first.status_code == 200, first.text
    [given] = first.json()["granted"]
    assert given["centre_id"] is None and given["all_centres"] is False
    again = _set(authz_client, target, national)
    assert again.status_code == 200, again.text
    assert again.json()["granted"] == [] and again.json()["revoked"] == []
    assert _ids(again.json()["unchanged"]) == [given["id"]]

    custom = RoleModel(name="custom-desk", label="Desk", owner_centre_id=own.id)
    session.add(custom)
    session.commit()
    held = _grant(session, target, custom, own.id)
    same = _set(authz_client, target, custom, centre_ids=[own.id])
    assert same.status_code == 200, same.text
    assert _ids(same.json()["unchanged"]) == [held.id] and same.json()["revoked"] == []
    moved = _set(authz_client, target, custom, centre_ids=[other.id])
    assert moved.status_code == 403, moved.text
    assert (
        "role belongs to Centre COWN, so it can only be given at Centre COWN"
        in (moved.json()["detail"])
    )
    assert [row.id for row in _held(session, target, custom)] == [held.id]


def test_revoke_route_refusals_keep_their_messages(authz_client, session: Session):
    mel = _centre(session, "VMEL")
    syd = _centre(session, "VSYD")
    caller = _national_admin(session, "rv-caller", expires_at=utc_now() + timedelta(days=30))
    own = _held(session, caller, _role(session, Role.NATIONAL_ADMIN))[0]
    final = _user(session, "rv-final")
    final_grant = _grant(session, final, Role.NATIONAL_ADMIN)
    cadmin = _user(session, "rv-cadmin")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    target = _user(session, "rv-target")
    far = _grant(session, target, Role.QR_CHECKIN, syd.id)
    cases = (
        (caller, caller, own, 403, "You cannot revoke your own access. Ask another administrator."),
        (caller, final, final_grant, 409, "Cannot revoke final active national administrator."),
        (cadmin, target, far, 403, "Requires permission in this assignment scope: role.assign"),
    )

    for actor, subject, grant, status_code, detail in cases:
        authz_client.set_user(actor)
        response = authz_client.request(
            "DELETE", f"{API}/users/{subject.id}/roles/{grant.id}", json={"reason": REASON}
        )
        assert response.status_code == status_code, response.text
        assert response.json() == {"detail": detail}

    expected = {
        caller.id: "self_revoke_blocked",
        final.id: "final_admin_blocked",
        target.id: "missing_role_assign_permission",
    }
    for subject in (caller, final, target):
        [denial] = _audits(session, subject, "user.role_revoke.denied")
        assert expected[subject.id] in (denial.new_value or "")
        assert denial.reason == REASON
        assert denial.centre_id is None
    assert all(row.revoked_at is None for row in (own, final_grant, far))


def test_revoke_route_success_keeps_its_response_and_audit(authz_client, session: Session):
    mel = _centre(session, "SMEL")
    admin = _national_admin(session)
    target = _user(session, "rv-success")
    grant = _grant(session, target, Role.QR_CHECKIN, mel.id)
    authz_client.set_user(admin)
    url = f"{API}/users/{target.id}/roles"

    missing = authz_client.request("DELETE", f"{url}/missing-id", json={"reason": REASON})
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Assignment not found"}
    first = authz_client.request("DELETE", f"{url}/{grant.id}", json={"reason": REASON})
    assert first.status_code == 200, first.text
    assert first.json() == {"status": "revoked", "assignment_id": grant.id}
    again = authz_client.request("DELETE", f"{url}/{grant.id}", json={"reason": REASON})
    assert again.status_code == 409
    assert again.json() == {"detail": "Assignment is already revoked."}

    [audit] = _audits(session, target, "user.role_revoke")
    assert audit.reason == REASON and audit.centre_id == mel.id
    old = json.loads(audit.old_value or "{}")
    assert set(old) == {
        "assignment_id",
        "role",
        "role_version",
        "valid_from",
        "expires_at",
        "grant_source",
    }
    assert old["assignment_id"] == grant.id and old["role"] == Role.QR_CHECKIN.value
    session.refresh(grant)
    assert grant.revoked_by == admin.id and grant.updated_by == admin.id
