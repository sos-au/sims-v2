"""Imported-contact review: exact evidence, destination isolation and explicit confirmation."""

import pytest
from sqlmodel import select

from app.core.config import settings
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id, role_id
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import SevadarStatus
from app.models.tour_allocation import TourAllocationContact
from app.models.user import RolePermission
from app.services.tour_allocation_candidates import candidates
from app.services.tour_contact_matches import full_phone
from app.tests.test_tour_allocation_contact_import import BASE, contact, mirror, upload
from app.tests.tour_eoi_support import configure, make_centre, make_sevadar, user_with

pytestmark = pytest.mark.unit
PREVIEW = f"{BASE}/melbourne/contacts/matches"


@pytest.fixture
def pool(session, monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "adelaide:MEL,melbourne:MEL,darwin:MEL,perth:PER"
    )
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    mel = make_centre(session)
    home = make_centre(session, "ADL", "Synthetic Home")
    make_centre(session, "PER", "Perth")
    return mel, home


@pytest.fixture
def planner(authz_client, session, pool):
    authz_client.set_user(user_with(session, "reviewer@example.test", (Role.NATIONAL_ADMIN, None)))
    return authz_client


def person(
    session,
    centre,
    *,
    first="Test",
    last="Person",
    mobile=None,
    alt="+61 491 570 006",
    status=SevadarStatus.ACTIVE,
    sangat_status=SangatStatus.ACTIVE,
):
    sev = make_sevadar(
        session, centre, None, first, last, status=status, sangat_status=sangat_status
    )
    sang = session.get(Sangat, sev.sangat_id)
    sang.mobile, sang.alt_phone = mobile, alt
    session.add(sang)
    session.commit()
    return sev


def rows(planner, slug="adelaide"):
    res = planner.get(PREVIEW, params={"location": slug})
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    return res.json()["rows"]


def pair(row):
    return {
        "submission_id": row["submission_id"],
        "sevadar_id": row["match"]["sevadar_id"],
        "review_token": row["review_token"],
    }


def confirm(planner, pairs, slug="adelaide"):
    return planner.post(f"{PREVIEW}/confirm", json={"location": slug, "pairs": pairs})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0491 570 006", "+61491570006"),
        ("491570006", "+61491570006"),
        ("+61 (0)491-570-006", "+61491570006"),
        ("0061491570006", "+61491570006"),
        ("(03) 5550 1234", "+61355501234"),
        ("+91 98765 43210", "+919876543210"),
        ("91 98765 43210", "+919876543210"),
        ("0011 91 98765 43210", "+919876543210"),
        ("9876543210", "+919876543210"),
        ("876543210", None),
        ("+91987654321", None),
        ("91570006", None),
        ("0411111111", None),
        ("1234", None),
        ("491570006 ext 7", None),
        ("+64 491 570 006", None),
    ],
)
def test_full_phone_keeps_country_and_rejects_fragments(raw, expected):
    assert full_phone(raw) == expected


def test_exact_cross_centre_is_a_proposal_until_reviewed(planner, session, pool):
    mel, adl = pool
    eoi = mirror(session, mel)
    sev = person(session, adl, first="  tEST ", last="PerSon  ", mobile="0491570006")
    upload(planner, [contact()])
    (result,) = rows(planner)
    assert result["status"] == "ready"
    assert result["match"]["sevadar_id"] == sev.id
    assert result["match"]["centre_name"] == adl.name
    assert result["phone_number"] == "••••0006"
    overlay = session.exec(select(TourAllocationContact)).one()
    assert not overlay.confirmed_sevadar_id and not eoi.sevadar_id
    assert confirm(planner, [pair(result)]).json() == {"confirmed": 1}
    session.refresh(overlay)
    session.refresh(eoi)
    assert overlay.confirmed_sevadar_id == sev.id and eoi.sevadar_id is None
    assert rows(planner)[0]["status"] == "linked"
    assert confirm(planner, [pair(result)]).status_code == 409
    audit = session.exec(
        select(AuditLog).where(AuditLog.action == "tour_allocation.contact_confirm")
    ).one()
    assert audit.entity_id == eoi.id
    assert "0491570006" not in audit.model_dump_json()
    assert "PerSon" not in audit.model_dump_json()


