"""Attendance routes check the split permission codes, one code per action."""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO

import pytest
from fastapi.routing import APIRoute
from PIL import Image
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.operational_placement import PlacementCreate
from app.models.role_enum import Role, permission_id
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.sevadar_document import SevadarDocument, SevadarDocumentType
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import operational_placement as placement_service
from app.services.files import ingest_document, set_sevadar_photo
from app.services.qr_credentials import issue_qr_credential

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _centre(session: Session, code: str = "GATE") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _admin_actor(session: Session) -> None:
    if session.get(User, "gate-actor") is not None:
        return
    session.add(User(id="gate-actor", username="gate-actor"))
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id="gate-actor", role_id=role.id, centre_id=None))
    session.commit()


def _sevadar(session: Session, centre_id: str) -> Sevadar:
    _admin_actor(session)
    sangat = Sangat(centre_id=centre_id, first_name="Gate", last_name="Test")
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _token(session: Session, sevadar: Sevadar, centre_id: str) -> str:
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre_id, actor_id="gate-actor"
    )
    session.commit()
    return issued.token


def _user_with(session: Session, name: str, centre_id: str, codes: set[str]) -> User:
    role = RoleModel(name=f"custom-{name}", label=name, owner_centre_id=centre_id)
    user = User(username=name, email=f"{name}@sims.org.au")
    session.add_all([role, user])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    session.refresh(user)
    return user


def _png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (800, 1000), (120, 40, 40)).save(out, format="JPEG")
    return out.getvalue()


def test_manual_only_can_record_but_not_qr_correct_or_import(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    token = _token(session, sevadar, centre.id)
    user = _user_with(session, "manual-only", centre.id, {"attendance.manual"})
    authz_client.set_user(user)

    recorded = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={})
    assert recorded.status_code == 201, recorded.text
    qr = authz_client.post(
        f"{API}/qr-credentials/check-in", json={"token": token, "centre_id": centre.id}
    )
    assert qr.status_code == 403
    correct = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{recorded.json()['id']}/correct",
        json={"reason": "typo"},
    )
    assert correct.status_code == 403
    batch = authz_client.post(
        f"{API}/attendance-intake/batches",
        data={"source_revision": "r1"},
        files={"file": ("a.csv", BytesIO(b"a,b\n"), "text/csv")},
    )
    assert batch.status_code == 403


def test_qr_only_can_preview_check_in_and_out(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    token = _token(session, sevadar, centre.id)
    user = _user_with(session, "qr-only", centre.id, {"attendance.qr"})
    authz_client.set_user(user)
    body = {"token": token, "centre_id": centre.id}

    assert authz_client.post(f"{API}/qr-credentials/preview", json=body).status_code == 200
    assert authz_client.post(f"{API}/qr-credentials/check-in", json=body).status_code == 201
    assert authz_client.post(f"{API}/qr-credentials/check-out", json=body).status_code == 200
    assert authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={}).status_code == 403
    assert authz_client.get(f"{API}/sevadars").status_code == 403


def _sevadar_pdf(session: Session, centre: Centre, sevadar: Sevadar):
    doc_type = SevadarDocumentType(centre_id=centre.id, name="Police check", code="POLICE")
    session.add(doc_type)
    session.commit()
    pdf = ingest_document(
        session,
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="police",
        raw=b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 10 10]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF",
        original_filename="p.pdf",
        created_by="gate-actor",
    )
    session.add(
        SevadarDocument(sevadar_id=sevadar.id, document_type_id=doc_type.id, file_id=pdf.id)
    )
    session.commit()
    return pdf


def _status(client, url: str) -> int:
    response = client.get(url)
    response.close()
    return response.status_code


