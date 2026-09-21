"""Regression coverage for data corrections and attendance timezone repair."""

from __future__ import annotations

from datetime import UTC, date, datetime
from importlib import import_module

import pytest
from sqlmodel import Session, select

from app import cli
from app.core.time import centre_timezone
from app.models.attendance import SevadarAttendance
from app.models.centre import AustralianState, Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family, FamilySangat
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.sangat import Sangat, SangatAddress
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.correct_attendance import correct_attendance_rows

migration = import_module("app.alembic.versions.0133_data_corrections")

pytestmark = [pytest.mark.integration, pytest.mark.migration, pytest.mark.regression]


def _centre(session: Session, *, name: str, code: str, state: AustralianState) -> Centre:
    centre = Centre(name=name, code=code, state=state)
    session.add(centre)
    session.flush()
    return centre


def _sangat(
    session: Session,
    centre: Centre,
    *,
    suburb: str | None = None,
    state: AustralianState | None = None,
    postcode: str | None = None,
) -> Sangat:
    person = Sangat(
        centre_id=centre.id,
        first_name="Correction",
        last_name="Subject",
    )
    session.add(person)
    session.flush()
    session.add(
        SangatAddress(
            sangat_id=person.id,
            suburb=suburb,
            state=state,
            postcode=postcode,
            is_primary=True,
        )
    )
    session.flush()
    return person


def _run_corrections(session: Session) -> None:
    session.commit()
    engine = session.get_bind()
    with engine.begin() as connection:
        migration._run_corrections(connection)
    session.expire_all()


def _attendance_subject(session: Session, centre: Centre) -> Sevadar:
    person = _sangat(session, centre)
    sevadar = Sevadar(sangat_id=person.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.flush()
    return sevadar


def test_orphan_sangat_gets_family(migrated_session: Session) -> None:
    centre = _centre(
        migrated_session,
        name="Adelaide Corrections",
        code="ADL-CORR",
        state=AustralianState.SA,
    )
    person = _sangat(
        migrated_session,
        centre,
        suburb="Norwood",
        state=AustralianState.SA,
        postcode="5067",
    )

    _run_corrections(migrated_session)

    link = migrated_session.exec(
        select(FamilySangat).where(FamilySangat.sangat_id == person.id)
    ).one()
    family = migrated_session.get(Family, link.family_id)
    assert family is not None
    assert family.centre_id == centre.id
    assert family.suburb == "Norwood"
    assert family.state == AustralianState.SA
    assert family.postcode == "5067"
    alias = migrated_session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_uuid == family.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id.startswith("FAM-ADL-CORR-")

    _run_corrections(migrated_session)
    links = migrated_session.exec(
        select(FamilySangat).where(FamilySangat.sangat_id == person.id)
    ).all()
    assert len(links) == 1


def test_existing_family_link_is_skipped(migrated_session: Session) -> None:
    centre = _centre(
        migrated_session,
        name="Melbourne Corrections",
        code="MEL-CORR",
        state=AustralianState.VIC,
    )
    person = _sangat(migrated_session, centre)
    family = Family(centre_id=centre.id)
    migrated_session.add(family)
    migrated_session.flush()
    migrated_session.add(FamilySangat(family_id=family.id, sangat_id=person.id))
    migrated_session.commit()

    _run_corrections(migrated_session)

    links = migrated_session.exec(
        select(FamilySangat).where(FamilySangat.sangat_id == person.id)
    ).all()
    assert len(links) == 1
    assert links[0].family_id == family.id


def test_suburb_backfills_from_primary_address(migrated_session: Session) -> None:
    centre = _centre(
        migrated_session,
        name="Hobart Corrections",
        code="HBA-CORR",
        state=AustralianState.TAS,
    )
    person = _sangat(
        migrated_session,
        centre,
        suburb="New Town",
        state=AustralianState.TAS,
        postcode="7000",
    )
    family = Family(centre_id=centre.id)
    migrated_session.add(family)
    migrated_session.flush()
    migrated_session.add(FamilySangat(family_id=family.id, sangat_id=person.id))
    migrated_session.commit()

    _run_corrections(migrated_session)

    corrected = migrated_session.get(Family, family.id)
    assert corrected is not None
    assert corrected.suburb == "New Town"
    assert corrected.state == AustralianState.TAS
    assert corrected.postcode == "7000"


def test_existing_suburb_is_not_overwritten(migrated_session: Session) -> None:
    centre = _centre(
        migrated_session,
        name="Perth Corrections",
        code="PER-CORR",
        state=AustralianState.WA,
    )
    person = _sangat(
        migrated_session,
        centre,
        suburb="Replacement",
        state=AustralianState.WA,
        postcode="6000",
    )
    family = Family(centre_id=centre.id, suburb="Keep This Suburb")
    migrated_session.add(family)
    migrated_session.flush()
    migrated_session.add(FamilySangat(family_id=family.id, sangat_id=person.id))
    migrated_session.commit()

    _run_corrections(migrated_session)

    corrected = migrated_session.get(Family, family.id)
    assert corrected is not None
    assert corrected.suburb == "Keep This Suburb"
    assert corrected.state == AustralianState.WA
    assert corrected.postcode == "6000"


def test_attendance_centre_is_corrected(migrated_session: Session) -> None:
    wrong = _centre(
        migrated_session,
        name="Adelaide Attendance",
        code="ADL-ATC",
        state=AustralianState.SA,
    )
    deployment = _centre(
        migrated_session,
        name="Melbourne Attendance",
        code="MEL-ATC",
        state=AustralianState.VIC,
    )
    sevadar = _attendance_subject(migrated_session, wrong)
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=wrong.id,
        event_time=datetime(2026, 1, 1, 0, 30),
        business_day=date(2026, 1, 1),
        manual_reason="legacy import",
    )
    migrated_session.add_all([DatabaseCentre(centre_id=deployment.id), attendance])
    migrated_session.commit()

    assert correct_attendance_rows(migrated_session) == 1

    migrated_session.refresh(attendance)
    assert attendance.centre_id == deployment.id
    assert attendance.manual_reason == (
        f"legacy import; timezone corrected from {wrong.id} to {deployment.id}"
    )


