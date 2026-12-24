"""Migration 0171: todays_count.breakdown goes to the built-in admin roles only."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.models.role_enum import (
    PERMISSIONS,
    READ_PERMISSIONS,
    ROLE_PERMISSIONS,
    Role,
    permission_id,
    role_id,
)

BEFORE = "0170_temporary_profile_permissions"
AFTER = "0171_todays_count_permission"
CODE = "todays_count.breakdown"
CUSTOM = "custom-count"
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


def _holders(conn) -> set[str]:
    return set(
        conn.execute(
            text("SELECT role_id FROM role_permission WHERE permission_id = :p"),
            {"p": permission_id(CODE)},
        ).scalars()
    )


def _versions(conn) -> dict[str, int]:
    rows = conn.execute(
        text("SELECT id, version FROM role WHERE id IN (:a, :b, :c)"),
        {"a": ADMINS[0], "b": ADMINS[1], "c": CUSTOM},
    ).all()
    return {row[0]: row[1] for row in rows}


def _rewind_to_deployed_0170(conn) -> None:
    # Migration 0007 seeds from the live catalogue, so a fresh 0170 database already
    # holds the code. A deployed one does not.
    conn.execute(
        text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": permission_id(CODE)}
    )
    conn.execute(text("DELETE FROM permission WHERE id = :p"), {"p": permission_id(CODE)})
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
            f"VALUES ('{CUSTOM}', 'CUSTOM_COUNT', 'x', 0, 0, 0, 1, 1, 'custom', 'custom', 'c1', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


@pytest.mark.unit
def test_matrix_grants_only_admins() -> None:
    assert PERMISSIONS[CODE] == "View today's count breakdown"
    assert [code for code in PERMISSIONS if code.startswith("todays_count.")] == [CODE]
    admins = {Role.CENTRE_ADMIN, Role.NATIONAL_ADMIN}
    for role, codes in ROLE_PERMISSIONS.items():
        assert (CODE in codes) is (role in admins), role
    assert CODE not in READ_PERMISSIONS


@pytest.mark.integration
def test_upgrade_grants_admins_and_downgrade_removes(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'todays-count.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            _rewind_to_deployed_0170(conn)
            before = _versions(conn)

        _alembic(db_url, "upgrade", AFTER)
        with engine.begin() as conn:
            assert _holders(conn) == set(ADMINS)
            module = conn.execute(
                text("SELECT module FROM permission WHERE code = :c"), {"c": CODE}
            ).scalar_one()
            assert module == "todays_count"
            after = _versions(conn)
            assert after == {**{rid: before[rid] + 1 for rid in ADMINS}, CUSTOM: before[CUSTOM]}
            conn.execute(
                text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
                {"r": CUSTOM, "p": permission_id(CODE)},
            )

        _alembic(db_url, "downgrade", BEFORE)
        with engine.connect() as conn:
            assert _holders(conn) == set()
            rows = conn.execute(
                text("SELECT COUNT(*) FROM permission WHERE module = 'todays_count'")
            ).scalar_one()
            assert rows == 0
            assert _versions(conn) == {rid: version + 1 for rid, version in after.items()}

        _alembic(db_url, "upgrade", AFTER)
        with engine.connect() as conn:
            assert _holders(conn) == set(ADMINS)
            total, distinct = conn.execute(
                text(
                    "SELECT COUNT(*), COUNT(DISTINCT role_id || ':' || permission_id) "
                    "FROM role_permission"
                )
            ).one()
            assert total == distinct
    finally:
        engine.dispose()
