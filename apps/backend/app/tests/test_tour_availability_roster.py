"""Workbook rows disclose only the original eligible EOI and its own dated questions."""

from dataclasses import replace
from datetime import date

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.time import centre_today
from app.models.base import new_uuid
from app.models.sangat import GenderEnum, Sangat
from app.models.seva_area import Event
from app.models.sevadar import Sevadar
from app.models.tour_allocation import TourAllocation
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services.auth import get_effective_access
from app.services.tour_availability_roster import get_roster
from app.tests.test_tour_allocation import _input, data  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def test_roster_only_uses_explicit_dates_from_each_current_form(
    authz_client,
    session,
    data,  # noqa: F811 -- imported pytest fixture
):
    event = session.get(Event, data.event)
    year = centre_today(session, data.mel).year + 1
    event.name = f"Master Tour Melbourne {year}"
    session.add(event)
    mel = session.get(TourEoiSubmission, data.mel_eoi)
    adl = session.get(TourEoiSubmission, data.adl)

    def question(source, label, *, form=None, active=True):
        q = TourEoiQuestion(
            centre_id=source.centre_id,
            location_slug=source.location_slug,
            form_id=form or source.form_id,
            remote_id=new_uuid(),
            prompt=f"Are you available for {label}?",
            question_type="yes_no",
            active=active,
        )
        session.add(q)
        return q.remote_id

    shared = question(adl, f"Tour Week — 22–25 April {year}")
    question(mel, f"10–11 April {year}")
    question(mel, f"Tour Week — 21–25 April {year}")
    question(mel, f"3 May {year + 1}")
    question(mel, f"18 June {year}", form=new_uuid())
    question(mel, f"19 June {year}", active=False)
    no_reply = question(adl, f"27 April {year}")
    mel.availability = "yes"  # these EOIs deliberately omit per-date answers
    mel.answers = {}
    mel.unavailable_dates = []
    adl.answers = {shared: True, no_reply: "not a yes/no"}
    adl.unavailable_dates = [f"24 April {year}"]
    sd = session.get(Sevadar, adl.sevadar_id)
    sg = session.get(Sangat, sd.sangat_id)
    sd.email = "test@example.invalid"
    sd.birth_year = centre_today(session, sg.centre_id).year - 41
    sg.mobile = "0000000000"
    sg.gender = GenderEnum.FEMALE
    session.add_all([adl, mel, sd, sg])
    session.commit()
    for sub, role in ((adl, "SECONDARY"), (mel, "THIRD_INCHARGE")):
        assert (
            authz_client.post(data.url, json={**_input(sub.id, data.a), "role": role}).status_code
            == 204
        )

    access = get_effective_access(session, data.actor)

    def roster(scope=access):
        return get_roster(session, "melbourne", event, settings, scope)

    result = roster()
    assert result.dates == [date(year, 4, i) for i in (10, 11, 21, 22, 23, 24, 25, 27)]
    rows = {r.locked[2]: r for r in result.rows}
    assert len(rows) == 2
    assert set(result.areas) == {data.a, data.b}
    assert "Kitchen" in result.areas[data.a] and "Parking" in result.areas[data.b]
    assert all(r.area_id == data.a for r in result.rows)
    assert all(
        r.tour_available is None for r in result.rows
    )  # EOI yes/partial is not reconfirmation.
    assert set(rows["Melbourne"].days.values()) == {True}
    assert rows["Melbourne"].locked[5] == "Third IC"
    assert date(year, 4, 27) not in rows["Melbourne"].days
    a = rows["Adelaide"]
    assert a.days == {
        date(year, 4, i): value
        for i, value in [(22, True), (23, True), (24, False), (25, True), (27, None)]
    }
    assert a.locked[3:] == (
        "Test",
        "Adelaide",
        "Secondary Sevadar",
        "0000000000",
        "test@example.invalid",
        "41",
        "Female",
        "",
    )
    assert len(a.locked) == 11 and a.version == 1 and a.reviewed is None
    assert a.allocation_id != rows["Melbourne"].allocation_id
    draft = session.get(TourAllocation, a.allocation_id)
    draft.reviewed_tour_available = False
    draft.notes = "Internal planner note"
    draft.reviewed_comment = "Can help with pack-up"
    session.add(draft)
    session.commit()
    after = next(r for r in roster().rows if r.allocation_id == a.allocation_id)
    assert after.tour_available is False and after.days == a.days and after.reviewed is None
    assert a.comments == "" and after.comments == "Can help with pack-up"
    restricted = replace(
        access,
        national_permissions=access.national_permissions - {"sevadar.read"},
        centre_permissions={},
    )
    private = next(r for r in roster(restricted).rows if r.locked[2] == "Adelaide")
    assert private.locked[3:5] == ("", "")
    assert private.locked[6:] == ("", "", "", "", "")
    assert private.days == a.days
    # The same form/source pair is no longer the identity which was originally allocated.
    adl.form_id = new_uuid()
    session.add(adl)
    session.commit()
    assert [r.locked[2] for r in roster().rows] == ["Melbourne"]
    # Do not manufacture a continuous run of reviewer columns from event dates, or
    # leak questions from another tour year to 'help' an empty sheet.
    event.start_date = date(year, 6, 1)
    event.end_date = date(year, 6, 30)
    session.add(event)
    session.commit()
    with pytest.raises(HTTPException, match="No dated availability"):
        roster()


def test_empty_event_can_export_all_configured_area_headers(session, data):  # noqa: F811
    event = session.get(Event, data.event)
    access = get_effective_access(session, data.actor)
    for name in ("Melbourne Tour", "Melbourne Tour 2099"):
        event.name = name
        session.add(event)
        session.commit()
        roster = get_roster(session, "melbourne", event, settings, access)
        assert roster.rows == [] and roster.dates == []
        assert set(roster.areas) == {data.a, data.b}