def test_qr_only_gets_profile_photo_not_documents(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    photo = set_sevadar_photo(session, sevadar.id, _png(), "p.jpg", "gate-actor")
    pdf = _sevadar_pdf(session, centre, sevadar)
    user = _user_with(session, "qr-photo", centre.id, {"attendance.qr"})
    authz_client.set_user(user)

    assert _status(authz_client, f"{API}/files/{photo.id}?variant=profile") == 200
    assert _status(authz_client, f"{API}/files/{photo.id}") == 403
    assert _status(authz_client, f"{API}/files/{pdf.id}") == 403


def test_qr_only_gets_thumbnail_photo(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    photo = set_sevadar_photo(session, sevadar.id, _png(), "p.jpg", "gate-actor")
    authz_client.set_user(_user_with(session, "qr-thumb", centre.id, {"attendance.qr"}))

    assert _status(authz_client, f"{API}/files/{photo.id}?variant=thumbnail") == 200


def test_qr_only_cannot_get_document_with_profile_variant(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    pdf = _sevadar_pdf(session, centre, sevadar)
    authz_client.set_user(_user_with(session, "qr-doc", centre.id, {"attendance.qr"}))

    assert _status(authz_client, f"{API}/files/{pdf.id}?variant=profile") in {403, 404}


def test_qr_user_at_placement_centre_gets_photo(authz_client, session: Session):
    home = _centre(session, "PHOME")
    ops = _centre(session, "POPS")
    sevadar = _sevadar(session, home.id)
    photo = set_sevadar_photo(session, sevadar.id, _png(), "p.jpg", "gate-actor")
    placement_service.create_placement(
        session,
        sevadar_id=sevadar.id,
        body=PlacementCreate(centre_id=ops.id, reason="Cover"),
        actor_id="gate-actor",
    )
    session.commit()
    authz_client.set_user(_user_with(session, "qr-ops", ops.id, {"attendance.qr"}))

    assert _status(authz_client, f"{API}/files/{photo.id}?variant=profile") == 200
    assert _status(authz_client, f"{API}/files/{photo.id}") == 403


def test_qr_user_without_home_or_placement_access_gets_no_photo(authz_client, session: Session):
    home = _centre(session, "NHOME")
    other = _centre(session, "NOTHER")
    sevadar = _sevadar(session, home.id)
    photo = set_sevadar_photo(session, sevadar.id, _png(), "p.jpg", "gate-actor")
    authz_client.set_user(_user_with(session, "qr-other", other.id, {"attendance.qr"}))

    assert _status(authz_client, f"{API}/files/{photo.id}?variant=profile") == 403


def test_manual_checkout_requires_manual_at_row_centre(authz_client, session: Session):
    centre_a = _centre(session, "COA")
    centre_b = _centre(session, "COB")
    at_a = _sevadar(session, centre_a.id)
    at_b = _sevadar(session, centre_b.id)
    token_b = _token(session, at_b, centre_b.id)
    role_b = session.exec(select(RoleModel).where(RoleModel.name == Role.QR_CHECKIN.value)).one()
    user = _user_with(session, "split-centres", centre_a.id, {"attendance.manual"})
    session.add(UserCentreRole(user_id=user.id, role_id=role_b.id, centre_id=centre_b.id))
    session.commit()
    authz_client.set_user(user)
    body_b = {"token": token_b, "centre_id": centre_b.id}
    assert authz_client.post(f"{API}/qr-credentials/check-in", json=body_b).status_code == 201
    assert authz_client.post(f"{API}/sevadars/{at_a.id}/attendance", json={}).status_code == 201

    at_b_out = authz_client.post(
        f"{API}/sevadars/{at_b.id}/attendance/checkout?centre_id={centre_b.id}"
    )
    at_a_out = authz_client.post(
        f"{API}/sevadars/{at_a.id}/attendance/checkout?centre_id={centre_a.id}"
    )

    assert at_b_out.status_code == 403, at_b_out.text
    assert "Check out cannot be completed because" in at_b_out.json()["detail"]
    assert at_a_out.status_code == 200, at_a_out.text


def test_edit_only_can_correct(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    recorder = _user_with(session, "recorder", centre.id, {"attendance.manual"})
    authz_client.set_user(recorder)
    row = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={})
    assert row.status_code == 201, row.text
    editor = _user_with(session, "edit-only", centre.id, {"attendance.edit"})
    authz_client.set_user(editor)
    start = (utc_now() - timedelta(hours=2)).replace(tzinfo=None).isoformat()
    end = (utc_now() - timedelta(hours=1)).replace(tzinfo=None).isoformat()

    corrected = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{row.json()['id']}/correct",
        json={"reason": "typo", "start_time": start, "end_time": end},
    )
    assert corrected.status_code == 200, corrected.text
    assert authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={}).status_code == 403


def test_import_only_can_create_batch(authz_client, session: Session):
    centre = _centre(session)
    user = _user_with(session, "import-only", centre.id, {"attendance_import.upload"})
    authz_client.set_user(user)
    csv = (
        b"ID,first name,last name,phone number,checkin time\n"
        b"001,Alex,Sample,0491 570 006,01/01/2025 09:00\n"
    )

    batch = authz_client.post(
        f"{API}/attendance-intake/batches",
        data={"source_revision": "r1"},
        files={"file": ("a.csv", BytesIO(csv), "text/csv")},
    )
    assert batch.status_code in {200, 201}, batch.text


_SWEEP_ALLOWED = {
    ("POST", f"{API}/qr-credentials/preview"),
    ("POST", f"{API}/qr-credentials/resolve"),
    ("POST", f"{API}/qr-credentials/check-in"),
    ("POST", f"{API}/qr-credentials/check-out"),
    # A temporary card's code checks in like a QR code (owner, 23 Dec 2026).
    ("POST", f"{API}/temporary-subjects/resolve-bearer"),
    ("POST", f"{API}/temporary-subjects/{{subject_id}}/check-in"),
    ("GET", f"{API}/files/{{file_id}}"),
    ("GET", f"{API}/users/me"),
}
_SWEEP_REFUSED = {401, 403, 404, 405, 409, 422}

# These validate input before their in-handler permission check and were checked by hand.
GATED_IN_HANDLER = (
    ("POST", f"{API}/sangat/bulk/export"),
    ("POST", f"{API}/sevadars/bulk/export"),
    ("POST", f"{API}/sevadars/bulk/profile-export"),
    ("GET", f"{API}/sevadars/{{sevadar_id}}/profile/export"),
    ("POST", f"{API}/seva-demand"),
    ("GET", f"{API}/reports/certificates"),
    ("GET", f"{API}/reports/certificates/export"),
    ("POST", f"{API}/users/{{user_id}}/password"),
    ("PATCH", f"{API}/users/{{user_id}}/status"),
    ("PUT", f"{API}/users/{{user_id}}/roles/{{role_id}}/centres"),
    ("POST", f"{API}/identifiers/resolve"),
    ("POST", f"{API}/identifiers/search"),
    ("GET", f"{API}/id-cards/history"),
    ("GET", f"{API}/id-cards/{{card_id}}/qr-image"),
)


def _flatten_routes(routes, depth: int = 0) -> list:
    if depth > 8:
        raise AssertionError("Router nesting is deeper than expected")
    flat: list = []
    for route in routes:
        if hasattr(route, "effective_candidates"):
            flat.extend(_flatten_routes(route.effective_candidates(), depth + 1))
        else:
            flat.append(route)
    return flat


def _sweep_routes() -> list[tuple[str, APIRoute]]:
    from app.api.deps import _get_current_user
    from app.main import app

    found: list[tuple[str, APIRoute]] = []
    for route in _flatten_routes(app.routes):
        if not hasattr(route, "dependant"):
            continue
        if not _depends_on_user(route.dependant, _get_current_user):
            continue
        found.extend((method, route) for method in sorted(route.methods - {"HEAD", "OPTIONS"}))
    return found


def _depends_on_user(dependant, target) -> bool:
    if dependant.call is target:
        return True
    return any(_depends_on_user(sub, target) for sub in dependant.dependencies)


def test_qr_only_route_sweep(authz_client, session: Session):
    centre = _centre(session, "SWEEP")
    user = _admin_user_with_role(session, centre.id)
    authz_client.set_user(user)
    offenders: list[str] = []
    routes = _sweep_routes()
    assert len(routes) > 100, "Route sweep found too few routes"
    for method, route in routes:
        path = route.path
        if path.startswith(f"{API}/auth/") or (method, path) in _SWEEP_ALLOWED:
            continue
        url = _fill_path(path)
        response = authz_client.request(method, url, json={})
        response.close()
        if 200 <= response.status_code < 400:
            offenders.append(f"{method} {path} -> {response.status_code}")
        elif (
            response.status_code in {404, 405, 409, 422} and (method, path) not in GATED_IN_HANDLER
        ):
            offenders.append(f"{method} {path} -> {response.status_code} (not pinned)")
        elif response.status_code not in _SWEEP_REFUSED:
            offenders.append(f"{method} {path} -> {response.status_code} (unexpected)")
    assert not offenders, "QR-only user reached: " + "; ".join(offenders)


def _admin_user_with_role(session: Session, centre_id: str) -> User:
    user = User(username="sweep-qr", email="sweep-qr@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.QR_CHECKIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def _fill_path(path: str) -> str:
    import re

    return re.sub(r"\{[^}]+\}", lambda _m: new_uuid(), path)
