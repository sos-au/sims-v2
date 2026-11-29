"""A centre upload enriches submitted EOIs; it cannot discover or change SIMS people."""

import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook
from sqlmodel import select

from app.core.config import settings
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.role_enum import Role, permission_id, role_id
from app.models.sangat import Sangat
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType
from app.models.sevadar import SevadarStatus
from app.models.tour_eoi import TourEoiSubmission
from app.models.user import RolePermission
from app.services import tour_eoi_sync
from app.services.local_auth import ensure_local_credential
from app.tests.tour_eoi_support import (
    API,
    configure,
    item,
    make_centre,
    make_sevadar,
    payload,
    transport_for,
    user_with,
)

pytestmark = pytest.mark.unit
BASE = f"{API}/tour-eoi/allocation"
URL = f"{BASE}/melbourne/contacts/import"
FILE_URL = f"{BASE}/melbourne/contacts/upload"
HEADERS = ("first_name", "last_name", "phone_number", "location", "id")


@pytest.fixture
def pool(session, monkeypatch):
    configure(monkeypatch)
    # The same receiving database really can own the mirror rows for all four sources.
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:MEL,darwin:MEL,perth:PER"
    )
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    mel = make_centre(session)
    per = make_centre(session, "PER", "Perth")
    kind = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Master Tour")
    session.add(kind)
    session.flush()
    session.add(Event(name="Test Melbourne Tour", centre_id=mel.id, event_type_id=kind.id))
    session.add(Event(name="Test Perth Tour", centre_id=per.id, event_type_id=kind.id))
    session.commit()
    return mel


@pytest.fixture
def planner(authz_client, session, pool):
    user = user_with(session, "upload-planner@example.test", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(user)
    return authz_client


def mirror(session, centre, source="adelaide", ref="120", **extra):
    now = utc_now()
    row = TourEoiSubmission(
        **(
            {
                "remote_id": new_uuid(),
                "form_id": new_uuid(),
                "centre_id": centre.id,
                "location_slug": source,
                "external_reference_id": ref,
                "legacy_sevadar_id": int(ref) if ref.isdecimal() else None,
                "initials": "T.P.",
                "availability": "yes",
                "remote_submitted_at": now,
                "remote_updated_at": now,
                "match_status": "NOT_FOUND",
            }
            | extra
        )
    )
    session.add(row)
    session.commit()
    return row


def contact(ref="120", location="Adelaide", **extra):
    return (
        dict(
            first_name="Test",
            last_name="Person",
            phone_number="0491570006",
            location=location,
            id=ref,
        )
        | extra
    )


def upload(client, rows, location="adelaide"):
    res = client.post(URL, json={"location": location, "rows": rows})
    assert res.status_code == 200, res.text
    return res.json()


def candidates(client):
    res = client.get(f"{BASE}/melbourne")
    assert res.status_code == 200, res.text
    return {p["submission_id"]: p for p in res.json()["candidates"]}


def file_upload(client, rows, fmt="csv", location="Adelaide"):
    if fmt == "xlsx":
        book = Workbook()
        book.active.append(HEADERS)
        for row in rows:
            book.active.append(row)
        buf = BytesIO()
        book.save(buf)
        book.close()
        content = buf.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        text = StringIO()
        writer = csv.writer(text)
        writer.writerow(HEADERS)
        writer.writerows(rows)
        content = text.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    return client.post(
        FILE_URL,
        data={"location": location},
        files={"file": (f"contacts.{fmt}", content, mime)},
    )


def test_file_upload_requires_a_nonblank_source_location(planner):
    response = file_upload(planner, [], location="   ")
    assert response.status_code == 422
    assert response.json()["detail"] == "Select a source location."


@pytest.mark.parametrize("fmt", ["xlsx", "csv"])
def test_file_upload_keeps_text_ids_and_reports_actual_row_numbers(session, planner, pool, fmt):
    eoi = mirror(session, pool, ref="000601")
    twin = mirror(session, pool, source="darwin", ref="601")
    rows = [
        ["Test, First", "Person", "+61491570006", "Adelaide", "000601"],
        [],
        ["Test", "Unknown", "0491570000", "Adelaide", "601"],
    ]
    response = file_upload(planner, rows, fmt)
    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["created"], result["skipped"]) == (1, 1)
    assert [issue["row"] for issue in result["issues"]] == [4]
    assert "+61491570006" not in response.text
    board = candidates(planner)
    assert board[eoi.id]["display_name"] == "Test, First Person"
    assert board[eoi.id]["phone_number"] == "+61491570006"
    assert board[twin.id]["phone_number"] is None
    assert file_upload(planner, rows[:1], fmt).json()["unchanged"] == 1


