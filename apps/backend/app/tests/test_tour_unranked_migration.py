"""Exercise the unranked allocation schema with existing ranked placements."""

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlmodel import Session

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.tests.tour_eoi_support import make_centre, make_sevadar

pytestmark = [pytest.mark.integration, pytest.mark.migration]
OLD = "0152_tour_eoi_applicant_plans"
NEW = "0153_tour_eoi_unranked"
TABLE = "tour_eoi_allocation"


@pytest.fixture
def db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'unranked.db'}"
    monkeypatch.setenv("DB_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, OLD)
    engine = sa.create_engine(url, connect_args=engine_connect_args(url))
    sa.event.listen(engine, "connect", configure_sqlite_connection)
    try:
        yield cfg, engine
    finally:
        engine.dispose()


def table(engine):
    return sa.Table(TABLE, sa.MetaData(), autoload_with=engine)


def triggers(engine):
    with engine.connect() as conn:
        return conn.execute(
            sa.text("SELECT name, sql FROM sqlite_master WHERE type='trigger' ORDER BY name")
        ).all()


def all_rows(engine, name):
    tbl = sa.Table(name, sa.MetaData(), autoload_with=engine)
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(sa.select(tbl).order_by(tbl.c.id)).mappings()]


def test_rank_removal_preserves_plans_and_allows_three_targets(db):
    cfg, engine = db
    old_table = table(engine)
    with Session(engine) as session:
        centre = make_centre(session, "MIG", "Migration fixture")
        person = make_sevadar(session, centre, 111, "Migration", "Fixture")
        event_type = EventType(name="Migration", code="MIG")
        session.add(event_type)
        session.flush()
        event = Event(name="Test event", centre_id=centre.id, event_type_id=event_type.id)
        session.add(event)
        session.flush()
        targets = []
        for i in range(3):
            area = SevaArea(
                name=f"Area {i}",
                code=f"A{i}",
                depth=1,
                parent_centre_id=centre.id,
                event_type_id=event_type.id,
            )
            session.add(area)
            session.flush()
            target = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=4)
            session.add(target)
            session.flush()
            targets.append(target.id)
        now = utc_now()
        common = dict(
            event_id=event.id,
            sevadar_id=person.id,
            submission_id=new_uuid(),
            source_centre_id=centre.id,
            source_location_slug="melbourne",
            verified_reference_hash="a" * 64,
            identity_hash="b" * 64,
            person_pinned=True,
            observed_person_hash="c" * 64,
            created_at=now,
            updated_at=now,
            created_by=new_uuid(),
            updated_by=new_uuid(),
        )
        for i, kind in enumerate(("secondary", "primary")):
            ident = new_uuid()
            session.execute(
                old_table.insert().values(
                    **common,
                    id=ident,
                    target_id=targets[i],
                    kind=kind,
                    version=4 + i,
                    notes=f"Keep {i}",
                )
            )
            session.add(
                AuditLog(
                    entity_type="tour_eoi_allocation",
                    entity_id=ident,
                    action="CREATE",
                    field="kind",
                    new_value=kind,
                    subject_version=4 + i,
                )
            )
        session.commit()
    before = all_rows(engine, TABLE)
    audit = all_rows(engine, "audit_log")
    before_triggers = triggers(engine)
    inspector = sa.inspect(engine)
    indexes = inspector.get_indexes(TABLE)
    fks = {fk["name"]: fk for fk in inspector.get_foreign_keys(TABLE)}
    command.upgrade(cfg, NEW)
    assert all_rows(engine, TABLE) == [{k: v for k, v in r.items() if k != "kind"} for r in before]
    assert all_rows(engine, "audit_log") == audit
    assert triggers(engine) == before_triggers
    inspector = sa.inspect(engine)
    assert inspector.get_indexes(TABLE) == indexes
    assert {fk["name"]: fk for fk in inspector.get_foreign_keys(TABLE)} == fks
    assert {u["name"] for u in inspector.get_unique_constraints(TABLE)} == {
        "uq_tour_alloc_person_target",
        "uq_tour_alloc_eoi_target",
    }
    assert {c["name"] for c in inspector.get_check_constraints(TABLE)} == {"ck_tour_alloc_version"}
    new_table = table(engine)
    third = dict(common, id=new_uuid(), target_id=targets[2], version=1, notes="Third")
    with engine.begin() as conn:
        conn.execute(new_table.insert().values(third))
    for conflict in ({"submission_id": new_uuid()}, {"sevadar_id": None}):
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
            conn.execute(new_table.insert().values(dict(third, **conflict, id=new_uuid())))
    with pytest.raises(RuntimeError, match="Cannot downgrade"):
        command.downgrade(cfg, OLD)
    with engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == NEW
        assert conn.scalar(sa.select(sa.func.count()).select_from(new_table)) == 3
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []


def test_empty_round_trip_and_unexpected_trigger_guard(db):
    cfg, engine = db
    before = sa.inspect(engine)
    initial_columns = {c["name"] for c in before.get_columns(TABLE)}
    initial_uniques = {u["name"] for u in before.get_unique_constraints(TABLE)}
    initial_checks = {c["name"] for c in before.get_check_constraints(TABLE)}
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER test_alloc_trigger AFTER UPDATE ON tour_eoi_allocation "
            "BEGIN SELECT OLD.kind; END"
        )
    with pytest.raises(RuntimeError, match="custom tour allocation triggers"):
        command.upgrade(cfg, NEW)
    with engine.begin() as conn:
        assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == OLD
        assert (
            conn.scalar(
                sa.text("SELECT COUNT(*) FROM sqlite_master WHERE name='test_alloc_trigger'")
            )
            == 1
        )
        conn.exec_driver_sql("DROP TRIGGER test_alloc_trigger")
    command.upgrade(cfg, NEW)
    command.downgrade(cfg, OLD)
    after = sa.inspect(engine)
    assert {c["name"] for c in after.get_columns(TABLE)} == initial_columns
    assert {u["name"] for u in after.get_unique_constraints(TABLE)} == initial_uniques
    assert {c["name"] for c in after.get_check_constraints(TABLE)} == initial_checks
