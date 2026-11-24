"""Display helpers for dates and times in the database centre's zone."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.services import display_time
from app.services.display_time import (
    database_time_zone,
    database_today,
    display_date,
    display_datetime,
    export_date,
    export_date_or_blank,
    export_datetime,
    export_datetime_or_blank,
    export_generated,
    export_month,
    file_stamp,
)

pytestmark = [pytest.mark.unit]

MELBOURNE = ZoneInfo("Australia/Melbourne")


def test_display_datetime_uses_two_digit_day_and_lower_case_meridiem() -> None:
    value = datetime(2026, 8, 2, 4, 14, tzinfo=UTC)

    assert display_datetime(value, MELBOURNE) == "02 Aug 2026, 02:14 pm"


@pytest.mark.parametrize(
    ("utc_value", "expected"),
    [
        (datetime(2026, 10, 11, 13, 0, tzinfo=UTC), "12 Oct 2026, 12:00 am"),
        (datetime(2026, 10, 12, 1, 0, tzinfo=UTC), "12 Oct 2026, 12:00 pm"),
        (datetime(2026, 10, 12, 0, 59, tzinfo=UTC), "12 Oct 2026, 11:59 am"),
    ],
)
def test_display_datetime_midnight_and_noon(utc_value: datetime, expected: str) -> None:
    assert display_datetime(utc_value, MELBOURNE) == expected


def test_display_datetime_follows_the_daylight_saving_change() -> None:
    before = datetime(2026, 10, 3, 15, 59, tzinfo=UTC)
    after = datetime(2026, 10, 3, 16, 0, tzinfo=UTC)

    assert display_datetime(before, MELBOURNE) == "04 Oct 2026, 01:59 am"
    assert display_datetime(after, MELBOURNE) == "04 Oct 2026, 03:00 am"


def test_display_datetime_treats_naive_input_as_utc() -> None:
    assert display_datetime(datetime(2026, 3, 15, 9, 0), MELBOURNE) == "15 Mar 2026, 08:00 pm"


def test_display_date_never_shifts_a_calendar_date() -> None:
    assert display_date(date(2026, 10, 12)) == "12 Oct 2026"
    assert display_date(date(2026, 1, 1)) == "01 Jan 2026"


def test_export_datetime_has_no_comma_so_spreadsheets_read_one_value() -> None:
    value = datetime(2026, 8, 2, 4, 14, tzinfo=UTC)

    assert export_datetime(value, MELBOURNE) == "02 Aug 2026 02:14 pm"
    assert export_datetime(datetime(2026, 3, 15, 9, 0), MELBOURNE) == "15 Mar 2026 08:00 pm"
    assert export_datetime(datetime(2026, 10, 11, 13, 0, tzinfo=UTC), MELBOURNE) == (
        "12 Oct 2026 12:00 am"
    )
    assert export_datetime(datetime(2026, 10, 12, 1, 0, tzinfo=UTC), MELBOURNE) == (
        "12 Oct 2026 12:00 pm"
    )


def test_export_date_never_shifts_a_calendar_date() -> None:
    assert export_date(date(2026, 10, 12)) == "12 Oct 2026"
    assert export_date(date(2026, 1, 1)) == "01 Jan 2026"


def test_export_month_and_file_stamp_and_generated_line(
    session: Session, configure_database_centre
) -> None:
    centre = Centre(name="Melbourne", code="MLB", state="VIC")
    session.add(centre)
    session.commit()
    configure_database_centre(session, centre.id)
    instant = datetime(2026, 10, 12, 4, 14, tzinfo=UTC)

    assert export_month("2026-10") == "Oct 2026"
    assert file_stamp(session, instant) == "2026-10-12_1514"
    assert export_generated(session, instant) == "12 Oct 2026 03:14 pm"


def test_export_blank_helpers_accept_raw_sql_text_and_empty_values() -> None:
    assert export_datetime_or_blank("2026-03-15 09:00:00", MELBOURNE) == "15 Mar 2026 08:00 pm"
    assert export_datetime_or_blank(None, MELBOURNE) == ""
    assert export_date_or_blank("2026-03-15 00:00:00") == "15 Mar 2026"
    assert export_date_or_blank(None) == ""
    assert export_date_or_blank("") == ""


def test_database_time_zone_reads_the_database_centre(
    session: Session, configure_database_centre
) -> None:
    centre = Centre(name="Perth", code="PRT", state="WA")
    session.add(centre)
    session.commit()
    configure_database_centre(session, centre.id)

    assert database_time_zone(session) == ZoneInfo("Australia/Perth")


def test_database_time_zone_is_utc_with_one_warning_when_unconfigured(
    session: Session, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert session.exec(select(DatabaseCentre)).first() is None
    # Alembic's fileConfig (run by earlier migration tests) disables existing loggers.
    monkeypatch.setattr(display_time.logger, "disabled", False)
    monkeypatch.setattr(display_time, "_missing_warned", False)
    with caplog.at_level(logging.WARNING, logger=display_time.__name__):
        zone = database_time_zone(session)

    assert zone == ZoneInfo("UTC")
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_database_today_uses_the_database_zone(
    session: Session, configure_database_centre, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre = Centre(name="Kiritimati", code="KIR", state="WA", timezone="Pacific/Kiritimati")
    session.add(centre)
    session.commit()
    configure_database_centre(session, centre.id)

    assert database_today(session) == datetime.now(ZoneInfo("Pacific/Kiritimati")).date()


def test_date_helpers_refuse_an_instant_instead_of_dropping_its_zone() -> None:
    instant = datetime(2026, 10, 11, 23, 0, tzinfo=UTC)

    with pytest.raises(TypeError):
        display_date(instant)
    with pytest.raises(TypeError):
        export_date(instant)


def test_missing_database_centre_warns_once_per_process(
    session: Session, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(display_time, "_missing_warned", False)
    monkeypatch.setattr(display_time.logger, "disabled", False)
    with caplog.at_level(logging.WARNING, logger=display_time.__name__):
        database_time_zone(session)
        database_time_zone(session)

    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [(date(2026, 8, 2), "2 August 2026"), (date(2026, 9, 30), "30 September 2026")],
)
def test_display_date_long_uses_fixed_english_month_names(value: date, expected: str) -> None:
    assert display_time.display_date_long(value) == expected


def test_profile_pdf_long_dates_use_the_fixed_table() -> None:
    from app.services.sevadar_profile_pdf import _format_date_long

    assert _format_date_long("2026-09-05") == "5 September 2026"
