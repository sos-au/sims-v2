"""Paper Print (PDF) — Plan 08 Package 2b-paper."""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import IdCard, IdCardBatch, IdCardStatus
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.id_card_paper_pdf import (
    PaperCardRenderInput,
    generate_paper_print_pdf_bytes,
)
from app.storage import get_storage

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(
        name="Melbourne",
        code=code,
        state="VIC",
        street_address="2 Boundary Road",
        suburb="Carrum Downs",
        postcode="3201",
    )
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "paper-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _jpeg_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (800, 1000), color=(40, 80, 120)).save(buf, format="JPEG")
    return buf.getvalue()


def _make_sevadar_with_photo(
    session: Session, centre_id: str, first_name: str, *, with_photo: bool = True
) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first_name, last_name="Print")
    session.add(sangat)
    session.flush()
    if with_photo:
        raw = _jpeg_bytes()
        storage = get_storage()
        key = f"test/{sangat.id}/photo.jpg"
        storage.save(key, raw, "image/jpeg")
        photo = File(
            entity_type="sangat",
            entity_id=sangat.id,
            document_type="photo",
            storage_key=key,
            original_filename="photo.jpg",
            content_type="image/jpeg",
            size_bytes=len(raw),
            checksum="abc",
            variant="master",
        )
        session.add(photo)
        session.flush()
        sangat.photo_file_id = photo.id
        session.add(sangat)
    sd = Sevadar(sangat_id=sangat.id, status=SevdarStatus.ACTIVE, legacy_sevadar_id=9001)
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_paper_pdf_layout_bytes() -> None:
    pdf = generate_paper_print_pdf_bytes(
        [
            PaperCardRenderInput(
                card_code="IDC-1",
                sevadar_name="Test Person",
                centre_name="Melbourne",
                qr_token="opaque-token-example",
                photo_bytes=_jpeg_bytes(),
            )
        ]
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500


def test_print_candidates_and_paper_print(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    with_photo = _make_sevadar_with_photo(session, centre.id, "Ready")
    no_photo = _make_sevadar_with_photo(session, centre.id, "NoPhoto", with_photo=False)

    candidates = authz_client.get(
        f"{API}/print-candidates",
        params={"centre_id": centre.id},
    )
    assert candidates.status_code == 200, candidates.text
    body = candidates.json()
    ids = {c["sevadar_id"] for c in body["items"]}
    assert with_photo.id in ids
    assert no_photo.id in ids

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [with_photo.id, no_photo.id],
            "require_photo": True,
        },
    )
    assert rendered.status_code == 200, rendered.text
    assert rendered.headers["content-type"].startswith("application/pdf")
    assert rendered.content.startswith(b"%PDF")
    assert rendered.headers.get("x-id-card-item-count") == "1"
    assert rendered.headers.get("x-id-card-skipped-missing-photo") == "1"

    cards = session.exec(select(IdCard).where(IdCard.sevadar_id == with_photo.id)).all()
    assert len(cards) == 1
    assert cards[0].status == IdCardStatus.DRAFT
    assert cards[0].active_key == with_photo.id

    batches = session.exec(select(IdCardBatch)).all()
    assert len(batches) == 1
    assert batches[0].output_checksum
    assert batches[0].item_count == 1

    # Live card removes sevadar from candidates / blocks reprint.
    again = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [with_photo.id]},
    )
    assert again.status_code == 409, again.text

    listed = authz_client.get(
        f"{API}/print-candidates",
        params={"centre_id": centre.id},
    )
    remaining = {c["sevadar_id"] for c in listed.json()["items"]}
    assert with_photo.id not in remaining
    assert no_photo.id in remaining


def test_paper_print_cannot_bypass_photo_requirement(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    user = _make_user(session, "paper-photo-required")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    no_photo = _make_sevadar_with_photo(session, centre.id, "NoPhoto", with_photo=False)

    response = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [no_photo.id], "require_photo": False},
    )
    assert response.status_code == 422, response.text


def test_centre_scoped_write_permission_cannot_cross_centres(
    authz_client, session: Session
) -> None:
    assigned = _make_centre(session, "PERM")
    other = _make_centre(session, "OTHER")
    user = _make_user(session, "paper-scope")
    _assign(session, user, assigned.id, Role.NATIONAL_VIEWER)
    _assign(session, user, assigned.id, Role.CENTRE_ADMIN)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": other.id, "sevadar_ids": ["not-in-scope"]},
    )
    assert response.status_code == 403, response.text
