"""Readable filter lines for export files."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.seva_area import EventType
from app.services.card_messages import STATUS_LABELS
from app.services.filter_description import describe_filters, filter_text

pytestmark = [pytest.mark.unit]


@pytest.fixture
def centre(session: Session, configure_database_centre) -> Centre:
    row = Centre(name="Melbourne", code="MLB", state="VIC")
    session.add(row)
    session.commit()
    configure_database_centre(session, row.id)
    return row


def test_names_dates_booleans_and_lists_are_written_in_plain_words(
    session: Session, centre: Centre
) -> None:
    scope = {
        "centres": ["Melbourne", "Sydney"],
        "selected_centre": "Melbourne",
        "from": "2026-10-01",
        "to": "2026-10-31",
        "initiated": True,
        "on_waitlist": False,
        "seva_area": "Property / Kitchen",
        "search": None,
        "limit": 10000,
    }

    parts = describe_filters(session, scope)

    assert parts == [
        "Centres: Melbourne, Sydney",
        "Centre: Melbourne",
        "From: 01 Oct 2026",
        "To: 31 Oct 2026",
        "Initiated: Yes",
        "On waitlist: No",
        "Seva area: Property / Kitchen",
        "Row limit: 10000",
    ]


def test_event_type_id_becomes_its_name_and_unknown_keys_get_a_plain_label(
    session: Session, centre: Centre
) -> None:
    event_type = EventType(name="Sunday Satsang", code="SUN")
    session.add(event_type)
    session.commit()

    parts = describe_filters(
        session, {"event_type_id": event_type.id, "wednesday_available": True, "odd_new_key": "x"}
    )

    assert parts == [
        "Event type: Sunday Satsang",
        "Wednesday available: Yes",
        "Odd new key: x",
    ]
    assert event_type.id not in " ".join(parts)


def test_value_labels_replace_card_status_codes(session: Session, centre: Centre) -> None:
    parts = describe_filters(
        session,
        {"status": ["DRAFT", "PRINTED"]},
        value_labels={"status": STATUS_LABELS},
    )

    assert parts == ["Status: Not printed, Printed"]


def test_selection_weekday_and_snapshot_are_readable(session: Session, centre: Centre) -> None:
    parts = describe_filters(
        session,
        {
            "selection": {"requested_count": 6, "included_count": 5, "excluded_count": 1},
            "weekday": 3,
            "snapshot_at": "2026-10-12T04:14:00+00:00",
        },
    )

    assert parts == [
        "Selection: 6 requested, 5 included, 1 left out",
        "Weekday: Wednesday",
        "Data as at: 12 Oct 2026 03:14 pm",
    ]


def test_filter_text_joins_parts_and_says_none_when_empty(session: Session, centre: Centre) -> None:
    assert filter_text(session, {"selected_centre": "Melbourne", "limit": 5}) == (
        "Centre: Melbourne; Row limit: 5"
    )
    assert filter_text(session, {"search": None}) == "None"


def test_any_date_or_datetime_value_is_written_never_an_iso_stamp(
    session: Session, centre: Centre
) -> None:
    from datetime import UTC, date, datetime

    scope = {
        "generated_at": "2026-11-09T00:28:03.447650+00:00",
        "closes": datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
        "opened_on": date(2026, 10, 1),
        "other_day": "2026-10-02",
        "some_list": ["2026-10-03", "2026-10-04T05:00:00Z"],
    }

    text = filter_text(session, scope)

    assert "T0" not in text
    assert "+00:00" not in text
    assert "09 Nov 2026 11:28 am" in text
    assert "Closes: 09 Nov 2026 12:00 pm" in text
    assert "Opened on: 01 Oct 2026" in text
    assert "Other day: 02 Oct 2026" in text
    assert "Some list: 03 Oct 2026, 04 Oct 2026 04:00 pm" in text
