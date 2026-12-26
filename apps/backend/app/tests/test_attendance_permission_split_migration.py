"""Revision 0144: split attendance.write into five permissions."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import bindparam, event, text
from sqlmodel import create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.legacy_migration.mappings import _APPROVED_CUSTOM_PERMISSIONS
from app.models.role_enum import PERMISSIONS, ROLE_META, ROLE_PERMISSIONS, Role, permission_id

pytestmark = pytest.mark.unit

BEFORE = "0143_canonical_card_id"
AFTER = "0144_attendance_permission_split"
NEW_CODES = {
    "attendance.qr",
    "attendance.manual",
    "attendance.import",
    "attendance.edit",
    "attendance.approve",
}
# Revision 0170 removes attendance.import from the live catalogue.
LIVE_CODES = NEW_CODES - {"attendance.import"}
OLD_TEXT = "Record and edit sevadar attendance"


def _attendance(role: Role) -> set[str]:
    return {c for c in ROLE_PERMISSIONS[role] if c.startswith("attendance.")}


def test_matrix_has_no_attendance_write() -> None:
    assert "attendance.write" not in PERMISSIONS


def test_builtin_matrix() -> None:
    admin = ROLE_PERMISSIONS[Role.CENTRE_ADMIN]
    assert {
        "attendance.read",
        *LIVE_CODES,
        "attendance.delete",
        "attendance.export",
    } <= admin
    assert _attendance(Role.COORDINATOR) == {
        "attendance.read",
        "attendance.qr",
        "attendance.manual",
    }
    assert _attendance(Role.VIEWER) == {"attendance.read"}
    assert _attendance(Role.NATIONAL_VIEWER) == {"attendance.read"}
    assert ROLE_PERMISSIONS[Role.QR_CHECKIN] == {"attendance.qr"}
    assert LIVE_CODES <= ROLE_PERMISSIONS[Role.NATIONAL_ADMIN]


def test_new_permission_texts() -> None:
    assert PERMISSIONS["attendance.qr"] == "Check sevadars in and out by scanning their QR code"
    assert PERMISSIONS["attendance.manual"] == "Record sevadar attendance by hand"
    assert PERMISSIONS["attendance.edit"] == "Correct existing attendance records"
    assert PERMISSIONS["attendance.approve"] == (
        "Approve or reject manual attendance that needs review"
    )


def test_legacy_map_uses_qr_and_manual() -> None:
    for name in ("Checkin", "Data Entry", "Seva Desk"):
        codes = set(_APPROVED_CUSTOM_PERMISSIONS[name][1])
        assert {"attendance.qr", "attendance.manual"} <= codes
        assert not codes & {"attendance.write", "attendance.import", "attendance.edit"}


def test_role_meta() -> None:
    assert ROLE_META[Role.VIEWER]["is_default"] is False
    meta = ROLE_META[Role.QR_CHECKIN]
    assert meta["label"] == "QR check-in"
    assert meta["is_national"] is False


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


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _insert_role(connection, name: str, codes: list[str]) -> None:
    connection.execute(
        text(
            "INSERT INTO role (id, name, is_default, is_national, is_system, is_active, "
            "version, owner_centre_id, created_at, updated_at) VALUES (:id, :name, 0, 0, 0, 1, "
            "1, 'centre-x', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": f"role-{name}", "name": name},
    )
    for code in codes:
        connection.execute(
            text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
            {"r": f"role-{name}", "p": permission_id(code)},
        )


def _rewind_to_deployed_0143(connection) -> None:
    # Migration 0007 seeds from the live catalogue, so a fresh 0143 database already
    # holds the 0144 end state. Rewind it to what a deployed 0143 database holds.
    connection.execute(
        text(
            "INSERT OR IGNORE INTO permission (id, code, module, description, created_at, "
            "updated_at) VALUES (:id, 'attendance.write', 'attendance', :d, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)"
        ),
        {"id": permission_id("attendance.write"), "d": OLD_TEXT},
    )
    codes = {"codes": sorted(NEW_CODES)}
    connection.execute(
        text(
            "DELETE FROM role_permission WHERE permission_id IN "
            "(SELECT id FROM permission WHERE code IN :codes)"
        ).bindparams(bindparam("codes", expanding=True)),
        codes,
    )
    connection.execute(
        text("DELETE FROM permission WHERE code IN :codes").bindparams(
            bindparam("codes", expanding=True)
        ),
        codes,
    )
    connection.execute(
        text("DELETE FROM role WHERE name = 'QR_CHECKIN'"),
    )
    connection.execute(text("UPDATE role SET is_default = 1 WHERE name = 'VIEWER'"))
    connection.execute(
        text(
            "INSERT OR IGNORE INTO role_permission (role_id, permission_id) "
            "SELECT r.id, :w FROM role r WHERE r.name IN ('CENTRE_ADMIN', 'COORDINATOR', "
            "'NATIONAL_ADMIN')"
        ),
        {"w": permission_id("attendance.write")},
    )


def _codes(connection, name: str) -> set[str]:
    return set(
        connection.execute(
            text(
                "SELECT p.code FROM role_permission rp JOIN role r ON r.id = rp.role_id "
                "JOIN permission p ON p.id = rp.permission_id WHERE r.name = :n"
            ),
            {"n": name},
        ).scalars()
    )


def _version(connection, name: str) -> int:
    return connection.execute(
        text("SELECT version FROM role WHERE name = :n"), {"n": name}
    ).scalar_one()


@pytest.fixture
def upgraded(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'split.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre (id, name, code, state, centre_type, timezone, is_active, "
                "topology_version, created_at, updated_at) VALUES ('centre-x', 'Test Centre', "
                "'TCX', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
                "CURRENT_TIMESTAMP)"
            )
        )
        _rewind_to_deployed_0143(connection)
        _insert_role(connection, "Admin2", ["attendance.write", "attendance.delete"])
        _insert_role(connection, "Writer", ["attendance.write", "sevadar.read"])
        _insert_role(connection, "Reader", ["attendance.read"])
    yield db_url, engine
    engine.dispose()


@pytest.mark.migration
def test_migration_grants(upgraded) -> None:
    db_url, engine = upgraded
    with engine.connect() as connection:
        before = {n: _version(connection, n) for n in ("Admin2", "Writer", "Reader")}
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        admin = _codes(connection, "Admin2")
        assert NEW_CODES <= admin and "attendance.write" not in admin
        writer = _codes(connection, "Writer")
        assert writer & NEW_CODES == {"attendance.qr", "attendance.manual"}
        assert "attendance.write" not in writer
        assert _codes(connection, "Reader") == {"attendance.read"}
        assert _version(connection, "Admin2") == before["Admin2"] + 1
        assert _version(connection, "Writer") == before["Writer"] + 1
        assert _version(connection, "Reader") == before["Reader"]
        assert "attendance.write" not in set(
            connection.execute(text("SELECT code FROM permission")).scalars()
        )
        assert _codes(connection, "QR_CHECKIN") == {"attendance.qr"}
        assert _codes(connection, "COORDINATOR") & NEW_CODES == {
            "attendance.qr",
            "attendance.manual",
        }


@pytest.mark.migration
def test_migration_does_not_restore_other_missing_grants(upgraded) -> None:
    db_url, engine = upgraded
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM role_permission WHERE permission_id = :p AND role_id = "
                "(SELECT id FROM role WHERE name = 'CENTRE_ADMIN')"
            ),
            {"p": permission_id("sangat.read")},
        )
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        assert "sangat.read" not in _codes(connection, "CENTRE_ADMIN")


@pytest.mark.migration
def test_migration_system_role_without_write_gets_no_new_codes(upgraded) -> None:
    db_url, engine = upgraded
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM role_permission WHERE permission_id = :p AND role_id = "
                "(SELECT id FROM role WHERE name = 'COORDINATOR')"
            ),
            {"p": permission_id("attendance.write")},
        )
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        assert not _codes(connection, "COORDINATOR") & NEW_CODES


@pytest.mark.migration
def test_migration_viewer_and_qr_role(upgraded) -> None:
    db_url, engine = upgraded
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT is_default FROM role WHERE name = 'VIEWER'")
            ).scalar_one()
            == 0
        )
        row = connection.execute(
            text("SELECT is_system, is_national, label FROM role WHERE name = 'QR_CHECKIN'")
        ).one()
        assert tuple(row) == (1, 0, "QR check-in")


@pytest.mark.migration
def test_downgrade_restores_write(upgraded) -> None:
    db_url, engine = upgraded
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        versions = {n: _version(connection, n) for n in ("Writer", "Reader")}
    _alembic(db_url, "downgrade", BEFORE)
    with engine.connect() as connection:
        codes = set(connection.execute(text("SELECT code FROM permission")).scalars())
        assert _version(connection, "Writer") == versions["Writer"] + 1
        assert _version(connection, "Reader") == versions["Reader"]
        assert "attendance.write" in codes and not NEW_CODES & codes
        description = connection.execute(
            text("SELECT description FROM permission WHERE code = 'attendance.write'")
        ).scalar_one()
        assert description == OLD_TEXT
        holders = set(
            connection.execute(
                text("SELECT DISTINCT role_id FROM role_permission WHERE permission_id = :p"),
                {"p": permission_id("attendance.write")},
            ).scalars()
        )
        assert {"role-Admin2", "role-Writer"} <= holders
        assert "role-Reader" not in holders
        assert (
            connection.execute(
                text("SELECT is_default FROM role WHERE name = 'VIEWER'")
            ).scalar_one()
            == 1
        )
        assert not connection.execute(text("SELECT 1 FROM role WHERE name = 'QR_CHECKIN'")).first()


@pytest.mark.migration
def test_downgrade_refuses_when_qr_role_in_use(upgraded) -> None:
    db_url, engine = upgraded
    _alembic(db_url, "upgrade", AFTER)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO user (id, username, email, is_active, created_at, updated_at) "
                "VALUES ('u1', 'qr', 'qr@sims.org.au', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO user_centre_role (id, user_id, centre_id, role_id, granted_at, "
                "valid_from, grant_source, created_at, updated_at) SELECT 'ucr1', 'u1', "
                "'centre-x', id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'ADMIN', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP FROM role WHERE name = 'QR_CHECKIN'"
            )
        )
    with pytest.raises(
        RuntimeError, match="including revoked history rows.*Restore the database from the backup"
    ):
        _alembic(db_url, "downgrade", BEFORE)
