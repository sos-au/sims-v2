"""Seed a demo RotationCycle for Melbourne + Satsang + 2026.

Creates the cycle if absent, then generates proposals (same logic as the
generate-proposals endpoint).  Run inside the container:

    docker compose exec -T -e PYTHONPATH=/app \
      -e SIMS_ALLOW_DEMO_SEED=1 -w /app app python scripts/seed_demo_cycle.py
"""

import os
from datetime import date
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlmodel import Session, select

# Import ALL models to register them with SQLAlchemy metadata before any session use.
import app.models  # noqa: F401 — registers all table classes with SQLAlchemy
from app.core.config import settings
from app.core.database import engine
from app.core.sqlite import is_sqlite_url
from app.models.centre import Centre
from app.models.rotation import CycleStatus, RotationCycle
from app.models.seva_area import SevaArea
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import audit_service
from app.services.audit_contract import AuditSource
from app.services.rotation_service import generate_proposals_for_cycle

CENTRE_CODE = "MEL"
CATEGORY_NAME = "Satsang"
CYCLE_YEAR = 2026
OPENS_AT = date(2026, 6, 1)
TARGET_CLOSE_AT = date(2026, 6, 30)

SEED_USER_ID = "seed-script"

if settings.APP_ENV == "production":
    raise RuntimeError("refusing to seed demo data in production")
if os.getenv("SIMS_ALLOW_DEMO_SEED") != "1":
    raise RuntimeError("set SIMS_ALLOW_DEMO_SEED=1 to enable demo seeding")
db_path = Path(make_url(settings.DB_URL).database or "").expanduser()
approved_root = (Path.cwd() / ".local").resolve()
if (
    not is_sqlite_url(settings.DB_URL)
    or db_path.is_symlink()
    or db_path.parent.is_symlink()
    or db_path.name not in {"sims-dev.db", "test-sims.db"}
    or db_path.resolve().parent != approved_root
):
    raise RuntimeError("demo seeding requires approved disposable SQLite database")

with Session(engine) as db:
    centre = db.exec(select(Centre).where(Centre.code == CENTRE_CODE)).first()
    if centre is None:
        raise RuntimeError(f"Centre with code={CENTRE_CODE!r} not found in database")

    category = db.exec(
        select(SevaArea).where(SevaArea.name == CATEGORY_NAME, SevaArea.depth == 0)
    ).first()
    if category is None:
        raise RuntimeError(f"Seva area category {CATEGORY_NAME!r} (depth=0) not found")

    seed_user = db.get(User, SEED_USER_ID)
    if seed_user is None:
        db.add(User(id=SEED_USER_ID, username=SEED_USER_ID))
        db.flush()
        audit_service.record_registered(
            db,
            action="user.create.system",
            entity_type="user",
            entity_id=SEED_USER_ID,
            actor_id="system",
            field="username",
            new_value=SEED_USER_ID,
            source=AuditSource.SYSTEM,
        )
        db.commit()
    role = db.exec(select(RoleModel).where(RoleModel.name == "CENTRE_ADMIN")).one()
    placement = db.exec(
        select(UserCentreRole).where(
            UserCentreRole.user_id == SEED_USER_ID,
            UserCentreRole.centre_id == centre.id,
        )
    ).first()
    if placement is None:
        db.add(UserCentreRole(user_id=SEED_USER_ID, role_id=role.id, centre_id=centre.id))
        audit_service.record_registered(
            db,
            action="user.role_grant.system",
            entity_type="user",
            entity_id=SEED_USER_ID,
            actor_id="system",
            centre_id=centre.id,
            field="role",
            new_value=role.name,
            source=AuditSource.SYSTEM,
        )
        db.commit()

    # Get or create cycle
    cycle = db.exec(
        select(RotationCycle).where(
            RotationCycle.centre_id == centre.id,
            RotationCycle.category_area_id == category.id,
            RotationCycle.cycle_year == CYCLE_YEAR,
        )
    ).first()

    if cycle is None:
        print(f"Creating rotation cycle: {centre.name} {CATEGORY_NAME} {CYCLE_YEAR}...")
        cycle = RotationCycle(
            centre_id=centre.id,
            category_area_id=category.id,
            name=f"{centre.name} {CATEGORY_NAME} {CYCLE_YEAR} Rotation",
            cycle_year=CYCLE_YEAR,
            opens_at=OPENS_AT,
            target_close_at=TARGET_CLOSE_AT,
            status=CycleStatus.DRAFT,
            created_by=SEED_USER_ID,
            updated_by=SEED_USER_ID,
        )
        db.add(cycle)
        db.commit()
        db.refresh(cycle)
        print(f"  Created cycle id={cycle.id}")
    else:
        print(f"Cycle already exists: id={cycle.id}, name={cycle.name!r}")

    # Generate proposals
    created = generate_proposals_for_cycle(db, cycle, created_by=SEED_USER_ID)
    print(f"  Generated {created} new proposals.")

    # Count total proposals
    from sqlmodel import func

    from app.models.rotation import RotationProposal

    total = db.exec(
        select(func.count()).where(RotationProposal.rotation_cycle_id == cycle.id)
    ).one()
    print(f"  Total proposals in cycle: {total}")
    print("Done.")