def test_interstate_card_only_references_survive_ranking_and_contact_confirmation(
    planner, session, pool
):
    mel, home = pool
    card = "120".zfill(32)
    other_card = "120".zfill(10)
    one = mirror(session, mel, ref=card, legacy_sevadar_id=None)
    other = mirror(session, mel, ref=other_card, legacy_sevadar_id=None)
    legacy = mirror(session, mel, ref="120")
    profile = person(session, home)
    upload(planner, [contact(card)])
    eligible = {p.submission_id for p in candidates(session, "melbourne")}
    assert eligible == {one.id, other.id, legacy.id}
    (review,) = rows(planner)
    assert review["status"] == "ready" and review["submission_id"] == one.id
    assert confirm(planner, [pair(review)]).json() == {"confirmed": 1}
    assert candidates(session, "melbourne", submission_id=one.id)[0].sevadar_id == profile.id
    mirror(session, mel, ref=other_card, legacy_sevadar_id=None, availability="no")
    assert {p.submission_id for p in candidates(session, "melbourne")} == {one.id, legacy.id}


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("empty_name", "incomplete"),
        ("short_phone", "incomplete"),
        ("absent", "no_match"),
        ("name_only", "possible"),
        ("phone_only", "possible"),
        ("two_centres", "ambiguous"),
        ("sangat", "sangat_only"),
        ("sangat_and_sevadar", "ambiguous"),
        ("inactive", "no_match"),
        ("cancelled", "no_match"),
        ("revoked", "absent"),
        ("uncertain", "conflict"),
        ("no", "conflict"),
    ],
)
def test_low_confidence_inactive_and_collisions_do_not_link(planner, session, pool, kind, status):
    mel, adl = pool
    eoi = mirror(
        session,
        mel,
        match_status="AMBIGUOUS" if kind == "uncertain" else "NOT_FOUND",
        availability="no" if kind == "no" else "yes",
    )
    changes = (
        {"first_name": ""}
        if kind == "empty_name"
        else {"phone_number": "0006"}
        if kind == "short_phone"
        else {}
    )
    upload(planner, [contact(**changes)])
    if kind in {"sangat", "sangat_and_sevadar"}:
        session.add(
            Sangat(centre_id=mel.id, first_name="Test", last_name="Person", mobile="0491570006")
        )
        session.commit()
    if kind == "revoked":
        eoi.access_active = False
        session.add(eoi)
        session.commit()
    if kind == "two_centres":
        person(session, mel)
    if kind not in {"absent", "sangat"}:
        person(
            session,
            adl,
            first="Another" if kind == "phone_only" else "Test",
            alt="0491570007" if kind == "name_only" else "+61491570006",
            status=SevadarStatus.CANCELLED if kind == "cancelled" else SevadarStatus.ACTIVE,
            sangat_status=SangatStatus.INACTIVE if kind == "inactive" else SangatStatus.ACTIVE,
        )
    result = rows(planner)
    if kind == "revoked":
        assert not result
    else:
        assert result[0]["status"] == status
        assert result[0]["match"] is None and result[0]["review_token"] is None


