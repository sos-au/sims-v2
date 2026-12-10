"""Migration 0167: dashboard/custom report permissions keep existing access, safely."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.models.role_enum import Role, permission_id, role_id

pytestmark = pytest.mark.integration

DASH_READ = permission_id("reports.dashboard.read")
DASH_WRITE = permission_id("reports.dashboard.write")


def _codes(conn, rid: str) -> set[str]:
    return set(
        conn.execute(
            text(
                "SELECT p.code FROM role_permission rp JOIN permission p "
                "ON p.id = rp.permission_id WHERE rp.role_id = :r"
            ),
            {"r": rid},
        ).scalars()
    )


def _custom_role(conn, rid: str, *, national: bool, permissions: tuple[str, ...]) -> None:
    centre = None if national else "c1"
    if centre:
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
            "VALUES (:id, :name, 'x', 0, :nat, 0, 1, 1, :name, :name, :centre, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": rid, "name": f"CUSTOM_{rid}", "nat": national, "centre": centre},
    )
    for permission in permissions:
        conn.execute(
            text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
            {"r": rid, "p": permission},
        )


def test_migration_0167_keeps_access_without_widening_sql(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'report-perms.db'}"
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    engine = None
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(config, "0166_dashboard_tabs")
        engine = create_engine(db_url)
        with engine.begin() as conn:
            _custom_role(conn, "natw", national=True, permissions=(DASH_READ, DASH_WRITE))
            _custom_role(conn, "cenw", national=False, permissions=(DASH_READ, DASH_WRITE))

        command.upgrade(config, "head")

        with engine.connect() as conn:
            national = _codes(conn, "natw")
            centre = _codes(conn, "cenw")
            viewer = _codes(conn, role_id(Role.VIEWER))
            admin = _codes(conn, role_id(Role.NATIONAL_ADMIN))
        assert {
            "reports.dashboard.delete",
            "reports.custom_report.read",
            "reports.custom_report.write",
            "reports.custom_report.delete",
        } <= national
        assert "reports.custom_report.export" not in national
        # SQL authoring is national only; a centre role keeps dashboards and report viewing.
        assert {"reports.dashboard.delete", "reports.custom_report.read"} <= centre
        assert not {"reports.custom_report.write", "reports.custom_report.delete"} & centre
        # Built-in viewers do not pick up whole-database report results.
        assert "reports.custom_report.read" not in viewer
        assert "reports.dashboard.read" in viewer
        assert "reports.custom_report.export" in admin
    finally:
        if engine is not None:
            engine.dispose()
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous
