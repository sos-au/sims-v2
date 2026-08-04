"""Plan 24 Package 1 — availability retirement baseline (red inventory).

These tests prove current unintended sevadar weekday-availability paths still
exist. Package 2 flips runtime behaviour; Package 3 clears downstream consumers.
Do not conflate with waitlist `is_available` / `wednesday_available`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app import fixtures
from app.fixtures import seed_demo_data
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sevadar import SevadarAvailability, Weekday
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_centre(session: Session) -> Centre:
    centre = Centre(name="Melbourne", code="MEL")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session) -> User:
    user = User(username="avail-retire-admin", email="avail-retire-admin@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_sevadar_availability_table_and_model_exist(session: Session):
    """Baseline: weekday availability persistence is still present."""
    bind = session.get_bind()
    table_names = set(inspect(bind).get_table_names())
    assert "sevadar_availability" in table_names

    assert {member.value for member in Weekday} == {
        "MON",
        "TUE",
        "WED",
        "THU",
        "FRI",
        "SAT",
        "SUN",
    }
    assert SevadarAvailability.__tablename__ == "sevadar_availability"


def test_demo_fixtures_still_seed_availability_rows(session: Session):
    """Baseline: operational fixtures still recreate availability rows."""
    expected = fixtures.demo_expected_counts()
    assert expected["sevadar_availability"] == 7

    seed_demo_data(session)
    rows = session.exec(select(SevadarAvailability)).all()
    assert len(rows) == 7


def test_api_still_accepts_availability_write_and_read(authz_client, session: Session):
    """Baseline write probe: API still accepts availability mutations (not retired)."""
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Avail",
            "last_name": "Probe",
            "gender": "F",
            "status": "ACTIVE",
            "availability": ["WED", "SUN"],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert sorted(body["availability"]) == ["SUN", "WED"]

    sevadar_id = body["id"]
    updated = authz_client.patch(
        f"{API}/sevadars/{sevadar_id}",
        json={"availability": ["FRI"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["availability"] == ["FRI"]

    detail = authz_client.get(f"{API}/sevadars/{sevadar_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["availability"] == ["FRI"]

    db_rows = session.execute(
        text("SELECT weekday FROM sevadar_availability WHERE sevadar_id = :sid"),
        {"sid": sevadar_id},
    ).fetchall()
    assert [row[0] for row in db_rows] == ["FRI"]


def test_retirement_source_paths_still_present_on_disk():
    """Baseline: inventory targets named by Plan 24 still exist as writers/readers."""
    required = [
        "apps/backend/scripts/migrate_availability.py",
        "apps/backend/app/fixtures.py",
        "apps/backend/fixtures/demo/operational.json",
        "apps/backend/app/tests/test_fixtures.py",
        "apps/backend/scripts/migrate_legacy.py",
        "apps/backend/app/alembic/versions/0002_sevadar_availability.py",
        "apps/frontend/src/app/(app)/sevadars/new/page.tsx",
        "apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx",
        "apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx",
    ]
    for relative in required:
        path = REPO_ROOT / relative
        assert path.is_file(), f"missing inventory path: {relative}"

    migrate_script = (REPO_ROOT / "apps/backend/scripts/migrate_availability.py").read_text(
        encoding="utf-8"
    )
    assert "INSERT INTO sevadar_availability" in migrate_script
    assert "sevamgmt_sevadar_availability" in migrate_script

    operational = (REPO_ROOT / "apps/backend/fixtures/demo/operational.json").read_text(
        encoding="utf-8"
    )
    assert '"availability"' in operational

    profile_page = (
        REPO_ROOT / "apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx"
    ).read_text(encoding="utf-8")
    assert "Availability" in profile_page
