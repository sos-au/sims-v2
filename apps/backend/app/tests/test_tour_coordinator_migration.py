"""Tour coordinator upgrades are additive, and downgrades preserve assignment history."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlmodel import Session, create_engine, select

from app.core.time import utc_now
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id, role_id
from app.models.user import Permission, RolePermission, User, UserCentreRole
from app.models.user import Role as RoleModel

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_tour_coordinator_roundtrip_adds_only_its_grants_and_protects_history(
    tmp_path, monkeypatch
):
    url = f"sqlite:///{tmp_path / 'roles.db'}"
    monkeypatch.setenv("DB_URL", url)
    cfg = Config("alembic.ini")
    before, after = "0156_tour_feed_settings", "0157_tour_coordinator"
    command.upgrade(cfg, after)
    command.downgrade(cfg, before)
    engine = create_engine(url)
    coordinator = role_id(Role.TOUR_COORDINATOR)
    allocate = permission_id("tour_eoi.allocate")
    try:
        with Session(engine) as db:
            assert db.get(RoleModel, coordinator) is None and db.get(Permission, allocate) is None
            # An unrelated local restriction must not be reset by the additive upgrade.
            key = (role_id(Role.CENTRE_ADMIN), permission_id("tour_eoi.read"))
            db.delete(db.get(RolePermission, key))
            db.commit()
        command.upgrade(cfg, after)
        with Session(engine) as db:
            role = db.get(RoleModel, coordinator)
            assert (
                role
                and role.is_active
                and role.is_system
                and not role.is_default
                and not role.is_national
            )
            assert role.label == "Tour coordinator" and role.owner_centre_id is None
            assert set(
                db.exec(
                    select(RolePermission.permission_id).where(
                        RolePermission.role_id == coordinator
                    )
                )
            ) == {permission_id("tour_eoi.read"), allocate}
            assert set(
                db.exec(
                    select(RolePermission.role_id).where(RolePermission.permission_id == allocate)
                )
            ) == {coordinator, role_id(Role.NATIONAL_ADMIN)}
            assert db.get(RolePermission, key) is None
            assert not db.exec(
                select(UserCentreRole).where(UserCentreRole.role_id == coordinator)
            ).all()
            host = Centre(name="Melbourne", code="MEL")
            user = User(username="former-coordinator")
            db.add_all([host, user])
            db.flush()
            db.add(
                UserCentreRole(
                    user_id=user.id, centre_id=host.id, role_id=coordinator, revoked_at=utc_now()
                )
            )
            db.commit()
        with pytest.raises(RuntimeError, match="assignment history"):
            command.downgrade(cfg, before)
        with engine.connect() as db:
            assert (
                db.execute(
                    text("SELECT COUNT(*) FROM user_centre_role WHERE role_id=:id"),
                    {"id": coordinator},
                ).scalar_one()
                == 1
            )
    finally:
        engine.dispose()