@pytest.mark.parametrize(
    "change",
    [
        "identity",
        "revoked",
        "phone",
        "collision",
        "permission",
        "wrong_source",
        "tamper",
        "unavailable",
    ],
)
def test_revalidation_is_atomic_and_does_not_leak(planner, session, pool, change):
    mel, home = pool
    one = mirror(session, mel)
    mirror(session, mel, ref="121")
    p = person(session, home)
    person(session, home, first="Other", mobile="+919876543210", alt=None)
    upload(planner, [contact(), contact("121", first_name="Other", phone_number="9876543210")])
    data = [pair(row) for row in rows(planner)]
    assert len(data) == 2
    if change == "identity":
        one.initials = "Reused"
        session.add(one)
    elif change == "revoked":
        one.access_active = False
        session.add(one)
    elif change == "unavailable":
        one.availability = "no"
        session.add(one)
    elif change == "phone":
        sang = session.get(Sangat, p.sangat_id)
        sang.alt_phone = "0491570088"
        session.add(sang)
    elif change == "tamper":
        data[-1]["review_token"] = "0" * 64
    elif change == "collision":
        mirror(session, mel, source="darwin", ref="600", sevadar_id=p.id, match_status="MATCHED")
    elif change == "permission":
        grant = session.exec(
            select(RolePermission).where(
                RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
                RolePermission.permission_id == permission_id("sevadar.read"),
            )
        ).one()
        session.delete(grant)
    session.commit()
    resp = confirm(planner, data, "darwin" if change == "wrong_source" else "adelaide")
    assert resp.status_code == 409, resp.text
    assert all(c.confirmed_sevadar_id is None for c in session.exec(select(TourAllocationContact)))
    if change == "permission":
        for row in rows(planner):
            assert row["match"] is None and row["status"] == "no_match"
    if change == "identity":
        assert one.id not in {r["submission_id"] for r in rows(planner)}


def test_duplicate_upload_and_same_person_in_another_host(planner, session, pool):
    mel, home = pool
    sev = person(session, home, mobile="+919876543210")
    mirror(session, mel)
    other = mirror(session, mel, ref="888", source="darwin")
    upload(planner, [contact()])
    upload(planner, [contact("888", location="darwin", phone_number="9876543210")], "darwin")
    assert rows(planner)[0]["status"] == rows(planner, "darwin")[0]["status"] == "conflict"
    other.access_active = False
    session.add(other)
    session.commit()
    perth = session.exec(select(Centre).where(Centre.code == "PER")).one()
    mirror(session, perth, source="perth", ref="900", sevadar_id=sev.id, match_status="MATCHED")
    (ready,) = rows(planner)
    assert ready["status"] == "ready"
    assert confirm(planner, [pair(ready), pair(ready)]).status_code == 409
    assert confirm(planner, [pair(ready)]).status_code == 200


def test_new_legacy_id_collision_after_preview_is_not_eligible(planner, session, pool):
    mel, home = pool
    mirror(session, mel)
    person(session, home)
    upload(planner, [contact()])
    (ready,) = rows(planner)
    # An as-yet-unsynced legacy ID is not proof this is the new profile.
    make_sevadar(session, home, 120, "Unrelated", "Person", status=SevadarStatus.ACTIVE)
    assert rows(planner)[0]["status"] == "conflict"
    assert confirm(planner, [pair(ready)]).status_code == 409


def test_host_local_unresolved_verified_eoi_cannot_gain_eligibility(planner, session, pool):
    mel, home = pool
    mirror(session, mel, source="melbourne")
    person(session, home)
    upload(planner, [contact(location="melbourne")], location="melbourne")
    (row,) = rows(planner, "melbourne")
    assert row["status"] == "conflict" and row["match"] is None


def test_permissions_and_configured_source_are_required(planner, session, pool):
    mel, _ = pool
    for slug in ("perth", "not-configured"):
        assert planner.get(PREVIEW, params={"location": slug}).status_code == 422
    planner.set_user(user_with(session, "denied@example.test", (Role.CENTRE_ADMIN, mel.id)))
    assert planner.get(PREVIEW, params={"location": "adelaide"}).status_code == 403
    assert (
        confirm(
            planner, [{"submission_id": "a", "sevadar_id": "b", "review_token": "0" * 64}]
        ).status_code
        == 403
    )