def test_already_correct_attendance_is_skipped(migrated_session: Session) -> None:
    deployment = _centre(
        migrated_session,
        name="Melbourne Attendance",
        code="MEL-SKIP",
        state=AustralianState.VIC,
    )
    sevadar = _attendance_subject(migrated_session, deployment)
    original_time = datetime(2026, 1, 1, 0, 0)
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=deployment.id,
        event_time=original_time,
        business_day=date(2026, 1, 1),
    )
    migrated_session.add_all([DatabaseCentre(centre_id=deployment.id), attendance])
    migrated_session.commit()

    assert correct_attendance_rows(migrated_session) == 0

    migrated_session.refresh(attendance)
    assert attendance.event_time == original_time.replace(tzinfo=UTC)
    assert attendance.centre_id == deployment.id


def test_cli_exits_without_database_centre(
    migrated_session: Session,
    migrated_engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    migrated_session.commit()
    monkeypatch.setenv("DB_URL", str(migrated_engine.url))

    assert cli.main(["correct-attendance"]) == 1

    output = capsys.readouterr().out
    assert "requires exactly one database_centre row" in output


def test_cli_reports_zero_when_nothing_to_fix(
    migrated_session: Session,
    migrated_engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    deployment = _centre(
        migrated_session,
        name="Melbourne Attendance",
        code="MEL-ZERO",
        state=AustralianState.VIC,
    )
    migrated_session.add(DatabaseCentre(centre_id=deployment.id))
    migrated_session.commit()
    monkeypatch.setenv("DB_URL", str(migrated_engine.url))

    assert cli.main(["correct-attendance"]) == 0

    assert capsys.readouterr().out.strip() == "0 rows needed correction"


def test_timestamp_reverse_conversion_uses_both_centre_timezones(
    migrated_session: Session,
) -> None:
    wrong = _centre(
        migrated_session,
        name="Adelaide Attendance",
        code="ADL-TIME",
        state=AustralianState.SA,
    )
    deployment = _centre(
        migrated_session,
        name="Melbourne Attendance",
        code="MEL-TIME",
        state=AustralianState.VIC,
    )
    sevadar = _attendance_subject(migrated_session, wrong)
    stored_utc = datetime(2026, 1, 1, 0, 30)
    attendance = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=wrong.id,
        scheduled_time=stored_utc,
        start_time=stored_utc,
        event_time=stored_utc,
        event_end_time=stored_utc,
        end_time=stored_utc,
        business_day=date(2026, 1, 1),
    )
    migrated_session.add_all([DatabaseCentre(centre_id=deployment.id), attendance])
    migrated_session.commit()

    assert correct_attendance_rows(migrated_session) == 1

    migrated_session.refresh(attendance)
    expected = datetime(2026, 1, 1, 0, tzinfo=UTC)
    for column in (
        "scheduled_time",
        "start_time",
        "event_time",
        "event_end_time",
        "end_time",
    ):
        assert getattr(attendance, column) == expected
    assert attendance.business_day == date(2026, 1, 1)
    assert attendance.centre_id == deployment.id
    assert centre_timezone(migrated_session, deployment.id).key == "Australia/Melbourne"
