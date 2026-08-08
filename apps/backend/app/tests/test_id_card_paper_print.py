"""Paper Print (PDF) — Plan 08 Package 2b-paper."""

from __future__ import annotations

import json
from io import BytesIO

import pytest
import pyzipper
from openpyxl import load_workbook
from PIL import Image
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import IdCard, IdCardBatch, IdCardStatus, IdCardTemplate
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.id_card_paper_pdf import (
    CARD_H,
    NAME_CELL_H,
    NAME_Y,
    PHOTO_H_MM,
    PHOTO_W_MM,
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
    session.add(
        IdCardTemplate(
            centre_id=centre.id,
            template_key="PERMANENT",
            version="v1",
            sos_label="SOS",
            return_address_label="If lost/found, please return to:",
            badgy_barcode_template="{token}",
            badgy_local_root=r"C:\SIMS-CardPrint",
            card_id_column="Text5",
            is_approved=True,
            is_active=True,
        )
    )
    session.commit()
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
            image_width=800,
            image_height=1000,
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
        ],
        return_address_lines=["Return:", "2 Boundary Road", "Carrum Downs VIC 3201"],
        sos_label="SOS",
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500
    assert PHOTO_H_MM == PHOTO_W_MM * 5 / 4
    assert NAME_Y + NAME_CELL_H < CARD_H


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

    reused_badgy = authz_client.post(
        f"{API}/badgy-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [with_photo.id, no_photo.id],
            "batch_id": rendered.headers["x-id-card-batch-id"],
        },
    )
    assert reused_badgy.status_code == 200, reused_badgy.text
    assert reused_badgy.headers["x-id-card-skipped-missing-photo"] == "1"

    cards = session.exec(select(IdCard).where(IdCard.sevadar_id == with_photo.id)).all()
    assert len(cards) == 1
    assert cards[0].status == IdCardStatus.DRAFT
    assert cards[0].active_key == with_photo.id

    batches = session.exec(select(IdCardBatch)).all()
    assert len(batches) == 2
    assert all(batch.output_checksum for batch in batches)
    assert all(batch.template_hash for batch in batches)
    assert all(batch.item_count == 1 for batch in batches)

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


def test_badgy_package_contains_template_rows_and_photos(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BADGY")
    template = session.exec(
        select(IdCardTemplate).where(IdCardTemplate.centre_id == centre.id)
    ).one()
    template.sos_label = "Configured SOS"
    template.return_address_label = "Return this card to:"
    template.badgy_barcode_template = "https://cards.example/qr/{token}"
    session.add(template)
    session.commit()
    user = _make_user(session, "badgy-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "=Badgy")

    response = authz_client.post(
        f"{API}/badgy-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id], "require_photo": True},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    assert response.headers["x-id-card-item-count"] == "1"
    batch_number = response.headers["x-id-card-batch-number"]

    password = response.headers["x-id-card-package-password"]
    assert password
    with pyzipper.AESZipFile(BytesIO(response.content)) as archive:
        archive.setpassword(password.encode("ascii"))
        names = archive.namelist()
        xlsx_name = next(name for name in names if name.endswith("/badgy-import.xlsx"))
        manifest_name = next(name for name in names if name.endswith("/manifest.json"))
        image_name = next(name for name in names if "/images/" in name)
        workbook = load_workbook(BytesIO(archive.read(xlsx_name)), data_only=True)
        row = list(workbook.active.iter_rows(values_only=True))
        manifest = json.loads(archive.read(manifest_name))

    assert row[0] == ("Text1", "Text2", "Image1", "Barcode1", "Text3", "Text5", "Text4")
    assert row[1][0] == "Configured SOS"
    assert row[1][1] == "Melbourne"
    assert row[1][2].startswith(r"C:\SIMS-CardPrint")
    assert f"{batch_number}-R01" in row[1][2]
    assert row[1][3].startswith("https://cards.example/qr/")
    assert row[1][4] == "'=Badgy Print"
    assert row[1][5] == "IDC-9001"
    assert row[1][6] == "Return this card to:\n2 Boundary Road\nCarrum Downs VIC 3201"
    assert image_name.endswith("_IDC-9001.jpg")
    assert manifest["batch_number"] == batch_number
    assert manifest["items"][0]["id_card_id"]
    assert manifest["items"][0]["photo_source"] == "PHOTO"


def test_template_versions_are_centre_scoped_and_configurable(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "TPL")
    user = _make_user(session, "template-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/templates",
        json={
            "centre_id": centre.id,
            "version": "v2",
            "sos_label": "Configured SOS",
            "return_address_label": "Return this card to:",
            "badgy_barcode_template": "https://cards.example/qr/{token}",
            "badgy_local_root": r"C:\SIMS-CardPrint",
            "card_id_column": "Text4",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["card_id_column"] == "Text4"
    assert response.json()["is_approved"] is False
    viewer = _make_user(session, "template-viewer")
    _assign(session, viewer, centre.id, Role.VIEWER)
    authz_client.set_user(viewer)
    denied = authz_client.post(f"{API}/templates/{response.json()['id']}/approve")
    assert denied.status_code == 403, denied.text
    authz_client.set_user(user)
    approved = authz_client.post(f"{API}/templates/{response.json()['id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["is_approved"] is True

    listed = authz_client.get(f"{API}/templates", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    assert {item["version"] for item in listed.json()} == {"v1", "v2"}


def test_paper_and_badgy_outputs_reuse_one_batch_snapshot(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DUAL")
    user = _make_user(session, "dual-output-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Dual")
    body = {"centre_id": centre.id, "sevadar_ids": [sevadar.id], "require_photo": True}

    paper = authz_client.post(f"{API}/paper-print", json=body)
    assert paper.status_code == 200, paper.text
    badgy = authz_client.post(
        f"{API}/badgy-print",
        json={**body, "batch_id": paper.headers["x-id-card-batch-id"]},
    )
    assert badgy.status_code == 200, badgy.text
    assert len(session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).all()) == 1
    assert len(session.exec(select(IdCardBatch)).all()) == 2


def test_reuse_rejects_changed_source_print_data(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SNAP")
    user = _make_user(session, "snapshot-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Before")

    paper = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )
    assert paper.status_code == 200, paper.text
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.first_name = "After"
    session.add(sangat)
    session.commit()

    reused = authz_client.post(
        f"{API}/badgy-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "batch_id": paper.headers["x-id-card-batch-id"],
        },
    )
    assert reused.status_code == 409, reused.text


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
