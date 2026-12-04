"""Synthetic end-to-end checks of the protected availability spreadsheet roundtrip."""

from dataclasses import replace
from datetime import date
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from sqlmodel import select

from app.api.deps import _get_current_auth_session
from app.main import app
from app.models.base import new_uuid
from app.models.role_enum import Role
from app.models.seva import Seva
from app.models.seva_area import Event
from app.models.tour_allocation import TourAllocation
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services import privileged_assurance, tour_availability
from app.services.mfa_totp import ASSURANCE_PASSWORD
from app.services.tour_availability_workbook import (
    TOUR_AVAILABILITY_HEADER,
    build_workbook,
    parse_workbook,
)
from app.tests.export_assertions import UUID_TEXT_RE
from app.tests.test_tour_allocation import BASE, _input, data  # noqa: F401 (fixture)
from app.tests.tour_eoi_support import user_with

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

DAYS = ("2027-03-12", "2027-03-13")
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def sheet(authz_client, session, data):  # noqa: F811
    event = session.get(Event, data.event)
    event.start_date, event.end_date = map(date.fromisoformat, DAYS)
    session.add(event)
    sub = session.get(TourEoiSubmission, data.mel_eoi)
    answers = {}
    for day, response in zip(DAYS, (True, False), strict=True):
        q = TourEoiQuestion(
            centre_id=sub.centre_id,
            location_slug=sub.location_slug,
            form_id=sub.form_id,
            remote_id=new_uuid(),
            question_type="yes_no",
            prompt=f"Are you available on {day}?",
        )
        session.add(q)
        answers[q.remote_id] = response
    sub.answers = answers
    sub.unavailable_dates = []
    session.add(sub)
    session.commit()
    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.a)).status_code == 204
    return data


def _url(sheet):
    return f"{BASE}/melbourne/{sheet.event}/spreadsheet"


def _row(client, sheet):
    res = client.get(f"{BASE}/melbourne", params={"event_id": sheet.event})
    assert res.status_code == 200, res.text
    rows = res.json()["assignments"]
    assert len(rows) == 1
    return rows[0]


