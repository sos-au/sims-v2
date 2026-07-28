"""Tests for deterministic development fixtures and safety guards."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app import fixtures
from app.cli import main
from app.fixtures import FIXTURE_MARKER, fixture_id, seed_demo_data, seed_reference_data
from app.models.centre import Centre
from app.models.dev_fixture import DevFixtureMarker
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole


def test_reference_seed_is_idempotent(session: Session):
    first = seed_reference_data(session)
    second = seed_reference_data(session)

    centres = session.exec(select(Centre).order_by(Centre.code)).all()
    assert first == second == {"centres": 2}
    assert [centre.code for centre in centres] == ["MEL", "SYD"]
    assert [centre.id for centre in centres] == [
        fixture_id("centre", "melbourne"),
        fixture_id("centre", "sydney"),
    ]


def test_demo_seed_is_idempotent_and_marked(session: Session):
    first = seed_demo_data(session)
    second = seed_demo_data(session)

    users = [
        user
        for user in session.exec(select(User)).all()
        if user.email.startswith("demo.") and user.email.endswith("@example.invalid")
    ]
    user_ids = {user.id for user in users}
    assignments = [
        assignment
        for assignment in session.exec(select(UserCentreRole)).all()
        if assignment.user_id in user_ids
    ]
    marker = session.exec(
        select(DevFixtureMarker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).one()

    assert first == second == {"demo_users": 2}
    assert len(users) == 2
    assert len(assignments) == 2
    assert marker.seed_version == fixtures.FIXTURE_SEED_VERSION
    assert all(user.email.endswith(".invalid") for user in users)

    roles = set()
    for assignment in assignments:
        role = session.get(RoleModel, assignment.role_id)
        assert role is not None
        roles.add(role.name)
    assert roles == {Role.NATIONAL_ADMIN.value, Role.COORDINATOR.value}


def test_production_startup_rejects_demo_marker(session: Session, engine, monkeypatch):
    seed_demo_data(session)
    monkeypatch.setattr(fixtures.settings, "APP_ENV", "production")
    monkeypatch.setattr(fixtures, "engine", engine)

    with pytest.raises(RuntimeError, match="demo fixture marker"):
        fixtures.assert_no_demo_dataset_in_production()


def test_cli_rejects_unsafe_database_name(monkeypatch, capsys):
    monkeypatch.setenv("DB_URL", "sqlite:///./db.sqlite3")

    assert main(["verify-test-database"]) == 1
    assert "refusing unsafe database name" in capsys.readouterr().out


def test_cli_rejects_demo_seed_in_production(monkeypatch, capsys):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DB_URL", "sqlite:///./.local/test-sims.db")

    assert main(["seed", "demo"]) == 1
    assert "refusing to seed demo data in production" in capsys.readouterr().out
