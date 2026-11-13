"""All-centres and multi-centre role grants."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import get_effective_access
from app.services.qr_credentials import issue_qr_credential

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"
REASON = "Cover the gate at every centre."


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
    role: Role,
    centre_id: str | None = None,
    *,
    all_centres: bool = False,
    valid_from=None,
) -> UserCentreRole:
    row = UserCentreRole(
        user_id=user.id,
        role_id=_role(session, role).id,
        centre_id=centre_id,
        all_centres=all_centres,
    )
    if valid_from is not None:
        row.valid_from = valid_from
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _national_admin(session: Session) -> User:
    admin = _user(session, "nat-admin")
    _grant(session, admin, Role.NATIONAL_ADMIN)
    return admin


def _set(client, user: User, role: RoleModel, **body):
    payload = {"reason": REASON, **body}
    return client.put(f"{API}/users/{user.id}/roles/{role.id}/centres", json=payload)


def _active_rows(session: Session, user: User) -> list[UserCentreRole]:
    session.expire_all()
    return list(
        session.exec(
            select(UserCentreRole).where(
                UserCentreRole.user_id == user.id, UserCentreRole.revoked_at.is_(None)
            )
        ).all()
    )


def test_all_centres_grant_covers_every_active_centre_including_new(authz_client, session: Session):
    first = _centre(session, "ALLA")
    second = _centre(session, "ALLB")
    admin = _national_admin(session)
    target = _user(session, "all-new")
    authz_client.set_user(admin)

    response = _set(authz_client, target, _role(session, Role.QR_CHECKIN), all_centres=True)
    assert response.status_code == 200, response.text
    granted = response.json()["granted"]
    assert len(granted) == 1
    assert granted[0]["all_centres"] is True and granted[0]["centre_id"] is None
    later = _centre(session, "ALLC")

    access = get_effective_access(session, target.id)
    assert {first.id, second.id, later.id} <= set(access.centre_ids)
    assert "attendance.qr" in access.permissions_for(later.id)
    assert access.is_national is False
    assert access.permissions_for(None) == frozenset()
    roles = authz_client.get(f"{API}/roles/catalogue").json()["roles"]
    qr_row = next(row for row in roles if row["name"] == Role.QR_CHECKIN.value)
    assert qr_row["assigned_user_count"] == 1
    history = authz_client.get(f"{API}/users/{target.id}/roles").json()
    assert [row["all_centres"] for row in history] == [True]


def test_all_centres_skips_inactive_centre_and_child_of_inactive_parent(session: Session):
    active = _centre(session, "ACT")
    active_child = _centre(session, "ACTK", parent_id=active.id)
    inactive = _centre(session, "OFF", active=False)
    orphaned_child = _centre(session, "OFFK", parent_id=inactive.id)
    target = _user(session, "all-inactive")
    _grant(session, target, Role.QR_CHECKIN, all_centres=True)

    centres = set(get_effective_access(session, target.id).centre_ids)

    assert {active.id, active_child.id} <= centres
    assert inactive.id not in centres
    assert orphaned_child.id not in centres


def test_custom_centre_role_cannot_be_all_centres(authz_client, session: Session):
    owner = _centre(session, "OWN")
    custom = RoleModel(name="custom-gate", label="Gate", owner_centre_id=owner.id)
    session.add(custom)
    session.commit()
    admin = _national_admin(session)
    target = _user(session, "custom-target")
    authz_client.set_user(admin)

    response = _set(authz_client, target, custom, all_centres=True)

    assert response.status_code == 403, response.text
    detail = response.json()["detail"]
    assert "cannot be completed because" in detail
    assert "role belongs to Centre OWN, so it can only be given at Centre OWN" in detail
    assert _active_rows(session, target) == []


def test_centre_admin_cannot_give_all_centres(authz_client, session: Session):
    centre = _centre(session, "CAA")
    cadmin = _user(session, "cadmin-all")
    _grant(session, cadmin, Role.CENTRE_ADMIN, centre.id)
    target = _user(session, "cadmin-all-target")
    _grant(session, target, Role.VIEWER, centre.id)
    authz_client.set_user(cadmin)

    response = _set(authz_client, target, _role(session, Role.QR_CHECKIN), all_centres=True)

    assert response.status_code == 403, response.text
    assert "all centres" in response.json()["detail"]
    assert not [row for row in _active_rows(session, target) if row.all_centres]
    denial = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == target.id, AuditLog.action == "user.role_grant.denied"
        )
    ).one()
    assert "missing_role_assign_permission" in (denial.new_value or "")


def test_set_grants_one_row_per_centre_and_keeps_held(authz_client, session: Session):
    mel = _centre(session, "MEL")
    syd = _centre(session, "SYD")
    admin = _national_admin(session)
    target = _user(session, "batch-target")
    held = _grant(session, target, Role.VIEWER, mel.id)
    authz_client.set_user(admin)

    response = _set(authz_client, target, _role(session, Role.VIEWER), centre_ids=[mel.id, syd.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["centre_id"] for item in body["granted"]] == [syd.id]
    assert body["revoked"] == []
    [unchanged] = body["unchanged"]
    assert unchanged["id"] == held.id
    assert unchanged["centre_name"] == "Centre MEL"
    centres = sorted(row.centre_id or "" for row in _active_rows(session, target))
    assert centres == sorted([mel.id, syd.id])


def test_set_writes_nothing_when_one_centre_is_refused(authz_client, session: Session):
    mel = _centre(session, "AMEL")
    syd = _centre(session, "ASYD")
    cadmin = _user(session, "cadmin-batch")
    _grant(session, cadmin, Role.CENTRE_ADMIN, mel.id)
    target = _user(session, "atomic-target")
    authz_client.set_user(cadmin)
    qr_role = _role(session, Role.QR_CHECKIN)

    refused = _set(authz_client, target, qr_role, centre_ids=[mel.id, syd.id])

    assert refused.status_code == 403, refused.text
    detail = refused.json()["detail"]
    assert "at a centre outside your centres cannot be completed because" in detail
    assert "Centre ASYD" not in detail
    assert _active_rows(session, target) == []
    allowed = _set(authz_client, target, qr_role, centre_ids=[mel.id])
    assert allowed.status_code == 200, allowed.text


def test_set_keeps_all_centres_grant_unchanged(authz_client, session: Session):
    _centre(session, "HAA")
    admin = _national_admin(session)
    target = _user(session, "held-all")
    everywhere = _grant(session, target, Role.QR_CHECKIN, all_centres=True)
    authz_client.set_user(admin)

    response = _set(authz_client, target, _role(session, Role.QR_CHECKIN), all_centres=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["granted"] == [] and body["revoked"] == []
    assert [item["id"] for item in body["unchanged"]] == [everywhere.id]
    assert [row.id for row in _active_rows(session, target)] == [everywhere.id]


def test_assign_role_refuses_centre_held_at_all_centres(authz_client, session: Session):
    centre = _centre(session, "HAR")
    admin = _national_admin(session)
    active = _user(session, "held-active")
    _grant(session, active, Role.QR_CHECKIN, all_centres=True)
    scheduled = _user(session, "held-scheduled")
    _grant(
        session,
        scheduled,
        Role.QR_CHECKIN,
        all_centres=True,
        valid_from=utc_now() + timedelta(days=10),
    )
    authz_client.set_user(admin)
    body = {"role_name": Role.QR_CHECKIN.value, "centre_id": centre.id, "reason": REASON}

    for target in (active, scheduled):
        refused = authz_client.post(f"{API}/users/{target.id}/roles", json=body)
        assert refused.status_code == 409, refused.text
        detail = refused.json()["detail"]
        assert "cannot be completed because this user already has this role at all centres" in (
            detail
        )
        assert "Revoke the all-centres grant first, then try again." in detail
        assert len(_active_rows(session, target)) == 1
    before = {**body, "expires_at": (utc_now() + timedelta(days=5)).isoformat()}
    allowed = authz_client.post(f"{API}/users/{scheduled.id}/roles", json=before)
    assert allowed.status_code == 201, allowed.text


def test_assign_role_allows_centre_all_centres_grant_does_not_reach(authz_client, session: Session):
    parent = _centre(session, "UNP", active=False)
    child = _centre(session, "UNPK", parent_id=parent.id)
    admin = _national_admin(session)
    target = _user(session, "unreached")
    _grant(session, target, Role.QR_CHECKIN, all_centres=True)
    authz_client.set_user(admin)
    body = {"role_name": Role.QR_CHECKIN.value, "centre_id": child.id, "reason": REASON}

    response = authz_client.post(f"{API}/users/{target.id}/roles", json=body)

    assert response.status_code == 201, response.text
    assert "attendance.qr" in get_effective_access(session, target.id).permissions_for(child.id)


def test_all_centres_conflicts_with_no_centre_grant(authz_client, session: Session):
    _centre(session, "NOC")
    admin = _national_admin(session)
    target = _user(session, "no-centre-target")
    _grant(session, target, Role.VIEWER, None)
    authz_client.set_user(admin)

    response = _set(authz_client, target, _role(session, Role.VIEWER), all_centres=True)

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert "cannot be completed because" in detail
    assert "Revoke the grant with no centre first" in detail
    assert len(_active_rows(session, target)) == 1


def test_centre_admin_cannot_manage_user_with_all_centres_grant(authz_client, session: Session):
    centre = _centre(session, "MAN")
    cadmin = _user(session, "cadmin-manage")
    _grant(session, cadmin, Role.CENTRE_ADMIN, centre.id)
    active_target = _user(session, "manage-active")
    _grant(session, active_target, Role.VIEWER, centre.id)
    everywhere = _grant(session, active_target, Role.QR_CHECKIN, all_centres=True)
    scheduled_target = _user(session, "manage-scheduled")
    _grant(session, scheduled_target, Role.VIEWER, centre.id)
    _grant(
        session,
        scheduled_target,
        Role.QR_CHECKIN,
        all_centres=True,
        valid_from=utc_now() + timedelta(days=2),
    )
    control = _user(session, "manage-control")
    _grant(session, control, Role.VIEWER, centre.id)
    authz_client.set_user(cadmin)

    for target in (active_target, scheduled_target):
        assign = authz_client.post(
            f"{API}/users/{target.id}/roles",
            json={"role_name": "COORDINATOR", "centre_id": centre.id, "reason": REASON},
        )
        assert assign.status_code == 403, assign.text
        reset = authz_client.post(
            f"{API}/users/{target.id}/password", json={"new_password": "a new long passphrase"}
        )
        assert reset.status_code == 403, reset.text
        saved = _set(authz_client, target, _role(session, Role.COORDINATOR), centre_ids=[centre.id])
        assert saved.status_code == 403, saved.text
    directory = {item["id"]: item for item in authz_client.get(f"{API}/users/directory").json()}
    assert directory[active_target.id]["can_manage_password"] is False
    assert directory[active_target.id]["can_manage_status"] is False
    assert directory[scheduled_target.id]["can_manage_password"] is False
    revoke = authz_client.request(
        "DELETE",
        f"{API}/users/{active_target.id}/roles/{everywhere.id}",
        json={"reason": REASON},
    )
    assert revoke.status_code == 403, revoke.text
    control_reset = authz_client.post(
        f"{API}/users/{control.id}/password", json={"new_password": "a new long passphrase"}
    )
    assert control_reset.status_code == 200, control_reset.text


def test_audit_row_per_grant_includes_all_centres(authz_client, session: Session):
    first = _centre(session, "AUA")
    second = _centre(session, "AUB")
    admin = _national_admin(session)
    target = _user(session, "audit-target")
    authz_client.set_user(admin)

    many = _set(authz_client, target, _role(session, Role.VIEWER), centre_ids=[first.id, second.id])
    assert many.status_code == 200, many.text
    every = _set(authz_client, target, _role(session, Role.QR_CHECKIN), all_centres=True)
    assert every.status_code == 200, every.text

    rows = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == target.id, AuditLog.action == "user.role_grant"
        )
    ).all()
    by_centre = {row.centre_id: json.loads(row.new_value or "{}") for row in rows}
    assert len(rows) == 3
    assert by_centre[first.id]["all_centres"] is False
    assert by_centre[second.id]["all_centres"] is False
    assert by_centre[None]["all_centres"] is True
    assert by_centre[None]["role"] == Role.QR_CHECKIN.value
    assert all(row.reason == REASON for row in rows)


def _sevadar(session: Session, centre_id: str) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name="Gate", last_name="Test")
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def test_qr_checkin_via_all_centres_grant(authz_client, session: Session):
    _centre(session, "QRA")
    second = _centre(session, "QRB")
    admin = _national_admin(session)
    sevadar = _sevadar(session, second.id)
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=second.id, actor_id=admin.id
    )
    session.commit()
    gate = _user(session, "gate-all")
    _grant(session, gate, Role.QR_CHECKIN, all_centres=True)
    authz_client.set_user(gate)
    body = {"token": issued.token, "centre_id": second.id}

    preview = authz_client.post(f"{API}/qr-credentials/preview", json=body)
    assert preview.status_code == 200, preview.text
    check_in = authz_client.post(f"{API}/qr-credentials/check-in", json=body)
    assert check_in.status_code == 201, check_in.text
    check_out = authz_client.post(f"{API}/qr-credentials/check-out", json=body)
    assert check_out.status_code == 200, check_out.text
    assert authz_client.get(f"{API}/sevadars").status_code == 403


def test_qr_only_user_cannot_set_role_centres(authz_client, session: Session):
    centre = _centre(session, "QRG")
    gate = _user(session, "gate-batch")
    _grant(session, gate, Role.QR_CHECKIN, all_centres=True)
    target = _user(session, "gate-batch-target")
    authz_client.set_user(gate)

    response = _set(authz_client, target, _role(session, Role.QR_CHECKIN), centre_ids=[centre.id])

    assert response.status_code == 403, response.text
    assert _active_rows(session, target) == []
    denial = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == target.id, AuditLog.action == "user.role_grant.denied"
        )
    ).one()
    assert "privileged_assurance" in (denial.new_value or "")


def _migrated_engine(tmp_path: Path, revision: str):
    db_url = f"sqlite:///{tmp_path / 'all-centres.db'}"
    _alembic(db_url, "upgrade", revision)
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return db_url, engine


def _alembic(db_url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous


def _seed_grant(connection, *, centre_id: str | None, all_centres: int) -> None:
    connection.execute(
        text(
            "INSERT INTO user_centre_role (id, user_id, centre_id, role_id, granted_at, "
            "valid_from, grant_source, all_centres, created_at, updated_at) "
            "SELECT :id, 'u1', :centre_id, id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'ADMIN', "
            ":all_centres, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP FROM role WHERE name = 'QR_CHECKIN'"
        ),
        {
            "id": f"ucr-{all_centres}-{centre_id}",
            "centre_id": centre_id,
            "all_centres": all_centres,
        },
    )


def _seed_user_and_centre(connection) -> None:
    connection.execute(
        text(
            "INSERT INTO centre (id, name, code, state, centre_type, timezone, is_active, "
            "topology_version, created_at, updated_at) VALUES ('centre-x', 'Test Centre', "
            "'TCX', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)"
        )
    )
    connection.execute(
        text(
            "INSERT INTO user (id, username, email, is_active, created_at, updated_at) "
            "VALUES ('u1', 'gate', 'gate@sims.org.au', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


@pytest.mark.migration
def test_trigger_refuses_all_centres_with_centre_id(tmp_path: Path):
    _db_url, engine = _migrated_engine(tmp_path, "0145_role_all_centres")
    try:
        with engine.begin() as connection:
            _seed_user_and_centre(connection)
            _seed_grant(connection, centre_id="centre-x", all_centres=0)
        with pytest.raises(DBAPIError, match="all_centres"):
            with engine.begin() as connection:
                _seed_grant(connection, centre_id="centre-x", all_centres=1)
        with pytest.raises(DBAPIError, match="all_centres"):
            with engine.begin() as connection:
                connection.execute(text("UPDATE user_centre_role SET all_centres = 1"))
        with engine.begin() as connection:
            _seed_grant(connection, centre_id=None, all_centres=1)
            triggers = set(
                connection.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                        "AND tbl_name = 'user_centre_role'"
                    )
                ).scalars()
            )
        assert {
            "trg_role_interval_insert",
            "trg_role_assignment_owner_insert",
            "trg_role_all_centres_insert",
            "trg_role_all_centres_update",
        } <= triggers
    finally:
        engine.dispose()


@pytest.mark.migration
def test_downgrade_refuses_while_all_centres_grant_exists(tmp_path: Path):
    db_url, engine = _migrated_engine(tmp_path, "0145_role_all_centres")
    try:
        with engine.begin() as connection:
            _seed_user_and_centre(connection)
            _seed_grant(connection, centre_id=None, all_centres=1)
        with pytest.raises(RuntimeError, match="all centres"):
            _alembic(db_url, "downgrade", "0144_attendance_permission_split")
        with engine.begin() as connection:
            connection.execute(text("UPDATE user_centre_role SET revoked_at = CURRENT_TIMESTAMP"))
        _alembic(db_url, "downgrade", "0144_attendance_permission_split")
        with engine.connect() as connection:
            columns = {
                row[1] for row in connection.execute(text("PRAGMA table_info(user_centre_role)"))
            }
        assert "all_centres" not in columns
    finally:
        engine.dispose()