def test_location_is_part_of_identity_and_an_import_is_idempotent(session, planner, pool):
    home = mirror(session, pool)
    other = mirror(session, pool, source="darwin")  # same receiving centre, reference and initials
    row = contact()
    result = upload(planner, [row])
    assert result == dict(created=1, updated=0, unchanged=0, skipped=0, issues=[])
    board = candidates(planner)
    assert board[home.id]["display_name"] == "Test Person"
    assert [board[home.id][k] for k in ("first_name", "last_name", "phone_number")] == [
        "Test",
        "Person",
        row["phone_number"],
    ]
    assert board[other.id]["phone_number"] is None
    assert board[other.id]["display_name"] != "Test Person"
    assert upload(planner, [row])["unchanged"] == 1
    assert upload(planner, [contact(last_name="Updated", phone_number="")])["updated"] == 1
    entry = candidates(planner)[home.id]
    assert entry["display_name"] == "Test Updated"
    assert entry["phone_number"] == row["phone_number"]  # blank does not erase
    audit = session.exec(select(AuditLog)).all()
    assert audit
    for log in audit:
        serialized = log.model_dump_json()
        assert row["phone_number"] not in serialized and "Updated" not in serialized
    assert session.get(TourEoiSubmission, home.id).sevadar_id is None


def test_bad_rows_report_spreadsheet_numbers_and_never_guess(session, planner, pool):
    valid = mirror(session, pool, ref="601")
    collision = mirror(session, pool, ref="120")
    mirror(session, pool, ref="410", snapshot_present=False)
    mirror(session, pool, ref="309")
    mirror(session, pool, ref="309")  # ambiguous identity in the live feed
    result = upload(
        planner,
        [
            contact("601"),
            contact("5120"),
            contact("410"),
            contact("309"),
            contact("120", location="Darwin"),
            contact("120"),
            contact("120", last_name="Different"),
        ],
    )
    assert result["skipped"] == 6 and result["created"] == 1
    assert sorted(x["row"] for x in result["issues"]) == list(range(3, 9))
    assert all(x["reason"] for x in result["issues"])
    assert "0491570006" not in str(result)
    people = candidates(planner)
    assert people[valid.id]["phone_number"] == "0491570006"
    assert people[collision.id]["phone_number"] is None
    assert len(people) < 7  # no applicant was created for the unknown IDs


def test_upload_never_changes_operational_sangat_or_grants_eligibility(planner, session, pool):
    linked = make_sevadar(session, pool, 120, "Source", "Profile", status=SevadarStatus.ACTIVE)
    person = session.get(Sangat, linked.sangat_id)
    original = (person.first_name, person.last_name, person.mobile)
    mirror(session, pool, source="melbourne", sevadar_id=linked.id, match_status="MATCHED")
    unavailable = mirror(session, pool, source="melbourne", ref="230", availability="no")
    assert (
        upload(
            planner,
            [contact(location="melbourne"), contact("230", location="melbourne")],
            "melbourne",
        )["created"]
        == 2
    )
    session.refresh(person)
    assert (person.first_name, person.last_name, person.mobile) == original
    assert session.get(TourEoiSubmission, unavailable.id).availability == "no"
    assert unavailable.id not in candidates(planner)


def test_sims_phone_fallback_respects_record_read_access(planner, session, pool):
    linked = make_sevadar(session, pool, 120, "Source", "Profile", status=SevadarStatus.ACTIVE)
    person = session.get(Sangat, linked.sangat_id)
    person.mobile = "0491570007"
    session.add(person)
    session.commit()
    eoi = mirror(session, pool, source="melbourne", sevadar_id=linked.id, match_status="MATCHED")
    assert candidates(planner)[eoi.id]["phone_number"] == "0491570007"
    grant = session.exec(
        select(RolePermission).where(
            RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
            RolePermission.permission_id == permission_id("sevadar.read"),
        )
    ).one()
    session.delete(grant)
    session.commit()
    entry = candidates(planner)[eoi.id]
    assert (entry["first_name"], entry["last_name"], entry["phone_number"]) == (None, None, None)


@pytest.mark.parametrize("guest_key", ["remote_id", "id"])
def test_guest_uuid_only_and_scoped_to_source(session, planner, pool, guest_key):
    first = mirror(session, pool, ref="", guest_name="Same Name", identity_mode="guest")
    twin = mirror(session, pool, ref="", guest_name="Same Name", identity_mode="guest")
    result = upload(
        planner,
        [
            contact("Same Name", first_name="Same", last_name="Name"),
            contact(getattr(first, guest_key)),
        ],
    )
    assert (result["created"], result["skipped"]) == (1, 1)
    board = candidates(planner)
    assert board[first.id]["phone_number"] == "0491570006"
    assert board[twin.id]["phone_number"] is None
    assert upload(planner, [contact(first.remote_id, location="Darwin")], "darwin")["skipped"] == 1


