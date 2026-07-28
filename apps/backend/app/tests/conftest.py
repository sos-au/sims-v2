"""Shared pytest fixtures.

Tests run against an in-memory SQLite database created from the SQLModel
metadata, then seed RBAC via the shared helper.
"""

from __future__ import annotations

import os

os.environ.setdefault("APP_ENV", "development")

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

# Import the full model package so every table is registered on the metadata
# before create_all runs (and FK targets exist).
import app.models  # noqa: F401  (side-effect: metadata registration)
from app.services.auth import seed_rbac


@pytest.fixture
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine):
    with Session(engine) as s:
        seed_rbac(s.connection())
        s.commit()
        yield s


@pytest.fixture
def client(session):
    """A TestClient wired to the in-memory session and real auth dependencies."""
    from fastapi.testclient import TestClient

    from app.core.database import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: session

    c = TestClient(app)
    try:
        yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def authz_client(session):
    """Authorisation-unit client with explicit auth override.

    Use only when testing permission gates rather than authentication mechanics.
    """
    from fastapi.testclient import TestClient

    from app.api.deps import _get_current_user
    from app.core.database import get_session
    from app.main import app

    holder: dict = {"user": None}
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[_get_current_user] = lambda: holder["user"]

    c = TestClient(app)
    c.set_user = lambda user: holder.__setitem__("user", user)  # type: ignore[attr-defined]
    try:
        yield c
    finally:
        app.dependency_overrides.clear()
