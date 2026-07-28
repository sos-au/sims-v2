"""Deterministic reference and demo fixture seeding."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect
from sqlmodel import Session, select

from app.core.config import settings
from app.core.database import engine
from app.models.centre import AustralianState, Centre
from app.models.dev_fixture import DevFixtureMarker
from app.models.role_enum import Role as RoleEnum
from app.models.role_enum import role_id
from app.models.user import User, UserCentreRole
from app.services.auth import seed_rbac
from app.services.local_auth import ensure_local_credential

FIXTURE_MARKER = "SIMS_DEMO_FIXTURE"
FIXTURE_SEED_VERSION = "2026.07.28"
FIXTURE_CREATED_AT = datetime(2026, 7, 28, 0, 0, 0)
FIXTURE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "sims:fixture")
FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


def fixture_id(kind: str, key: str) -> str:
    return str(uuid.uuid5(FIXTURE_NAMESPACE, f"{kind}:{key}"))


def _read_fixture(path: Path) -> dict:
    return json.loads(path.read_text())


def seed_reference_data(session: Session) -> dict[str, int]:
    seed_rbac(session.connection())
    payload = _read_fixture(FIXTURE_ROOT / "reference" / "centres.json")
    count = 0
    for row in payload["centres"]:
        centre_id = fixture_id("centre", row["key"])
        centre = session.get(Centre, centre_id) or Centre(id=centre_id)
        centre.name = row["name"]
        centre.code = row["code"]
        centre.state = AustralianState(row["state"])
        centre.is_active = True
        centre.created_at = FIXTURE_CREATED_AT
        centre.updated_at = FIXTURE_CREATED_AT
        session.add(centre)
        count += 1
    session.commit()
    return {"centres": count}


def _mark_demo_fixture(session: Session) -> None:
    marker = session.exec(
        select(DevFixtureMarker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).first() or DevFixtureMarker(
        id=fixture_id("marker", FIXTURE_MARKER),
        marker=FIXTURE_MARKER,
    )
    marker.seed_version = FIXTURE_SEED_VERSION
    marker.created_at = FIXTURE_CREATED_AT
    session.add(marker)


def seed_demo_data(session: Session) -> dict[str, int]:
    seed_reference_data(session)
    payload = _read_fixture(FIXTURE_ROOT / "demo" / "users.json")
    count = 0
    for row in payload["users"]:
        user_id = fixture_id("user", row["key"])
        user = session.get(User, user_id) or User(id=user_id)
        user.username = row["username"]
        user.email = row.get("email")
        user.first_name = row["first_name"]
        user.last_name = row["last_name"]
        user.is_active = True
        user.created_at = FIXTURE_CREATED_AT
        user.updated_at = FIXTURE_CREATED_AT
        session.add(user)
        session.flush()
        ensure_local_credential(session, user, row["password"])

        centre_id = None
        centre_code = row.get("centre_code")
        if centre_code:
            centre = session.exec(select(Centre).where(Centre.code == centre_code)).one()
            centre_id = centre.id

        assignment_id = fixture_id("user-centre-role", row["key"])
        assignment = session.get(UserCentreRole, assignment_id) or UserCentreRole(
            id=assignment_id,
            user_id=user.id,
            role_id=role_id(RoleEnum(row["role"])),
        )
        assignment.user_id = user.id
        assignment.role_id = role_id(RoleEnum(row["role"]))
        assignment.centre_id = centre_id
        assignment.expires_at = None
        assignment.granted_at = FIXTURE_CREATED_AT
        assignment.created_at = FIXTURE_CREATED_AT
        assignment.updated_at = FIXTURE_CREATED_AT
        session.add(assignment)
        count += 1

    _mark_demo_fixture(session)
    session.commit()
    return {"demo_users": count}


def demo_fixture_present(session: Session) -> bool:
    bind = session.get_bind()
    if not inspect(bind).has_table("dev_fixture_marker"):
        return False
    marker = session.exec(
        select(DevFixtureMarker.marker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).first()
    return marker is not None


def assert_no_demo_dataset_in_production() -> None:
    if settings.APP_ENV != "production":
        return
    with Session(engine) as session:
        if demo_fixture_present(session):
            raise RuntimeError("demo fixture marker present in production database")