def test_guest_aliases_revoked_and_disabled_guests_do_not_import(
    session, planner, pool, monkeypatch
):
    guest = mirror(session, pool, ref="", guest_name="Guest Name", identity_mode="guest")
    revoked = mirror(
        session,
        pool,
        ref="",
        guest_name="Revoked Guest",
        identity_mode="guest",
        access_active=False,
    )
    response = upload(planner, [contact(guest.id), contact(guest.remote_id), contact(revoked.id)])
    assert response["created"] == 0 and response["skipped"] == 3
    assert candidates(planner)[guest.id]["phone_number"] is None
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", False)
    assert upload(planner, [contact(guest.remote_id)])["skipped"] == 1
    assert guest.id not in candidates(planner)


def test_refresh_retains_contacts_and_import_does_not_change_eligibility(session, planner):
    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        values = [item(1, "701", "T.P.")] if slug == "adelaide" else []
        return transport_for({**payload(values), "location": slug})(url, headers, timeout)

    def refresh():
        result = tour_eoi_sync.run_sync(session, fetch=fetch, trigger="SCHEDULED")
        assert result and result.status == "SUCCEEDED"

    refresh()
    before = candidates(planner)
    assert len(before) == 1
    assert upload(planner, [contact("701")])["created"] == 1
    refresh()
    after = candidates(planner)
    assert set(after) == set(before)
    assert next(iter(after.values()))["phone_number"] == "0491570006"


def test_contact_never_follows_a_reused_reference(session, planner, pool):
    eoi = mirror(session, pool)
    assert upload(planner, [contact()])["created"] == 1
    assert candidates(planner)[eoi.id]["phone_number"] == "0491570006"
    eoi.initials = "S.O."
    session.add(eoi)
    session.commit()
    entry = candidates(planner)[eoi.id]
    assert entry["phone_number"] is None and entry["display_name"] != "Test Person"
    assert (
        upload(planner, [contact(first_name="Second", last_name="Other", phone_number="")])[
            "updated"
        ]
        == 1
    )
    assert candidates(planner)[eoi.id]["phone_number"] is None


@pytest.mark.parametrize("source", ["perth", "unknown-centre"])
def test_other_host_or_unconfigured_source_is_rejected(session, planner, pool, source):
    matched = mirror(session, pool)
    response = planner.post(URL, json={"location": source, "rows": [contact(location=source)]})
    assert response.status_code == 422
    assert candidates(planner)[matched.id]["phone_number"] is None


@pytest.mark.parametrize("deny", ["centre-admin", "tour.manage", "tour_eoi.read"])
def test_contacts_are_only_readable_and_writable_by_planners(session, planner, pool, deny):
    mirror(session, pool)
    assert upload(planner, [contact()])["created"] == 1
    if deny == "centre-admin":
        planner.set_user(
            user_with(session, "coordinator@example.test", (Role.CENTRE_ADMIN, pool.id))
        )
    else:
        grant = session.exec(
            select(RolePermission).where(
                RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
                RolePermission.permission_id == permission_id(deny),
            )
        ).one()
        session.delete(grant)
        session.commit()
    for response in (
        planner.get(f"{BASE}/melbourne"),
        planner.post(URL, json={"location": "adelaide", "rows": [contact()]}),
        file_upload(planner, [["Restricted", "Person", "", "Adelaide", "120"]]),
    ):
        assert response.status_code == 403
        assert "0491570006" not in response.text


def test_real_cookie_without_csrf_cannot_import(client, session, pool):
    user = user_with(session, "csrf-planner@example.test", (Role.NATIONAL_ADMIN, None))
    password = "synthetic test passphrase 123"
    ensure_local_credential(session, user, password)
    session.commit()
    login = client.post(f"{API}/auth/login", json={"username": user.username, "password": password})
    assert login.status_code == 200
    assert client.post(URL, json={"location": "adelaide", "rows": [contact()]}).status_code == 401
    assert file_upload(client, [["Test", "Person", "", "Adelaide", "120"]]).status_code == 401


@pytest.mark.parametrize("size", [0, 5001])
def test_import_row_count_limits_are_enforced(planner, size):
    response = planner.post(URL, json={"location": "adelaide", "rows": [contact()] * size})
    assert response.status_code == 422
