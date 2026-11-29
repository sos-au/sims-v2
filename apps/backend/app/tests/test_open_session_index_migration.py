"""The open-session index covers live rows only; imported v1 rows keep their open days."""

from __future__ import annotations

from datetime import date, datetime

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.sqlite import configure_sqlite_connection
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.attendance_write import ManualAttendanceValues, insert_qr_attendance

pytestmark = [pytest.mark.integration, pytest.mark.migration]
OLD = "0159_tour_allocation_roles"
NEW = "0160_open_session_index_live_rows"
INDEX = "uq_sevadar_attendance_open_session"
OLD_PREDICATE = "WHERE deleted_at IS NULL AND end_time IS NULL"
NEW_PREDICATE = "WHERE deleted_at IS NULL AND end_time IS NULL AND source <> 'LEGACY'"
DAY = date(2026, 3, 7)


def _sevadar(db: Session) -> tuple[str, str]:
    centre = Centre(name="Open Index Centre", code="OPEN-IDX", state="VIC")
    db.add(centre)
    db.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Open", last_name="Index", gender=GenderEnum.MALE
    )
    db.add(sangat)
    db.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    db.add(sevadar)
    db.commit()
    return centre.id, sevadar.id


def _open_row(centre_id: str, sevadar_id: str, source: AttendanceSource, hour: int):
    start = datetime(2026, 3, 6, hour)
    return SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre_id,
        start_time=start,
        event_time=start,
        business_day=DAY,
        source=source,
    )


def _index_sql(engine: sa.Engine) -> str:
    with engine.connect() as conn:
        return conn.execute(
            sa.text("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = :name"),
            {"name": INDEX},
        ).scalar_one()


def _close(engine: sa.Engine, row_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE sevadar_attendance SET end_time = start_time WHERE id = :id"),
            {"id": row_id},
        )


def test_index_frees_legacy_rows_and_downgrade_refuses_extra_open_rows(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'open-index.db'}"
    monkeypatch.setenv("DB_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, OLD)
    engine = sa.create_engine(url)
    sa.event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as db:
            centre_id, sevadar_id = _sevadar(db)
            first = _open_row(centre_id, sevadar_id, AttendanceSource.LEGACY, 9)
            db.add(first)
            db.commit()
            first_id = first.id
            db.add(_open_row(centre_id, sevadar_id, AttendanceSource.LEGACY, 11))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        command.upgrade(cfg, NEW)
        assert _index_sql(engine).endswith(NEW_PREDICATE)
        with Session(engine) as db:
            second = _open_row(centre_id, sevadar_id, AttendanceSource.LEGACY, 11)
            live = _open_row(centre_id, sevadar_id, AttendanceSource.QR, 12)
            db.add_all([second, live])
            db.commit()
            second_id, live_id = second.id, live.id
            db.add(_open_row(centre_id, sevadar_id, AttendanceSource.MANUAL, 13))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        with pytest.raises(RuntimeError, match="Cannot restore one open attendance session"):
            command.downgrade(cfg, OLD)
        # A refused downgrade leaves the live-row index in place.
        assert _index_sql(engine).endswith(NEW_PREDICATE)

        _close(engine, second_id)
        _close(engine, live_id)
        command.downgrade(cfg, OLD)
        assert _index_sql(engine).endswith(OLD_PREDICATE)
        with engine.connect() as conn:
            open_ids = conn.execute(
                sa.text("SELECT id FROM sevadar_attendance WHERE end_time IS NULL")
            ).all()
        assert open_ids == [(first_id,)]

        command.upgrade(cfg, NEW)
        assert _index_sql(engine).endswith(NEW_PREDICATE)
    finally:
        engine.dispose()


def test_qr_check_in_beside_open_legacy_row_opens_one_live_session(
    migrated_session: Session,
) -> None:
    centre_id, sevadar_id = _sevadar(migrated_session)
    legacy = _open_row(centre_id, sevadar_id, AttendanceSource.LEGACY, 9)
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    migrated_session.add_all(
        [
            legacy,
            User(id="open-index-actor", username="open-index-actor"),
            UserCentreRole(user_id="open-index-actor", role_id=role.id, centre_id=None),
        ]
    )
    migrated_session.commit()
    start = datetime(2026, 3, 6, 23)
    values = ManualAttendanceValues(
        start_time=start,
        end_time=None,
        event_time=start,
        event_end_time=None,
        business_day=DAY,
    )

    def check_in(card: str) -> str:
        return insert_qr_attendance(
            migrated_session,
            centre_id=centre_id,
            sevadar_id=sevadar_id,
            values=values,
            card_reference=card,
            actor_id="open-index-actor",
        )

    live_id = check_in("card-one")
    migrated_session.commit()

    assert live_id != legacy.id
    assert check_in("card-one") == live_id
    with pytest.raises(HTTPException) as refused:
        check_in("card-two")
    assert refused.value.status_code == 409
    migrated_session.expire_all()
    stored_legacy = migrated_session.get(SevadarAttendance, legacy.id)
    assert stored_legacy is not None
    assert stored_legacy.end_time is None
