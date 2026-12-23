"""Migration 0170: temporary profile permissions replace attendance.import."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.models.role_enum import PERMISSIONS, ROLE_PERMISSIONS, Role, permission_id, role_id

BEFORE = "0169_prashad_reports"
AFTER = "0170_temporary_profile_permissions"
READ = "temporary_profile.read"
WRITE = "temporary_profile.write"
MANUAL = "temporary_profile.manual"
NEW = (READ, WRITE, MANUAL)
OLD = "attendance.import"
CUSTOM = "custom-temp"
ADMINS = (role_id(Role.CENTRE_ADMIN), role_id(Role.NATIONAL_ADMIN))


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


def _holders(conn, code: str) -> set[str]:
    return set(
        conn.execute(
            text("SELECT role_id FROM role_permission WHERE permission_id = :p"),
            {"p": permission_id(code)},
        ).scalars()
    )


def _versions(conn) -> dict[str, int]:
    rows = conn.execute(
        text("SELECT id, version FROM role WHERE id IN (:a, :b, :c)"),
        {"a": ADMINS[0], "b": ADMINS[1], "c": CUSTOM},
    ).all()
    return {row[0]: row[1] for row in rows}


def _snapshot(conn) -> tuple[set[tuple[str, str, str]], set[tuple[str, str]]]:
    codes = (*NEW, OLD)
    ids = {permission_id(code): code for code in codes}
    permissions = {
        (row[0], row[1], row[2])
        for row in conn.execute(text("SELECT id, code, module FROM permission"))
        if row[0] in ids
    }
    links = {
        (row[0], ids[row[1]])
        for row in conn.execute(text("SELECT role_id, permission_id FROM role_permission"))
        if row[1] in ids
    }
    return permissions, links


def _rewind_to_deployed_0169(conn) -> None:
    # Migration 0007 seeds from the live catalogue, so a fresh 0169 database has no
    # attendance.import grants. A deployed one has them on both admin roles.
    conn.execute(
        text(
            "INSERT OR IGNORE INTO permission (id, code, module, description, created_at, "
            "updated_at) VALUES (:id, :code, 'attendance', 'x', CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)"
        ),
        {"id": permission_id(OLD), "code": OLD},
    )
    conn.execute(
        text(
            "INSERT INTO centre (id, name, code, state, created_at, updated_at) "
            "VALUES ('c1', 'Centre', 'CEN', 'VIC', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    conn.execute(
        text(
            "INSERT INTO role (id, name, description, is_default, is_national, is_system, "
            "is_active, version, label, label_key, owner_centre_id, created_at, updated_at) "
            f"VALUES ('{CUSTOM}', 'CUSTOM_TEMP', 'x', 0, 0, 0, 1, 1, 'custom', 'custom', 'c1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    for rid in (*ADMINS, CUSTOM):
        conn.execute(
            text("INSERT OR IGNORE INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
            {"r": rid, "p": permission_id(OLD)},
        )


@pytest.mark.unit
def test_matrix_grants_only_admins() -> None:
    assert PERMISSIONS[READ] == "View temporary profiles and their temporary cards"
    assert PERMISSIONS[WRITE] == (
        "View, create and manage temporary profiles and their temporary cards"
    )
    assert PERMISSIONS[MANUAL] == "Record temporary profile attendance by hand"
    assert OLD not in PERMISSIONS
    admins = {Role.CENTRE_ADMIN, Role.NATIONAL_ADMIN}
    for role, codes in ROLE_PERMISSIONS.items():
        assert ({READ, WRITE} <= codes) is (role in admins), role
        assert bool({READ, WRITE} & codes) is (role in admins), role
        assert (MANUAL in codes) is (role is Role.NATIONAL_ADMIN), role


@pytest.mark.integration
def test_upgrade_moves_grants_and_downgrade_restores(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'temp-profile.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            _rewind_to_deployed_0169(conn)
            before = _versions(conn)

        _alembic(db_url, "upgrade", AFTER)
        with engine.connect() as conn:
            after = _versions(conn)
            first = _snapshot(conn)
            modules = {
                row[0]
                for row in conn.execute(
                    text("SELECT module FROM permission WHERE code IN (:a, :b, :c)"),
                    {"a": READ, "b": WRITE, "c": MANUAL},
                )
            }
            assert modules == {"temporary_profile"}
            assert _holders(conn, READ) == set(ADMINS)
            assert _holders(conn, WRITE) == set(ADMINS)
            assert _holders(conn, MANUAL) == {role_id(Role.NATIONAL_ADMIN)}
            assert _holders(conn, OLD) == set()
            old_rows = conn.execute(
                text("SELECT COUNT(*) FROM permission WHERE code = :c"), {"c": OLD}
            ).scalar_one()
            assert old_rows == 0
        assert after == {key: value + 1 for key, value in before.items()}

        _alembic(db_url, "downgrade", BEFORE)
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT module, description FROM permission WHERE code = :c"), {"c": OLD}
            ).one()
            assert tuple(row) == ("attendance", "Import attendance files and publish matched rows")
            assert _holders(conn, OLD) == set(ADMINS)
            for code in NEW:
                assert _holders(conn, code) == set()
            new_rows = conn.execute(
                text("SELECT COUNT(*) FROM permission WHERE module = 'temporary_profile'")
            ).scalar_one()
            assert new_rows == 0
            restored = _versions(conn)
        expected = {key: value + 2 for key, value in before.items()}
        expected[CUSTOM] = before[CUSTOM] + 1
        assert restored == expected

        _alembic(db_url, "upgrade", AFTER)
        with engine.connect() as conn:
            assert _snapshot(conn) == first
            total, distinct = conn.execute(
                text(
                    "SELECT COUNT(*), COUNT(DISTINCT role_id || ':' || permission_id) "
                    "FROM role_permission"
                )
            ).one()
            assert total == distinct
    finally:
        engine.dispose()
