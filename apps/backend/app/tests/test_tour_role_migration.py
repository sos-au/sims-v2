"""Role migration preserves draft identities, operational roles and published visitors."""

from datetime import date

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlmodel import Session

from app.core.sqlite import configure_sqlite_connection
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.seva import SevaRole
from app.models.seva_demand import SevaDemand
from app.models.tour_allocation import TourAllocation
from app.tests.test_allocation_report import (
    _add_seva,
    _make_centre,
    _make_event,
    _make_sevadar,
    _taxonomy,
)

pytestmark = [pytest.mark.integration, pytest.mark.migration]
OLD = "0158_tour_event_seva_days"
NEW = "0159_tour_allocation_roles"


def test_role_upgrade_roundtrip_and_refuse_losing_roles(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'roles.db'}"
    monkeypatch.setenv("DB_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, OLD)
    engine = sa.create_engine(url)
    sa.event.listen(engine, "connect", configure_sqlite_connection)
    try:
        draft = sa.Table("tour_eoi_allocation", sa.MetaData(), autoload_with=engine)
        day = sa.Table("tour_event_seva_day", sa.MetaData(), autoload_with=engine)
        with Session(engine) as db:
            centre = _make_centre(db, "RMA", "Role migration")
            et, _, _, leaf = _taxonomy(db, suffix="Roles", parent_centre_id=centre.id)
            event = _make_event(db, centre_id=centre.id, event_type_id=et.id, name="Tour")
            person = _make_sevadar(db, centre.id, "Legacy")
            seva = _add_seva(db, sevadar_id=person.id, seva_area_id=leaf.id, event_id=event.id)
            # 0158 could explicitly reuse an operational appointment of any historical role.
            seva.role = SevaRole.SECRETARY
            target = SevaDemand(event_id=event.id, seva_area_id=leaf.id, required_count=3)
            db.add_all([seva, target])
            db.flush()
            common = dict(event_id=event.id, created_at=utc_now(), updated_at=utc_now())
            draft_id, guest_day_id, linked_day_id = new_uuid(), new_uuid(), new_uuid()
            db.execute(
                draft.insert().values(
                    **common,
                    id=draft_id,
                    submission_id="guest",
                    source_centre_id=centre.id,
                    target_id=target.id,
                    version=2,
                    notes="Keep this",
                    person_pinned=False,
                )
            )
            values = dict(
                **common,
                allocation_id=draft_id,
                source_location_slug="adelaide",
                display_name="Applicant",
                area_label=leaf.name,
                seva_area_id=leaf.id,
                service_date=date(2027, 4, 24),
            )
            db.execute(day.insert().values(**values, id=guest_day_id, submission_id="guest"))
            db.execute(
                day.insert().values(
                    **values,
                    id=linked_day_id,
                    submission_id="verified",
                    sevadar_id=person.id,
                    seva_id=seva.id,
                )
            )
            db.commit()

        for _ in range(2):
            command.upgrade(cfg, NEW)
            with engine.connect() as conn:
                assert conn.execute(
                    sa.text("SELECT id, version, role FROM tour_eoi_allocation")
                ).one() == (draft_id, 2, "SEVADAR")
                assert dict(
                    conn.execute(sa.text("SELECT id, role FROM tour_event_seva_day")).all()
                ) == {
                    guest_day_id: "SEVADAR",
                    linked_day_id: "SECRETARY",
                }
                for table, invalid in (
                    ("tour_eoi_allocation", "SECRETARY"),
                    ("tour_event_seva_day", "FAKE"),
                ):
                    with pytest.raises(sa.exc.IntegrityError):
                        conn.execute(sa.text(f"UPDATE {table} SET role = :bad"), {"bad": invalid})
                    conn.rollback()
            command.downgrade(cfg, OLD)
            assert "role" not in {col["name"] for col in sa.inspect(engine).get_columns(day.name)}

        command.upgrade(cfg, NEW)
        for table, ident in ((draft.name, draft_id), (day.name, guest_day_id)):
            with engine.begin() as conn:
                conn.execute(
                    sa.text(f"UPDATE {table} SET role='HEAD_SEVADAR' WHERE id=:id"), {"id": ident}
                )
            with pytest.raises(RuntimeError, match="Cannot discard recorded tour roles"):
                command.downgrade(cfg, OLD)
            with engine.begin() as conn:
                # A refused downgrade must not alter either table or its rows.
                assert (
                    conn.execute(
                        sa.text(f"SELECT role FROM {table} WHERE id=:id"), {"id": ident}
                    ).scalar_one()
                    == "HEAD_SEVADAR"
                )
                conn.execute(
                    sa.text(f"UPDATE {table} SET role='SEVADAR' WHERE id=:id"), {"id": ident}
                )
                assert not conn.execute(sa.text("PRAGMA foreign_key_check")).all()
    finally:
        engine.dispose()


def test_sydney_roles_migration_accepts_catalogue_and_refuses_lossy_rollback(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'sydney-roles.db'}"
    monkeypatch.setenv("DB_URL", url)
    cfg = Config("alembic.ini")
    before, after = "0163_tour_review_comment", "0164_sydney_tour_roles"
    command.upgrade(cfg, before)
    engine = sa.create_engine(url)
    sa.event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as db:
            centre = _make_centre(db, "SYD", "Sydney")
            et, _, _, leaf = _taxonomy(db, suffix="SYD", parent_centre_id=centre.id)
            event = _make_event(db, centre_id=centre.id, event_type_id=et.id, name="Sydney Tour")
            target = SevaDemand(event_id=event.id, seva_area_id=leaf.id, required_count=1)
            db.add(target)
            db.flush()
            draft = TourAllocation(
                event_id=event.id,
                target_id=target.id,
                source_centre_id=centre.id,
                submission_id=new_uuid(),
                reviewed_comment="Keep this comment",
                version=2,
            )
            draft_id = draft.id
            db.add(draft)
            db.commit()

        change = sa.text("UPDATE tour_eoi_allocation SET role=:role WHERE id=:id")
        command.upgrade(cfg, after)
        with engine.begin() as conn:
            for role in SevaRole:
                assert conn.execute(change, {"role": role.value, "id": draft_id}).rowcount == 1
            conn.execute(change, {"role": "NATIONAL_TREASURER", "id": draft_id})
        with pytest.raises(RuntimeError, match="Cannot downgrade"):
            command.downgrade(cfg, before)
        with engine.begin() as conn:
            assert conn.execute(
                sa.text("SELECT id, role, version, reviewed_comment FROM tour_eoi_allocation")
            ).one() == (draft_id, "NATIONAL_TREASURER", 2, "Keep this comment")
            conn.execute(change, {"role": "SEVADAR", "id": draft_id})
        command.downgrade(cfg, before)
        with engine.begin() as conn:
            with pytest.raises(sa.exc.IntegrityError):
                conn.execute(change, {"role": "NATIONAL_TREASURER", "id": draft_id})
            assert not conn.execute(sa.text("PRAGMA foreign_key_check")).all()
            # The older downgrade refuses non-null review comments and uses SQLite's
            # native DROP COLUMN for role: the restored check must support that path.
            conn.execute(sa.text("UPDATE tour_eoi_allocation SET reviewed_comment = NULL"))
        command.downgrade(cfg, "0158_tour_event_seva_days")
        assert "role" not in {
            col["name"] for col in sa.inspect(engine).get_columns("tour_eoi_allocation")
        }
    finally:
        engine.dispose()
