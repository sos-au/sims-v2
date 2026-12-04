"""Smoke tests for route-level authorization (Phase B).

One 403 (deny) per route group + happy paths, plus per-row centre isolation.
The permission gate runs before the handler, so deny tests are independent of
the (MySQL-flavoured) handler bodies; happy-path assertions use endpoints whose
read path is SQLite-safe with empty data.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from app import fixtures
from app.api.routes.rotation import _feedback_roster_indexes
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.file import File
from app.models.role_enum import Role
from app.models.rotation import (
    ProposalAction,
    RotationCycle,
    RotationLeadFeedback,
    RotationProposal,
)
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.seva_area import EventType, SevaArea
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.feedback_sheet import build_feedback_workbook, parse_feedback_workbook
from app.services.files import soft_delete_file

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

# Representative protected GET per router group → all require *some* permission.
GROUP_ENDPOINTS = [
    f"{API}/centres",
    f"{API}/sangat",
    f"{API}/families",
    f"{API}/sevadars",
    f"{API}/seva-areas",
    f"{API}/events",
    f"{API}/waitlist",
    f"{API}/rotation/cycles",
    f"{API}/users",
]


# Tour EOI endpoints are scoped to the configured EOI centre (MEL by default),
# so they are checked separately: without that centre a national admin gets 404.
TOUR_EOI_ENDPOINTS = [
    ("get", f"{API}/tour-eoi/sevadars"),
    ("get", f"{API}/tour-eoi/coverage"),
    ("get", f"{API}/tour-eoi/status"),
    ("post", f"{API}/tour-eoi/sync"),
]


def _make_user(session: Session, email: str = "u@sims.org.au") -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str, name: str) -> Centre:
    centre = Centre(name=name, code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_sangat(
    session: Session,
    centre_id: str,
    first_name: str = "Test",
    *,
    with_sevadar: bool = False,
) -> Sangat:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    if with_sevadar:
        session.add(Sevadar(sangat_id=sangat.id))
        session.commit()
    return sangat


def _make_rotation_cycle(session: Session, centre_id: str, suffix: str) -> RotationCycle:
    event_type = EventType(code=f"ROT-{suffix}", name=f"Rotation {suffix}")
    category = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=event_type.id,
        name=f"Rotation category {suffix}",
        code=f"ROT.AUTH.CATEGORY.{suffix}",
        depth=0,
    )
    cycle = RotationCycle(
        centre_id=centre_id,
        category_area_id=category.id,
        name=f"Rotation auth test {suffix}",
        cycle_year=2026,
    )
    session.add(event_type)
    session.add(category)
    session.add(cycle)
    session.commit()
    session.refresh(cycle)
    return cycle


# ---------------------------------------------------------------------------
# Deny: an unscoped user (the Phase C signup default: VIEWER @ NULL) gets 403
# everywhere — the "pending role assignment" state.
# ---------------------------------------------------------------------------


def test_unscoped_user_is_denied_every_group(authz_client, session):
    user = _make_user(session, "nobody@sims.org.au")
    _assign(session, user, Role.VIEWER, centre_id=None)  # no scope → no permissions
    authz_client.set_user(user)
    for url in GROUP_ENDPOINTS:
        resp = authz_client.get(url)
        assert resp.status_code == 403, f"{url} should be 403, got {resp.status_code}"


def test_unscoped_user_is_denied_tour_eoi(authz_client, session):
    _make_centre(session, "MEL", "Melbourne")
    user = _make_user(session, "eoi-nobody@sims.org.au")
    _assign(session, user, Role.VIEWER, centre_id=None)
    authz_client.set_user(user)
    for method, url in TOUR_EOI_ENDPOINTS:
        resp = getattr(authz_client, method)(url)
        assert resp.status_code == 403, f"{method} {url} should be 403, got {resp.status_code}"


def test_national_admin_reads_tour_eoi(authz_client, session):
    _make_centre(session, "MEL", "Melbourne")
    # Tour EOI endpoints resolve the Sydney centre by code.
    _make_centre(session, "SYD", "Sydney")
    user = _make_user(session, "eoi-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)
    for method, url in TOUR_EOI_ENDPOINTS:
        if method == "get":
            resp = authz_client.get(url)
            assert resp.status_code == 200, f"{url} -> {resp.status_code}: {resp.text[:200]}"


# ---------------------------------------------------------------------------
# Allow: a national admin reads every group (200, not 403).
# ---------------------------------------------------------------------------


def test_language_catalog_exposes_canonical_codes(authz_client, session):
    fixtures.seed_reference_data(session)
    user = _make_user(session, "language-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/sevadars/language-catalog")

    assert response.status_code == 200
    rows = response.json()
    expected_codes = {
        row["code"]
        for row in fixtures._read_fixture(fixtures.FIXTURE_ROOT / "reference" / "languages.json")[
            "languages"
        ]
    }
    assert len(rows) == 43
    assert rows == sorted(rows, key=lambda row: row["name"])
    assert {row["code"] for row in rows} == expected_codes
    assert all(set(row) == {"id", "code", "name"} for row in rows)


def test_national_admin_reads_every_group(authz_client, session):
    user = _make_user(session, "admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)
    for url in GROUP_ENDPOINTS:
        resp = authz_client.get(url)
        assert resp.status_code == 200, f"{url} -> {resp.status_code}: {resp.text[:200]}"


# ---------------------------------------------------------------------------
# Write permission: a read-only viewer cannot create.
# ---------------------------------------------------------------------------


def test_viewer_cannot_write_but_admin_can(authz_client, session):
    centre = _make_centre(session, "C1", "Centre One")
    viewer = _make_user(session, "viewer@sims.org.au")
    _assign(session, viewer, Role.NATIONAL_VIEWER, centre_id=None)  # all .read, no write
    authz_client.set_user(viewer)

    # centre.read works...
    assert authz_client.get(f"{API}/centres/{centre.id}").status_code == 200
    # ...but centre.write is denied.
    resp = authz_client.post(
        f"{API}/centres",
        json={
            "name": "New",
            "hierarchy_role": "PARENT",
            "catalogue_source_centre_id": centre.id,
        },
    )
    assert resp.status_code == 403

    admin = _make_user(session, "natadmin@sims.org.au")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(admin)
    resp = authz_client.post(
        f"{API}/centres",
        json={
            "name": "New",
            "hierarchy_role": "PARENT",
            "catalogue_source_centre_id": centre.id,
        },
    )
    assert resp.status_code == 201, resp.text


# ---------------------------------------------------------------------------
# Per-row centre isolation: a CENTRE_ADMIN of X cannot touch centre Y.
# ---------------------------------------------------------------------------


def test_centre_admin_isolated_to_own_centre(authz_client, session):
    centre_x = _make_centre(session, "CX", "Centre X")
    centre_y = _make_centre(session, "CY", "Centre Y")
    user = _make_user(session, "cadmin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    assert authz_client.get(f"{API}/centres/{centre_x.id}").status_code == 200
    assert authz_client.get(f"{API}/centres/{centre_y.id}").status_code == 403


def test_centre_list_is_scoped(authz_client, session):
    centre_x = _make_centre(session, "SX", "Scoped X")
    _make_centre(session, "SY", "Scoped Y")
    user = _make_user(session, "scoped@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    resp = authz_client.get(f"{API}/centres")
    assert resp.status_code == 200
    ids = {c["id"] for c in resp.json()}
    assert ids == {centre_x.id}  # centre Y is filtered out


def test_coordinator_centre_list_is_scoped(authz_client, session):
    centre_x = _make_centre(session, "COORD-X", "Coordinator X")
    _make_centre(session, "COORD-Y", "Coordinator Y")
    user = _make_user(session, "coord-centres@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre_id=centre_x.id)
    authz_client.set_user(user)

    resp = authz_client.get(f"{API}/centres")
    assert resp.status_code == 200
    assert {centre["id"] for centre in resp.json()} == {centre_x.id}


# ---------------------------------------------------------------------------
# The user picker accepts the OR-of-permissions gate (coordinator can load it
# via waitlist.write even without user.read).
# ---------------------------------------------------------------------------


def test_user_picker_allows_coordinator(authz_client, session):
    centre = _make_centre(session, "CP", "Picker Centre")
    coordinator = _make_user(session, "coord@sims.org.au")
    _assign(session, coordinator, Role.COORDINATOR, centre_id=centre.id)
    authz_client.set_user(coordinator)
    assert authz_client.get(f"{API}/users").status_code == 200


def _file_read_rows(session, file_id):
    return session.exec(
        select(AuditLog).where(AuditLog.action == "file.read", AuditLog.entity_id == file_id)
    ).all()


def test_file_access_requires_authentication(client, session):
    centre = _make_centre(session, "FC", "File Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    file_row = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/photo.jpg",
        content_type="image/jpeg",
    )
    session.add(file_row)
    session.commit()

    assert client.get(f"{API}/files/{file_row.id}").status_code == 401


def test_centre_admin_cannot_read_file_from_other_centre(authz_client, session):
    centre_x = _make_centre(session, "FX", "File Centre X")
    centre_y = _make_centre(session, "FY", "File Centre Y")
    sangat_y = _make_sangat(session, centre_y.id, with_sevadar=True)
    sevadar_y = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat_y.id)).one()
    file_row = File(
        entity_type="sevadar",
        entity_id=sevadar_y.id,
        document_type="profile_photo",
        storage_key="sangat/photo.jpg",
        content_type="image/jpeg",
    )
    session.add(file_row)
    session.commit()
    sevadar_y.photo_file_id = file_row.id
    session.add(sevadar_y)
    user = _make_user(session, "file-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    session.commit()
    authz_client.set_user(user)

    assert authz_client.get(f"{API}/files/{file_row.id}").status_code == 403
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.action == "file.read.denied", AuditLog.entity_id == file_row.id
            )
        ).first()
        is not None
    )


def test_centre_admin_can_read_file_from_own_centre(authz_client, session, monkeypatch):
    centre = _make_centre(session, "FO", "File Centre Own")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    file_row = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/photo.jpg",
        content_type="image/jpeg",
    )
    session.add(file_row)
    session.commit()
    sevadar.photo_file_id = file_row.id
    session.add(sevadar)
    user = _make_user(session, "file-owner@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    session.commit()
    authz_client.set_user(user)
    monkeypatch.setattr(
        "app.api.routes.files.open_file",
        lambda _: (io.BytesIO(b"photo"), "image/jpeg"),
    )

    response = authz_client.get(f"{API}/files/{file_row.id}")

    assert response.status_code == 200
    assert response.content == b"photo"
    assert response.headers["content-type"] == "image/jpeg"
    assert authz_client.get(f"{API}/files/{file_row.id}").status_code == 200
    assert _file_read_rows(session, file_row.id) == []

    def fail_open(_: File):
        raise FileNotFoundError("test storage failure")

    monkeypatch.setattr("app.api.routes.files.open_file", fail_open)
    with pytest.raises(FileNotFoundError):
        authz_client.get(f"{API}/files/{file_row.id}")
    failed_audit = session.exec(
        select(AuditLog).where(
            AuditLog.action == "file.read.failed", AuditLog.entity_id == file_row.id
        )
    ).first()
    assert failed_audit is not None
    assert failed_audit.new_value == "failed"


def test_centre_admin_can_read_current_photo_derivative(authz_client, session, monkeypatch):
    centre = _make_centre(session, "FD", "File Derivative Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    master = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/master.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    session.add(master)
    session.commit()
    derivative = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo_thumbnail",
        storage_key="sangat/thumbnail.jpg",
        content_type="image/jpeg",
        variant="thumbnail",
        source_file_id=master.id,
        image_width=160,
        image_height=200,
    )
    session.add(derivative)
    sevadar.photo_file_id = master.id
    session.add(sevadar)
    user = _make_user(session, "file-derivative@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    session.commit()
    authz_client.set_user(user)
    monkeypatch.setattr(
        "app.api.routes.files.open_file",
        lambda _: (io.BytesIO(b"thumbnail"), "image/jpeg"),
    )

    response = authz_client.get(f"{API}/files/{derivative.id}")

    assert response.status_code == 200
    assert response.content == b"thumbnail"
    assert _file_read_rows(session, derivative.id) == []
    assert _file_read_rows(session, master.id) == []

    replacement = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/replacement.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    session.add(replacement)
    sevadar.photo_file_id = replacement.id
    session.add(sevadar)
    session.commit()
    assert authz_client.get(f"{API}/files/{derivative.id}").status_code == 404

    soft_delete_file(session, master.id, user.id)
    assert authz_client.get(f"{API}/files/{derivative.id}").status_code == 404


def test_centre_admin_can_read_requested_photo_variant(
    authz_client,
    session,
    monkeypatch,
):
    centre = _make_centre(session, "FV", "File Variant Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    master = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/master.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    session.add(master)
    session.commit()
    derivative = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo_profile",
        storage_key="sangat/profile.jpg",
        content_type="image/jpeg",
        variant="profile",
        source_file_id=master.id,
        image_width=400,
        image_height=500,
    )
    session.add(derivative)
    sevadar.photo_file_id = master.id
    session.add(sevadar)
    user = _make_user(session, "file-variant@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    authz_client.set_user(user)
    seen: list[str] = []

    def open_file(file: File):
        seen.append(file.id)
        return io.BytesIO(b"profile" if file.id == derivative.id else b"master"), "image/jpeg"

    monkeypatch.setattr("app.api.routes.files.open_file", open_file)

    response = authz_client.get(f"{API}/files/{master.id}?variant=profile")

    assert response.status_code == 200
    assert response.content == b"profile"
    assert seen == [derivative.id]
    assert _file_read_rows(session, derivative.id) == []
    assert _file_read_rows(session, master.id) == []

    derivative.deleted_at = utc_now()
    session.add(derivative)
    session.commit()
    fallback = authz_client.get(f"{API}/files/{master.id}?variant=profile")

    assert fallback.status_code == 200
    assert fallback.content == b"master"
    assert seen == [derivative.id, master.id]


def test_centre_admin_cannot_assign_family_across_centres(authz_client, session):
    centre_x = _make_centre(session, "AX", "Assignment Centre X")
    centre_y = _make_centre(session, "AY", "Assignment Centre Y")
    sangat_y = _make_sangat(session, centre_y.id)
    user = _make_user(session, "family-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat/{sangat_y.id}/family",
        json={"suburb": "Carlton"},
    )

    assert response.status_code == 403


def test_centre_admin_cannot_assign_foreign_family(authz_client, session):
    centre_x = _make_centre(session, "BX", "Branch Family Centre X")
    centre_y = _make_centre(session, "BY", "Branch Family Centre Y")
    sangat_x = _make_sangat(session, centre_x.id)
    family_y = Family(centre_id=centre_y.id)
    session.add(family_y)
    session.commit()
    user = _make_user(session, "branch-family-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat/{sangat_x.id}/family", json={"family_id": family_y.id}
    )

    assert response.status_code == 403


def test_national_admin_cannot_link_family_across_centres(authz_client, session):
    centre_x = _make_centre(session, "NX", "National Family Centre X")
    centre_y = _make_centre(session, "NY", "National Family Centre Y")
    sangat_x = _make_sangat(session, centre_x.id)
    family_y = Family(centre_id=centre_y.id)
    session.add(family_y)
    session.commit()
    user = _make_user(session, "national-family-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat/{sangat_x.id}/family", json={"family_id": family_y.id}
    )

    assert response.status_code == 409
    assert (
        session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat_x.id)).first()
        is None
    )


def test_rotation_proposal_rejects_sangat_from_other_centre(authz_client, session):
    centre_x = _make_centre(session, "RX", "Rotation Centre X")
    centre_y = _make_centre(session, "RY", "Rotation Centre Y")
    sangat_y = _make_sangat(session, centre_y.id)
    cycle = _make_rotation_cycle(session, centre_x.id, "AUTH")
    user = _make_user(session, "rotation-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/rotation/cycles/{cycle.id}/proposals",
        json={"sangat_id": sangat_y.id},
    )

    assert response.status_code == 409


def test_feedback_roster_keeps_legacy_uuid_prefix_matching() -> None:
    row = SimpleNamespace(
        mid="0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21",
        human_ref="SVD-MEL-000001",
        simsv1_sevadar_id=None,
    )

    by_reference, by_prefix = _feedback_roster_indexes([row])

    assert by_reference["svd-mel-000001"] is row
    assert by_prefix["0198d9f7"] is row


def test_feedback_sheet_round_trip_preserves_public_identifier() -> None:
    workbook = build_feedback_workbook(
        [
            {
                "title": None,
                "first_name": "Asha",
                "last_name": "Singh",
                "sevadar_id": "SVD-MEL-000001",
            }
        ],
        "Satsang",
    )

    parsed = parse_feedback_workbook(workbook.getvalue())

    assert parsed[0]["row_number"] == "1"
    assert parsed[0]["sid"] == "SVD-MEL-000001"


def test_rotation_proposal_board_returns_typed_response(authz_client, session):
    centre = _make_centre(session, "BOARD", "Board Centre")
    cycle = _make_rotation_cycle(session, centre.id, "BOARD")
    sangat = _make_sangat(session, centre.id, "Board Sangat")
    session.add(
        RotationProposal(
            rotation_cycle_id=cycle.id,
            sangat_id=sangat.id,
            action=ProposalAction.KEEP,
        )
    )
    session.commit()

    user = _make_user(session, "board-rotation-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/rotation/cycles/{cycle.id}/proposals")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["id"]
    assert payload[0]["action"] == "KEEP"
    assert payload[0]["feedback"] is None


def test_rotation_proposal_accepts_active_sangat_in_same_centre(authz_client, session):
    centre = _make_centre(session, "RC", "Rotation Centre")
    sangat = _make_sangat(session, centre.id)
    cycle = _make_rotation_cycle(session, centre.id, "VALID")
    user = _make_user(session, "valid-rotation-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/rotation/cycles/{cycle.id}/proposals",
        json={"sangat_id": sangat.id},
    )

    assert response.status_code == 201
    assert response.json()["sangat_id"] == sangat.id


def test_centre_admin_cannot_add_other_centre_rotation_sangat(authz_client, session):
    centre_x = _make_centre(session, "SX", "Scoped Rotation Centre X")
    centre_y = _make_centre(session, "SY", "Scoped Rotation Centre Y")
    sangat_y = _make_sangat(session, centre_y.id)
    cycle = _make_rotation_cycle(session, centre_x.id, "SCOPED")
    user = _make_user(session, "scoped-rotation-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/rotation/cycles/{cycle.id}/proposals",
        json={"sangat_id": sangat_y.id},
    )

    assert response.status_code == 403


def test_rotation_proposal_rejects_inactive_sangat(authz_client, session):
    centre = _make_centre(session, "IA", "Inactive Rotation Centre")
    sangat = _make_sangat(session, centre.id)
    sangat.status = SangatStatus.INACTIVE
    session.add(sangat)
    cycle = _make_rotation_cycle(session, centre.id, "INACTIVE")
    session.commit()
    user = _make_user(session, "inactive-rotation-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/rotation/cycles/{cycle.id}/proposals",
        json={"sangat_id": sangat.id},
    )

    assert response.status_code == 404


def test_rotation_cycle_delete_removes_proposals_and_feedback(authz_client, session):
    centre = _make_centre(session, "DEL", "Delete Rotation Centre")
    cycle = _make_rotation_cycle(session, centre.id, "DELETE")
    sangat = _make_sangat(session, centre.id, "Delete Me")
    user = _make_user(session, "rotation-delete-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    proposal = RotationProposal(
        rotation_cycle_id=cycle.id,
        sangat_id=sangat.id,
        action=ProposalAction.KEEP,
    )
    session.add(proposal)
    session.commit()
    session.refresh(proposal)
    session.add(
        RotationLeadFeedback(
            rotation_proposal_id=proposal.id,
            sangat_id=sangat.id,
            lead_id=user.id,
            seva_area_id=cycle.category_area_id,
            submitted_at=utc_now(),
        )
    )
    session.commit()
    cycle_id = cycle.id
    proposal_id = proposal.id
    authz_client.set_user(user)

    response = authz_client.delete(f"{API}/rotation/cycles/{cycle_id}")

    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": True}
    assert session.get(RotationCycle, cycle_id) is None
    assert session.get(RotationProposal, proposal_id) is None
    assert (
        session.exec(
            select(RotationLeadFeedback).where(
                RotationLeadFeedback.rotation_proposal_id == proposal_id
            )
        ).first()
        is None
    )


def test_centre_admin_document_read_still_writes_file_read_row(authz_client, session, monkeypatch):
    from app.models.sevadar_document import SevadarDocument, SevadarDocumentType

    centre = _make_centre(session, "FR", "File Row Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    doc_type = SevadarDocumentType(centre_id=centre.id, name="Police check", code="POLICE")
    session.add(doc_type)
    document = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="police",
        storage_key="sangat/police.pdf",
        content_type="application/pdf",
    )
    session.add(document)
    session.commit()
    session.add(
        SevadarDocument(sevadar_id=sevadar.id, document_type_id=doc_type.id, file_id=document.id)
    )
    user = _make_user(session, "file-doc@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    session.commit()
    authz_client.set_user(user)
    monkeypatch.setattr(
        "app.api.routes.files.open_file",
        lambda _: (io.BytesIO(b"doc"), "application/pdf"),
    )

    assert authz_client.get(f"{API}/files/{document.id}").status_code == 200

    rows = _file_read_rows(session, document.id)
    assert len(rows) == 1
    assert rows[0].new_value == "allowed"


def test_legacy_photo_variant_read_writes_no_file_read_row(authz_client, session, monkeypatch):
    centre = _make_centre(session, "FL", "File Legacy Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    master = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/master.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    session.add(master)
    session.commit()
    thumbnail = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo_thumbnail",
        storage_key="sangat/thumbnail.jpg",
        content_type="image/jpeg",
        variant="thumbnail",
        source_file_id=master.id,
    )
    session.add(thumbnail)
    sevadar.photo_file_id = master.id
    session.add(sevadar)
    user = _make_user(session, "file-legacy@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    session.commit()
    authz_client.set_user(user)
    monkeypatch.setattr(
        "app.api.routes.files.open_file",
        lambda _: (io.BytesIO(b"thumbnail"), "image/jpeg"),
    )

    assert authz_client.get(f"{API}/files/{thumbnail.id}").status_code == 200
    assert authz_client.get(f"{API}/files/{master.id}?variant=thumbnail").status_code == 200

    assert _file_read_rows(session, thumbnail.id) == []
    assert _file_read_rows(session, master.id) == []


@pytest.mark.parametrize("type_name", ["profile_photo", "profile_photo_thumbnail"])
def test_document_named_like_a_photo_still_writes_file_read_row(
    authz_client, session, monkeypatch, type_name
):
    from app.models.sevadar_document import SevadarDocument, SevadarDocumentType

    centre = _make_centre(session, "FN", "File Named Centre")
    sangat = _make_sangat(session, centre.id, with_sevadar=True)
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    doc_type = SevadarDocumentType(centre_id=centre.id, name=type_name, code="NAMED")
    session.add(doc_type)
    document = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type=type_name,
        storage_key="sangat/named.pdf",
        content_type="application/pdf",
    )
    session.add(document)
    session.commit()
    session.add(
        SevadarDocument(sevadar_id=sevadar.id, document_type_id=doc_type.id, file_id=document.id)
    )
    user = _make_user(session, "file-named@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    session.commit()
    authz_client.set_user(user)
    monkeypatch.setattr(
        "app.api.routes.files.open_file",
        lambda _: (io.BytesIO(b"doc"), "application/pdf"),
    )

    assert authz_client.get(f"{API}/files/{document.id}").status_code == 200

    assert len(_file_read_rows(session, document.id)) == 1
