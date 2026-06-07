"""Shared pytest fixtures.

Tests run against an in-memory SQLite database created from the SQLModel
metadata (the production MySQL migrations are MySQL-specific, so tests build
the schema with ``create_all`` and seed RBAC via the shared helper).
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
