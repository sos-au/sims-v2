"""Confirmed SIMS profiles enrich an eligible source response without moving anyone's work."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select as sa_select
from sqlmodel import select

from app.core.config import settings
from app.core.time import centre_today
from app.models.attendance import SevadarAttendance
from app.models.file import File
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import SevadarStatus
from app.models.tour_allocation import TourAllocation, TourAllocationContact
from app.models.tour_eoi import TourEoiSubmission
from app.services import tour_eoi_sync
from app.services.tour_allocation_candidates import candidates
from app.tests.test_tour_allocation_contact_import import BASE, contact, mirror, upload
from app.tests.tour_eoi_support import (
    configure,
    item,
    make_centre,
    make_sevadar,
    payload,
    transport_for,
    user_with,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def scene(authz_client, session, monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:MEL,darwin:PER"
    )
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    mel, home = make_centre(session), make_centre(session, "PER", "Perth")
    user = user_with(session, "link-planner@example.test", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(user)
    profile = make_sevadar(session, home, 120, "Test", "Person", status=SevadarStatus.ACTIVE)
    member = session.get(Sangat, profile.sangat_id)
    member.mobile = contact()["phone_number"]
    kind = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Master Tour")
    session.add_all([kind, member])
    session.flush()
    event = Event(name="Test Tour", centre_id=mel.id, event_type_id=kind.id)
    session.add(event)
    areas = [
        SevaArea(name=n, code=n, depth=1, parent_centre_id=mel.id, event_type_id=kind.id)
        for n in ("Kitchen", "Parking")
    ]
    session.add_all(areas)
    session.flush()
    demands = [SevaDemand(event_id=event.id, seva_area_id=a.id, required_count=5) for a in areas]
    session.add_all(demands)
    session.commit()
    return SimpleNamespace(
        mel=mel,
        home=home,
        actor=user.id,
        profile=profile,
        targets=[d.id for d in demands],
        url=f"{BASE}/melbourne/{event.id}/assignments",
    )


MATCHES = f"{BASE}/melbourne/contacts/matches"


def _preview(client, row):
    response = client.get(MATCHES, params={"location": row.location_slug})
    assert response.status_code == 200, response.text
    return next(r for r in response.json()["rows"] if r["submission_id"] == row.id)


def _confirm(client, row, scene):
    review = _preview(client, row)
    assert review["status"] == "ready", review
    response = client.post(
        MATCHES + "/confirm",
        json={
            "location": row.location_slug,
            "pairs": [
                {
                    "submission_id": row.id,
                    "sevadar_id": scene.profile.id,
                    "review_token": review["review_token"],
                }
            ],
        },
    )
    assert response.status_code == 200, response.text


def _sync(db, feed):
    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        body = payload(feed if slug == "adelaide" else []) | {"location": slug}
        return transport_for(body)(url, headers, timeout)

    assert tour_eoi_sync.run_sync(db, fetch=fetch, trigger="SCHEDULED").status == "SUCCEEDED"


@pytest.mark.parametrize("guest", [False, True])
def test_confirm_enriches_existing_and_new_placements_without_rewriting_history(
    session, authz_client, scene, guest
):
    row = mirror(
        session,
        scene.mel,
        **({"identity_mode": "guest", "guest_name": "Test Person", "ref": ""} if guest else {}),
    )
    key = row.remote_id if guest else row.external_reference_id
    upload(authz_client, [contact(key)])

    def add(target):
        return authz_client.post(scene.url, json={"submission_id": row.id, "target_id": target})

    assert add(scene.targets[0]).status_code == 204
    original = session.exec(select(TourAllocation)).one().model_dump()
    source_fields = sa_select(TourEoiSubmission.__table__).where(TourEoiSubmission.id == row.id)
    source_before = session.execute(source_fields).one()
    profile = scene.profile
    photo = File(
        entity_type="sevadar",
        entity_id=profile.id,
        document_type="profile_photo",
        content_type="image/jpeg",
        storage_key="test",
        size_bytes=17,
    )
    session.add(photo)
    session.flush()
    profile.photo_file_id = photo.id
    profile.birth_year = centre_today(session, scene.home.id).year - 36
    session.add_all(
        [
            profile,
            SevadarAttendance(
                sevadar_id=profile.id,
                centre_id=scene.home.id,
                business_day=centre_today(session, scene.home.id),
            ),
        ]
    )
    session.commit()
    _confirm(authz_client, row, scene)
    assert session.exec(select(TourAllocation)).one().model_dump() == original
    assert session.execute(source_fields).one() == source_before
    assert session.get(Sangat, profile.sangat_id).centre_id == scene.home.id
    board = authz_client.get(f"{BASE}/melbourne").json()
    (p,), (existing,) = board["candidates"], board["assignments"]
    assert (p["sevadar_id"], p["source_centre_name"], p["attendance_12m"]) == (
        profile.id,
        "Adelaide",
        1,
    )
    assert p["photo_url"] == existing["photo_url"] == f"/api/v1/files/{photo.id}?variant=thumbnail"
    assert existing["eligible"] and existing["sevadar_id"] == profile.id
    assert p["age"] == 36
    assert existing["attendance_12m"] == 1
    assert [p.submission_id for p in candidates(session, "melbourne", sevadar_id=profile.id)] == [
        row.id
    ]
    assert add(scene.targets[0]).status_code == 409
    assert add(scene.targets[1]).status_code == 204
    new = session.exec(
        select(TourAllocation).where(TourAllocation.target_id == scene.targets[1])
    ).one()
    assert new.person_pinned and new.sevadar_id == profile.id
    assert upload(authz_client, [contact(key)])["unchanged"] == 1
    assert upload(authz_client, [contact(key, last_name="Corrected")])["updated"] == 1
    board = authz_client.get(f"{BASE}/melbourne").json()
    assert board["candidates"][0]["sevadar_id"] is None
    assert board["candidates"][0]["age"] is None
    assert all(not p["eligible"] for p in board["assignments"])
    assert all(p["photo_url"] is None for p in board["assignments"])
    assert all(p["attendance_12m"] is None for p in board["assignments"])
    different = make_sevadar(
        session, scene.home, 700, "Test", "Corrected", status=SevadarStatus.ACTIVE
    )
    member = session.get(Sangat, different.sangat_id)
    member.mobile = contact()["phone_number"]
    session.add(member)
    session.commit()
    assert _preview(authz_client, row)["status"] == "conflict"


@pytest.mark.parametrize("withdrawal", ["revoked", "identity", "missing"])
def test_ordinary_refresh_retains_confirmation_but_restored_source_requires_fresh_review(
    session, authz_client, scene, withdrawal
):
    feed = [item(9, "120", "T.P.")]

    _sync(session, feed)
    row = session.exec(select(TourEoiSubmission)).one()
    upload(authz_client, [contact()])
    _confirm(authz_client, row, scene)
    feed[0].update(availability="partial", updated_at="2026-09-16T03:12:45.123456Z")
    _sync(session, feed)
    assert candidates(session, "melbourne")[0].sevadar_id == scene.profile.id
    original = feed.pop()
    if withdrawal != "missing":
        feed.append(
            original
            | ({"initials": "B.C."} if withdrawal == "identity" else {"access_active": False})
        )
    _sync(session, feed)
    feed[:] = [original]
    _sync(session, feed)
    assert candidates(session, "melbourne")[0].sevadar_id is None
    overlay = session.exec(select(TourAllocationContact)).one()
    assert (
        not overlay.identity_hash
        and not overlay.confirmed_host
        and not overlay.confirmed_sevadar_id
    )
    assert overlay.last_confirmed_person_hash


def test_deleted_contact_does_not_free_a_draft_which_predated_confirmation(
    session, authz_client, scene
):
    # The lightweight SQLite fixture omits the application's per-connection FK setup.
    session.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
    assert session.connection().exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    _sync(session, [item(9, "120", "T.P.")])
    original = session.exec(select(TourEoiSubmission)).one()
    upload(authz_client, [contact()])
    assert (
        authz_client.post(
            scene.url,
            json={
                "submission_id": original.id,
                "target_id": scene.targets[0],
            },
        ).status_code
        == 204
    )
    _confirm(authz_client, original, scene)
    saved = session.exec(select(TourAllocation)).one()
    draft_id = saved.id
    _sync(session, [item(10, "121", "T.P.")])
    assert not session.exec(select(TourAllocationContact)).all()
    saved = session.get(TourAllocation, draft_id)
    assert saved.observed_person_hash and saved.sevadar_id is None
    replacement = session.exec(select(TourEoiSubmission)).one()
    upload(authz_client, [contact("121")])
    assert _preview(authz_client, replacement)["status"] == "conflict"


def test_corrected_never_placed_contact_can_still_be_allocated_without_a_profile(
    session, authz_client, scene
):
    row = mirror(session, scene.mel)
    upload(authz_client, [contact()])
    _confirm(authz_client, row, scene)
    upload(authz_client, [contact(last_name="Changed")])
    assert (
        authz_client.post(
            scene.url,
            json={
                "submission_id": row.id,
                "target_id": scene.targets[0],
            },
        ).status_code
        == 204
    )
    saved = authz_client.get(f"{BASE}/melbourne").json()["assignments"][0]
    assert saved["eligible"] and saved["sevadar_id"] is None


def test_melbourne_retains_inactive_confirmed_profile_when_saving_and_editing_allocation(
    session, authz_client, scene
):
    row = mirror(session, scene.mel)
    upload(authz_client, [contact()])
    _confirm(authz_client, row, scene)
    scene.profile.status = SevadarStatus.BLOCKED
    session.add(scene.profile)
    session.commit()
    (candidate,) = candidates(session, "melbourne", submission_id=row.id)
    assert candidate.sevadar_id == scene.profile.id
    assert (
        authz_client.post(
            scene.url,
            json={
                "submission_id": row.id,
                "target_id": scene.targets[0],
            },
        ).status_code
        == 204
    )
    saved = session.exec(select(TourAllocation)).one()
    assert saved.sevadar_id == scene.profile.id
    update = {"target_id": scene.targets[1], "version": saved.version}
    edit = f"{scene.url}/{saved.id}"
    assert authz_client.put(edit, json=update).status_code == 204
    session.refresh(saved)
    assert (saved.target_id, saved.sevadar_id) == (scene.targets[1], scene.profile.id)
    session.refresh(scene.profile)
    assert scene.profile.status == SevadarStatus.BLOCKED

    scene.home.is_active = False
    session.add(scene.home)
    session.commit()
    assert not candidates(session, "melbourne", submission_id=row.id)
    assert authz_client.put(edit, json={**update, "version": saved.version}).status_code == 409


def test_existing_and_later_native_and_legacy_matches_cannot_make_a_second_applicant(
    session, authz_client, scene
):
    guest = mirror(session, scene.mel, ref="", identity_mode="guest", guest_name="Test Person")
    upload(authz_client, [contact(guest.id)])
    _confirm(authz_client, guest, scene)
    base = f"{BASE}/melbourne/guests"
    assert not authz_client.get(base).json()["items"]
    other = mirror(
        session, scene.home, source="darwin", ref="", identity_mode="guest", guest_name="Another"
    )
    review = authz_client.get(base).json()["items"][0]
    assert (
        authz_client.put(
            f"{base}/{other.id}/match",
            json={"revision": review["revision"], "sevadar_id": scene.profile.id},
        ).status_code
        == 409
    )
    native = mirror(
        session, scene.home, source="darwin", match_status="MATCHED", sevadar_id=scene.profile.id
    )
    for sid in (guest.id, native.id):
        assert not candidates(session, "melbourne", submission_id=sid)
        assert (
            authz_client.post(
                scene.url, json={"submission_id": sid, "target_id": scene.targets[0]}
            ).status_code
            == 409
        )