def _archive(client, sheet):
    res = client.get(_url(sheet))
    assert res.status_code == 200, res.text[:200] if res.status_code != 200 else ""
    assert res.headers["content-type"].startswith("application/zip")
    assert res.headers["content-disposition"] == 'attachment; filename="melbourne-allocations.zip"'
    with ZipFile(BytesIO(res.content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _get(client, sheet):
    return _archive(client, sheet)["Master.xlsx"]


def _upload(client, url, payload, token=None):
    return client.post(
        url,
        files={"file": ("review.xlsx", payload, MIME)},
        data={"preview_token": token} if token is not None else {},
    )


def _edit(payload, *values, tamper=False, overall=None, comment=None):
    with BytesIO(payload) as contents:
        book = load_workbook(contents)
    sheet = book["Allocations"]
    header = list(sheet.iter_rows(min_row=2, max_row=2))[0]
    cells = [
        sheet.cell(3, cell.column) for cell in header if getattr(cell.value, "isoformat", None)
    ]
    assert len(cells) == len(DAYS)
    assert sheet.protection.sheet and all(not cell.protection.locked for cell in cells)
    if tamper:
        name = next(cell for cell in header if cell.value == "First name")
        assert name.protection.locked and sheet.cell(3, name.column).protection.locked
        sheet.cell(3, name.column).value = "Changed locked field"
    elif values:
        for cell, value in zip(cells, values, strict=True):
            cell.value = value
    if overall is not None:
        column = next(cell.column for cell in header if cell.value == TOUR_AVAILABILITY_HEADER)
        cell = sheet.cell(3, column)
        assert not cell.protection.locked
        cell.value = overall
    if comment is not None:
        column = next(cell.column for cell in header if cell.value == "Comments")
        cell = sheet.cell(3, column)
        assert not cell.protection.locked
        cell.value = comment
    with BytesIO() as output:
        book.save(output)
        book.close()
        return output.getvalue()


def _assert_no_seva(session):
    assert session.exec(select(Seva.id)).all() == []


def test_area_comment_only_then_master_clear_preserves_planner_notes_and_other_area(
    authz_client, session, sheet
):
    # The same applicant has two allocations: the hidden allocation ID, not
    # the visible name or EOI ID, determines which review gets the comment.
    assert authz_client.post(sheet.url, json=_input(sheet.mel_eoi, sheet.b)).status_code == 204
    files, url = _archive(authz_client, sheet), _url(sheet)
    kitchen = parse_workbook(files["Kitchen.xlsx"])
    parking = parse_workbook(files["Parking.xlsx"])
    master = parse_workbook(files["Master.xlsx"])
    target = kitchen.rows[0].allocation_id
    other = parking.rows[0].allocation_id
    assert all(r.comments == "" for r in (*master.rows, *kitchen.rows, *parking.rows))
    before = session.get(TourAllocation, target)
    planner_notes = before.notes
    assert planner_notes
    book = load_workbook(BytesIO(files["Kitchen.xlsx"]))
    try:
        tab = book["Allocations"]
        key = next(cell for cell in tab[2] if cell.value == "Allocation ID")
        assert tab.column_dimensions[key.column_letter].hidden
        assert planner_notes not in {cell.value for cells in tab.iter_rows() for cell in cells}
    finally:
        book.close()
    submission = session.get(TourEoiSubmission, sheet.mel_eoi)
    source = (dict(submission.answers), submission.availability, list(submission.unavailable_dates))

    def preview(file):
        response = _upload(authz_client, url + "/preview", file)
        assert response.status_code == 200, response.text
        return response.json()

    assert (
        _upload(
            authz_client, url + "/preview", _edit(files["Kitchen.xlsx"], comment="x" * 501)
        ).status_code
        == 422
    )
    edited = _edit(files["Kitchen.xlsx"], comment="Confirmed with team lead")
    reviewed = preview(edited)
    (change,) = reviewed["changes"]
    assert change["allocation_id"] == target
    assert change["comment_before"] == "" and change["comment_after"] == "Confirmed with team lead"
    assert not change["added_dates"] and not change["removed_dates"]
    assert change["tour_available_before"] is None and change["tour_available_after"] is None
    session.expire_all()
    assert session.get(TourAllocation, target).reviewed_comment is None  # preview is read-only
    assert _upload(authz_client, url + "/confirm", edited, reviewed["preview_token"]).json() == {
        "updated": 1
    }
    session.expire_all()
    a, b = session.get(TourAllocation, target), session.get(TourAllocation, other)
    assert a.notes == b.notes == planner_notes
    assert a.reviewed_comment == "Confirmed with team lead" and b.reviewed_comment is None
    assert a.reviewed_availability is None and a.reviewed_tour_available is None
    assert a.version == 2 and b.version == 1
    assert _upload(authz_client, url + "/preview", files["Master.xlsx"]).status_code == 409
    assert _upload(authz_client, url + "/preview", files["Kitchen.xlsx"]).status_code == 409
    assert preview(files["Parking.xlsx"])["changes"] == []

    fresh = parse_workbook(_get(authz_client, sheet))
    assert {r.allocation_id: r.comments for r in fresh.rows} == {
        target: "Confirmed with team lead",
        other: "",
    }
    cleared = build_workbook(
        replace(
            fresh,
            rows=tuple(
                replace(r, comments="") if r.allocation_id == target else r for r in fresh.rows
            ),
        )
    )
    reviewed = preview(cleared)
    (change,) = reviewed["changes"]
    assert (change["comment_before"], change["comment_after"]) == ("Confirmed with team lead", "")
    assert _upload(authz_client, url + "/confirm", cleared, reviewed["preview_token"]).json() == {
        "updated": 1
    }
    session.expire_all()
    a = session.get(TourAllocation, target)
    assert a.reviewed_comment is None and a.notes == planner_notes and a.target_id == sheet.a
    assert a.reviewed_availability is a.reviewed_tour_available is None
    assert (
        set(source[0])
        and (submission.answers, submission.availability, submission.unavailable_dates) == source
    )
    assert all(not r.comments for r in parse_workbook(_get(authz_client, sheet)).rows)
    _assert_no_seva(session)


def test_archive_scopes_include_empty_areas_and_cannot_be_relabelled(authz_client, sheet):
    files = _archive(authz_client, sheet)
    assert set(files) == {"Master.xlsx", "Kitchen.xlsx", "Parking.xlsx"}
    allocation_id = _row(authz_client, sheet)["id"]
    for filename, payload in files.items():
        with BytesIO(payload) as stream:
            book = load_workbook(stream)
        assert book.sheetnames == ["Allocations"]
        ws = book["Allocations"]
        assert ws.protection.sheet
        allocation_column = next(c.column for c in ws[2] if c.value == "Allocation ID")
        expected = {"B1": sheet.event}
        if filename != "Master.xlsx":
            expected["F1"] = sheet.a if filename == "Kitchen.xlsx" else sheet.b
        if filename != "Parking.xlsx":
            expected[f"{get_column_letter(allocation_column)}3"] = allocation_id
        # Only the event, the optional area and the allocation ID may appear
        # as UUIDs; all must be in protected, hidden round-trip metadata.
        identifiers = {}
        for row in ws.iter_rows():
            for cell in row:
                if UUID_TEXT_RE.search(str(cell.value)):
                    assert cell.protection.locked
                    assert (
                        ws.row_dimensions[cell.row].hidden
                        or ws.column_dimensions[cell.column_letter].hidden
                    )
                    identifiers[cell.coordinate] = cell.value
        assert identifiers == expected
        book.close()
    master, kitchen, parking = [parse_workbook(files[name]) for name in files]
    assert master.area_id is None and kitchen.area_id == sheet.a and parking.area_id == sheet.b
    assert len(master.rows) == len(kitchen.rows) == 1 and not parking.rows
    assert parking.dates == master.dates and kitchen.rows[0].tour_available is None
    assert len({w.snapshot_token for w in (master, kitchen, parking)}) == 3
    url = _url(sheet) + "/preview"
    assert _upload(authz_client, url, files["Parking.xlsx"]).json()["changes"] == []
    for forged in (
        replace(kitchen, area_id=None),
        replace(kitchen, area_id=new_uuid()),
        replace(kitchen, area_id=sheet.b, snapshot_token=parking.snapshot_token),
        replace(kitchen, rows=(replace(kitchen.rows[0], version=999),)),
        replace(kitchen, rows=()),
    ):
        assert _upload(authz_client, url, build_workbook(forged)).status_code in {409, 422}


def test_area_files_remain_independent_and_overall_answer_does_not_stamp_dates(
    authz_client, session, sheet
):
    # One person can serve in two areas. Their independent allocation records
    # must remain intact when either area's reviewer responds No.
    assert authz_client.post(sheet.url, json=_input(sheet.mel_eoi, sheet.b)).status_code == 204
    files, url = _archive(authz_client, sheet), _url(sheet)
    for name in ("Kitchen.xlsx", "Parking.xlsx"):
        (row,) = parse_workbook(files[name]).rows
        assert row.fields[0] == "1" and row.tour_available is None

    def preview_edit(name, answer):
        edited = _edit(files[name], overall=answer)
        result = _upload(authz_client, url + "/preview", edited)
        assert result.status_code == 200, result.text
        (change,) = result.json()["changes"]
        assert change["tour_available_before"] is None
        assert change["tour_available_after"] is (answer == "Yes")
        assert change["added_dates"] == change["removed_dates"] == []
        return edited, result.json()["preview_token"]

    a, a_token = preview_edit("Kitchen.xlsx", "No")
    b, b_token = preview_edit("Parking.xlsx", "Yes")
    assert _upload(authz_client, url + "/confirm", a, a_token).json() == {"updated": 1}
    # An unrelated area gains another applicant after both sheets were exported;
    # neither that global row-number shift nor a changed version should block Parking.
    assert authz_client.post(sheet.url, json=_input(sheet.adl, sheet.a)).status_code == 204
    assert _upload(authz_client, url + "/confirm", b, b_token).json() == {"updated": 1}
    assert _upload(authz_client, url + "/preview", files["Master.xlsx"]).status_code == 409
    assert _upload(authz_client, url + "/preview", files["Kitchen.xlsx"]).status_code == 409
    session.expire_all()
    plans = session.exec(
        select(TourAllocation).where(TourAllocation.submission_id == sheet.mel_eoi)
    ).all()
    assert {p.target_id: p.reviewed_tour_available for p in plans} == {
        sheet.a: False,
        sheet.b: True,
    }
    assert all(p.reviewed_availability is None and p.version == 2 for p in plans)
    fresh = _archive(authz_client, sheet)
    for name in ("Master.xlsx", "Kitchen.xlsx", "Parking.xlsx"):
        assert _upload(authz_client, url + "/preview", fresh[name]).json()["changes"] == []
    _assert_no_seva(session)


def test_bundle_filename_safety_and_packaging_limits(authz_client, sheet, monkeypatch):
    used = {"master.xlsx"}
    labels = [
        "Master",
        "master",
        "CON",
        "lpt1.txt",
        "A/B",
        "A\\B",
        "../",
        "\0",
        "Café",
        "Cafe\u0301",
        "界" * 180,
    ]
    names = [tour_availability._area_filename(label, used) for label in labels]
    assert len(set(name.casefold() for name in names)) == len(names)
    assert all(name.endswith(".xlsx") and len(name.encode()) < 180 for name in names)
    assert all(
        not name.startswith(".") and not any(c in name for c in "/\\:<>|?*\0") for name in names
    )
    assert not {"master.xlsx", "con.xlsx", "lpt1.txt.xlsx"} & {name.casefold() for name in names}
    monkeypatch.setattr(tour_availability, "MAX_AREA_FILES", 1)
    assert authz_client.get(_url(sheet)).status_code == 422
    monkeypatch.setattr(tour_availability, "MAX_AREA_FILES", 2)
    monkeypatch.setattr(tour_availability, "MAX_ARCHIVE_BYTES", 100)
    assert authz_client.get(_url(sheet)).status_code == 422


def test_master_review_overall_and_dates_together_and_reject_clear(authz_client, session, sheet):
    sub = session.get(TourEoiSubmission, sheet.mel_eoi)
    sub.availability = "yes"
    session.add(sub)
    session.commit()
    original = _get(authz_client, sheet)
    assert parse_workbook(original).rows[0].tour_available is None
    url = _url(sheet)
    changed = _edit(original, "No", "No", overall="No", comment="Please call before event")
    preview = _upload(authz_client, url + "/preview", changed).json()
    (change,) = preview["changes"]
    assert change["tour_available_before"] is None and change["tour_available_after"] is False
    assert change["removed_dates"] == [DAYS[0]]
    assert (change["comment_before"], change["comment_after"]) == ("", "Please call before event")
    assert _upload(authz_client, url + "/confirm", changed, preview["preview_token"]).json() == {
        "updated": 1
    }
    fresh = parse_workbook(_get(authz_client, sheet))
    (row,) = fresh.rows
    assert row.tour_available is False and row.availability == (False, False)
    assert row.comments == "Please call before event"
    cleared = build_workbook(replace(fresh, rows=(replace(row, tour_available=None),)))
    assert _upload(authz_client, url + "/preview", cleared).status_code == 422
    # Explicit previous No is included in the preview, not mistaken for an unknown answer.
    retry = build_workbook(replace(fresh, rows=(replace(row, tour_available=True),)))
    (change,) = _upload(authz_client, url + "/preview", retry).json()["changes"]
    assert change["tour_available_before"] is False and change["tour_available_after"] is True
    assert change["comment_before"] is None and change["comment_after"] is None
    assert not change["added_dates"] and not change["removed_dates"]
    assert _row(authz_client, sheet)["target_id"] == sheet.a
    _assert_no_seva(session)


def test_preview_noop_confirm_and_all_no_keep_area_and_source_answers(authz_client, session, sheet):
    original = _get(authz_client, sheet)
    before = _row(authz_client, sheet)
    sub = session.get(TourEoiSubmission, sheet.mel_eoi)
    answers = dict(sub.answers)
    assert before.get("reviewed_availability") is None
    url = _url(sheet)
    noop = _upload(authz_client, url + "/preview", original)
    assert noop.status_code == 200, noop.text
    assert noop.json()["changes"] == []
    assert _row(authz_client, sheet)["version"] == before["version"]

    # Initially Yes / No. Approve one newly available date.
    both = _edit(original, "Yes", "Yes")
    checked = _upload(authz_client, url + "/preview", both)
    assert checked.status_code == 200, checked.text
    preview = checked.json()
    assert len(preview["changes"]) == 1
    change = preview["changes"][0]
    assert (change["allocation_id"], change["added_dates"], change["removed_dates"]) == (
        before["id"],
        [DAYS[1]],
        [],
    )
    assert _row(authz_client, sheet) == before
    saved = _upload(authz_client, url + "/confirm", both, preview["preview_token"])
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"updated": 1}
    after = _row(authz_client, sheet)
    assert after.get("reviewed_tour_available") is None
    assert after["reviewed_availability"] == dict.fromkeys(DAYS, True)
    assert after["version"] == before["version"] + 1
    assert (after["id"], after["target_id"]) == (before["id"], before["target_id"])
    # The export reflects the saved review, not the original EOI answers.
    fresh = _get(authz_client, sheet)
    noop = _upload(authz_client, url + "/preview", fresh)
    assert noop.status_code == 200 and noop.json()["changes"] == []
    neither = _edit(fresh, "No", "No")
    preview = _upload(authz_client, url + "/preview", neither).json()
    assert preview["changes"][0]["removed_dates"] == list(DAYS)
    saved = _upload(authz_client, url + "/confirm", neither, preview["preview_token"])
    assert saved.status_code == 200, saved.text
    retained = _row(authz_client, sheet)
    assert retained["reviewed_availability"] == dict.fromkeys(DAYS, False)
    assert retained["version"] == before["version"] + 2
    assert (retained["id"], retained["target_id"]) == (before["id"], before["target_id"])
    session.expire_all()
    assert session.get(TourEoiSubmission, sheet.mel_eoi).answers == answers
    _assert_no_seva(session)


def test_refuses_locked_field_changes_cross_event_and_stale_confirmation(authz_client, sheet):
    original = _get(authz_client, sheet)
    before = _row(authz_client, sheet)
    url = _url(sheet)
    assert _upload(authz_client, url + "/preview", _edit(original, tamper=True)).status_code in {
        409,
        422,
    }
    for wrong in (f"{BASE}/sydney/{sheet.syd_event}", f"{BASE}/sydney/{sheet.event}"):
        assert _upload(authz_client, wrong + "/spreadsheet/preview", original).status_code in {
            400,
            403,
            404,
            409,
            422,
        }
    edited = _edit(original, "Yes", "Yes")
    resp = _upload(authz_client, url + "/preview", edited)
    assert resp.status_code == 200
    token = resp.json()["preview_token"]
    assert _upload(
        authz_client, url + "/confirm", _edit(original, "No", "No"), token
    ).status_code in {400, 409, 422}
    assert _row(authz_client, sheet) == before
    assert (
        authz_client.put(
            f"{sheet.url}/{before['id']}",
            json={
                "target_id": sheet.b,
                "notes": "",
                "version": before["version"],
            },
        ).status_code
        == 204
    )
    assert _upload(authz_client, url + "/confirm", edited, token).status_code in {409, 422}
    assert _row(authz_client, sheet)["target_id"] == sheet.b
    assert _row(authz_client, sheet).get("reviewed_availability") is None


def test_read_only_user_cannot_download_preview_or_confirm(authz_client, session, sheet):
    url = _url(sheet)
    edited = _edit(_get(authz_client, sheet), "No", "No")
    resp = _upload(authz_client, url + "/preview", edited)
    assert resp.status_code == 200
    token = resp.json()["preview_token"]
    viewer = user_with(session, "reviewer@example.test", (Role.VIEWER, sheet.mel))
    authz_client.set_user(viewer)
    for res in (
        authz_client.get(url),
        _upload(authz_client, url + "/preview", edited),
        _upload(authz_client, url + "/confirm", edited, token),
    ):
        assert res.status_code in {403, 404}
        assert MIME not in res.headers.get("content-type", "")
    _assert_no_seva(session)


def test_export_policy_requires_step_up_before_download_preview_or_confirm(
    authz_client, monkeypatch, sheet
):
    url = _url(sheet)
    edited = _edit(_get(authz_client, sheet), "Yes", "Yes")
    checked = _upload(authz_client, url + "/preview", edited)
    assert checked.status_code == 200
    token = checked.json()["preview_token"]
    password_only = app.dependency_overrides[_get_current_auth_session]()
    password_only.assurance_level = ASSURANCE_PASSWORD
    password_only.assurance_expires_at = None
    monkeypatch.setitem(app.dependency_overrides, _get_current_auth_session, lambda: password_only)
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)
    for res in (
        authz_client.get(url),
        _upload(authz_client, url + "/preview", edited),
        _upload(authz_client, url + "/confirm", edited, token),
    ):
        assert res.status_code == 403
        assert res.json()["detail"] == "Requires TOTP step-up"
        assert "Content-Disposition" not in res.headers
    assert _row(authz_client, sheet).get("reviewed_availability") is None
