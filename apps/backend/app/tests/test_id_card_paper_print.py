"""Paper Print (PDF) — Plan 08 Package 2b-paper."""

from __future__ import annotations

import json
import zipfile
from io import BytesIO

import pytest
import pyzipper
import qrcode
from openpyxl import load_workbook
from PIL import Image, ImageDraw
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import (
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardStatus,
    IdCardTemplate,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import id_card_badgy
from app.services.qr_credentials import issue_qr_credential
from app.services.id_card_paper_pdf import (
    CARD_H,
    CARD_W,
    IMG_SIZE_MM,
    MARGIN_L,
    NAME_CELL_H,
    NAME_Y,
    PAGE_W,
    PHOTO_H_MM,
    PHOTO_NAME_GAP_MM,
    PHOTO_W_MM,
    PHOTO_Y,
    QR_BORDER,
    QR_ERROR_CORRECTION,
    PaperCardRenderInput,
    _generate_qr_image,
    _square_photo_bytes,
    generate_paper_print_pdf_bytes,
)
from app.services.id_card_paper_print import _decrypt_qr_token
from app.services.id_card_placeholders import PLACEHOLDER_FEMALE
from app.services.pdf_fonts import bundled_pdf_font_paths
from app.services.qr_payload import check_in_url
from app.storage import get_storage
from app.tests.export_assertions import assert_no_uuid_in_download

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


def _png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (450, 450), color="white").save(buf, format="PNG")
    return buf.getvalue()


def _make_sevadar_with_photo(
    session: Session, centre_id: str, first_name: str, *, with_photo: bool = True
) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first_name, last_name="Print")
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE, simsv1_sevadar_id=9001)
    session.add(sd)
    session.flush()
    if with_photo:
        raw = _jpeg_bytes()
        storage = get_storage()
        key = f"test/{sangat.id}/photo.jpg"
        storage.save(key, raw, "image/jpeg")
        photo = File(
            entity_type="sevadar",
            entity_id=sd.id,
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
        sd.photo_file_id = photo.id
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
                qr_payload=check_in_url("opaque-token-example"),
                photo_bytes=_jpeg_bytes(),
            )
        ],
        return_address_lines=["Return:", "2 Boundary Road", "Carrum Downs VIC 3201"],
        sos_label="SOS",
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500
    assert PHOTO_W_MM == PHOTO_H_MM == IMG_SIZE_MM
    assert MARGIN_L == pytest.approx((PAGE_W - CARD_W) / 2)
    assert NAME_Y >= PHOTO_Y + PHOTO_H_MM + PHOTO_NAME_GAP_MM
    assert NAME_Y + NAME_CELL_H < CARD_H
    with Image.open(BytesIO(_square_photo_bytes(_jpeg_bytes()))) as image:
        assert image.size == (800, 800)

    assert QR_ERROR_CORRECTION == qrcode.constants.ERROR_CORRECT_M
    assert QR_BORDER == 4


def test_paper_pdf_uses_bundled_liberation_sans() -> None:
    regular, bold, italic = bundled_pdf_font_paths()

    assert regular.name == "LiberationSans-Regular.ttf"
    assert bold.name == "LiberationSans-Bold.ttf"
    assert italic.name == "LiberationSans-Italic.ttf"


def test_paper_pdf_rejects_non_latin_text() -> None:
    with pytest.raises(ValueError, match="supports Latin characters only"):
        generate_paper_print_pdf_bytes(
            [
                PaperCardRenderInput(
                    card_code="IDC-1",
                    sevadar_name=chr(0x0905),
                    centre_name="Melbourne",
                    qr_payload=check_in_url("opaque-token-example"),
                    photo_bytes=_jpeg_bytes(),
                )
            ],
            return_address_lines=["Return:", "2 Boundary Road", "Carrum Downs VIC 3201"],
            sos_label="SOS",
        )


def test_qr_png_is_rgb_for_fpdf(tmp_path) -> None:
    path = tmp_path / "card-qr.png"

    _generate_qr_image(check_in_url("opaque-token-example"), path)

    with Image.open(path) as image:
        assert image.mode == "RGB"


def test_portrait_photo_is_contained_without_cropping() -> None:
    source = Image.new("RGB", (800, 1000), color="royalblue")
    ImageDraw.Draw(source).rectangle((0, 0, 799, 99), fill="red")
    raw = BytesIO()
    source.save(raw, format="JPEG")

    with Image.open(BytesIO(_square_photo_bytes(raw.getvalue()))) as image:
        assert image.size == (800, 800)
        top = image.getpixel((400, 2))
        bottom = image.getpixel((400, 797))
        assert isinstance(top, tuple)
        assert isinstance(bottom, tuple)
        assert top[0] > 150 and top[2] < 100
        assert bottom[2] > 120


def test_paper_pdf_encodes_canonical_check_in_url(monkeypatch) -> None:
    payloads: list[str] = []

    def capture_payload(payload: str, destination) -> None:
        payloads.append(payload)
        destination.write_bytes(_png_bytes())

    monkeypatch.setattr(
        "app.services.id_card_paper_pdf._generate_qr_image",
        capture_payload,
    )
    generate_paper_print_pdf_bytes(
        [
            PaperCardRenderInput(
                card_code="IDC-1",
                sevadar_name="Test Person",
                centre_name="Melbourne",
                qr_payload=check_in_url("opaque-token-example"),
                photo_bytes=_jpeg_bytes(),
            )
        ],
        return_address_lines=["Return:", "2 Boundary Road", "Carrum Downs VIC 3201"],
        sos_label="SOS",
    )
    assert payloads == [check_in_url("opaque-token-example")]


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
    assert rendered.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in rendered.headers
    assert_no_uuid_in_download(rendered)
    rendered_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == rendered.headers["x-id-card-batch-number"]
        )
    ).one()

    reused_badgy = authz_client.post(
        f"{API}/badgy-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [with_photo.id, no_photo.id],
            "batch_id": rendered_batch.id,
        },
    )
    assert reused_badgy.status_code == 200, reused_badgy.text
    assert reused_badgy.headers["x-id-card-skipped-missing-photo"] == "1"
    assert reused_badgy.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in reused_badgy.headers
    assert_no_uuid_in_download(reused_badgy)
    reused_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == reused_badgy.headers["x-id-card-batch-number"]
        )
    ).one()
    assert reused_batch.warning_count == 1

    cards = session.exec(select(IdCard).where(IdCard.sevadar_id == with_photo.id)).all()
    assert len(cards) == 1
    assert cards[0].status == IdCardStatus.READY
    assert cards[0].active_key == with_photo.id

    batches = session.exec(select(IdCardBatch)).all()
    assert len(batches) == 2
    assert all(batch.output_checksum for batch in batches)
    assert all(batch.template_hash for batch in batches)
    assert all(batch.item_count == 1 for batch in batches)

    history = authz_client.get(
        f"{API}/batches",
        params={"centre_id": centre.id},
    )
    assert history.status_code == 200, history.text
    rendered_history = next(item for item in history.json() if item["id"] == rendered_batch.id)
    assert rendered_history["selected_sevadar_ids"] == [with_photo.id, no_photo.id]

    # Completed output removes sevadar from candidates / blocks a new batch.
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

    session.add(
        IdCardTemplate(
            centre_id=centre.id,
            template_key="PERMANENT",
            version="v2",
            sos_label="Updated SOS",
            return_address_label="Return this card to:",
            badgy_barcode_template="{token}",
            badgy_local_root=r"C:\SIMS-CardPrint",
            card_id_column="Text5",
            is_approved=True,
            is_active=True,
        )
    )
    session.commit()
    regenerated = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [with_photo.id, no_photo.id],
            "batch_id": rendered_batch.id,
        },
    )
    assert regenerated.status_code == 200, regenerated.text
    assert regenerated.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in regenerated.headers
    regenerated_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == regenerated.headers["x-id-card-batch-number"]
        )
    ).one()
    assert regenerated_batch.template_version == "v2"


def test_paper_print_rejects_non_latin_text(authz_client, session: Session) -> None:
    centre = _make_centre(session, "LAT")
    user = _make_user(session, "latin-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, chr(0x0905))


    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 422
    assert rendered.json()["detail"] == "PDF output supports Latin characters only."


def test_ready_card_can_be_printed_once(authz_client, session: Session) -> None:
    centre = _make_centre(session, "READY")
    user = _make_user(session, "ready-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "ReadyCard")

    candidates = authz_client.get(f"{API}/print-candidates", params={"centre_id": centre.id})
    assert sevadar.id in {item["sevadar_id"] for item in candidates.json()["items"]}

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )
    assert rendered.status_code == 200, rendered.text
    again = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )
    assert again.status_code == 409, again.text


def test_print_rejects_active_card_without_qr_snapshot(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BOUND")
    user = _make_user(session, "bound-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "BoundCard")

    issued = authz_client.post(
        API,
        json={"sevadar_id": sevadar.id, "initial_status": "DRAFT"},
    )
    assert issued.status_code == 201, issued.text
    before = session.exec(
        select(QrCredential).where(QrCredential.sevadar_id == sevadar.id)
    ).all()

    existing_card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    assert existing_card.qr_credential_id == before[0].id
    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 409
    assert rendered.json()["detail"] == (
        "Active QR credential is bound to a card that has no printable QR snapshot."
    )
    after = session.exec(
        select(QrCredential).where(QrCredential.sevadar_id == sevadar.id)
    ).all()
    assert [(item.id, item.status) for item in after] == [
        (item.id, item.status) for item in before
    ]


def test_print_replaces_unbound_active_qr_credential(authz_client, session: Session) -> None:
    centre = _make_centre(session, "UNBOUND")
    user = _make_user(session, "unbound-credential-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "UnboundCredential")
    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id=user.id,
    )
    session.commit()

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 200, rendered.text
    session.refresh(issued.credential)
    assert issued.credential.status == QrCredentialStatus.REPLACED
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    assert card.qr_credential_id != issued.credential.id


def test_missing_photo_placeholder_requires_reason_and_is_not_profile_media(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "PLC")
    user = _make_user(session, "placeholder-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "NoPhoto", with_photo=False)
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.gender = GenderEnum.FEMALE
    session.add(sangat)
    session.commit()

    candidates = authz_client.get(f"{API}/print-candidates", params={"centre_id": centre.id})
    assert candidates.status_code == 200, candidates.text
    candidate = next(
        item for item in candidates.json()["items"] if item["sevadar_id"] == sevadar.id
    )
    assert candidate["gender"] == "FEMALE"
    assert candidate["has_photo"] is False

    missing_reason = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "placeholder_sevadar_ids": [sevadar.id],
        },
    )
    assert missing_reason.status_code == 422, missing_reason.text

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "placeholder_sevadar_ids": [sevadar.id],
            "placeholder_reason": "urgent batch before photo appointment",
        },
    )
    assert rendered.status_code == 200, rendered.text
    assert rendered.headers["x-id-card-placeholder-count"] == "1"
    assert rendered.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in rendered.headers
    assert_no_uuid_in_download(rendered)

    batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == rendered.headers["x-id-card-batch-number"]
        )
    ).one()
    assert batch.warning_count == 1
    snapshot = json.loads(batch.selection_snapshot or "{}")
    assert snapshot["placeholder_sevadar_ids"] == [sevadar.id]
    assert snapshot["placeholder_reason"] == "urgent batch before photo appointment"
    item = session.exec(select(IdCardBatchItem).where(IdCardBatchItem.batch_id == batch.id)).one()
    assert item.photo_source == PLACEHOLDER_FEMALE
    assert session.get(Sevadar, sevadar.id).photo_file_id is None

    badgy = authz_client.post(
        f"{API}/badgy-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "batch_id": batch.id,
        },
    )
    assert badgy.status_code == 200, badgy.text
    assert badgy.headers["x-id-card-placeholder-count"] == "1"
    assert badgy.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in badgy.headers
    assert_no_uuid_in_download(badgy)
    assert "x-id-card-package-password" not in badgy.headers
    with zipfile.ZipFile(BytesIO(badgy.content)) as archive:
        names = archive.namelist()
    assert any(name.endswith("badgy-import.xlsx") for name in names)
    assert any("/images/" in name for name in names)
    assert all(name.endswith("badgy-import.xlsx") or "/images/" in name for name in names)

    coordinator = _make_user(session, "placeholder-coordinator")
    _assign(session, coordinator, centre.id, Role.COORDINATOR)
    authz_client.set_user(coordinator)
    denied_replay = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "batch_id": batch.id,
        },
    )
    assert denied_replay.status_code == 403, denied_replay.text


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
    assert response.headers["x-id-card-batch-number"]
    assert "x-id-card-batch-id" not in response.headers
    assert_no_uuid_in_download(response)
    batch_number = response.headers["x-id-card-batch-number"]

    assert "x-id-card-package-password" not in response.headers
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        names = archive.namelist()
        xlsx_name = next(name for name in names if name.endswith("/badgy-import.xlsx"))
        image_name = next(name for name in names if "/images/" in name)
        workbook = load_workbook(BytesIO(archive.read(xlsx_name)), data_only=True)
        row = list(workbook.active.iter_rows(values_only=True))

    assert row[0] == ("Text1", "Text2", "Image1", "Barcode1", "Text3", "Text5", "Text4")
    assert row[1][0] == "Configured SOS"
    assert row[1][1] == "Melbourne"
    assert row[1][2].startswith(r"C:\SIMS-CardPrint")
    assert f"{batch_number}-R01" in row[1][2]
    batch = session.exec(select(IdCardBatch).where(IdCardBatch.batch_number == batch_number)).one()
    batch_item = session.exec(
        select(IdCardBatchItem).where(IdCardBatchItem.batch_id == batch.id)
    ).first()
    assert batch_item is not None
    raw_token = _decrypt_qr_token(batch_item.qr_token_ciphertext or "")
    assert row[1][3] == check_in_url(raw_token)
    assert row[1][4] == "'=Badgy Print"
    assert row[1][5] == "IDC-9001"
    assert row[1][6] == "Return this card to:\n2 Boundary Road\nCarrum Downs VIC 3201"
    assert image_name.endswith("_IDC-9001.jpg")
    assert all(name.endswith("badgy-import.xlsx") or "/images/" in name for name in names)


def test_badgy_package_password_flag_enables_aes_zip(
    authz_client, session: Session, monkeypatch
) -> None:
    centre = _make_centre(session, "LOCK")
    user = _make_user(session, "locked-badgy-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Locked")
    monkeypatch.setattr(id_card_badgy.settings, "BADGY_PACKAGE_PASSWORD_ENABLED", True)

    response = authz_client.post(
        f"{API}/badgy-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert response.status_code == 200, response.text
    password = response.headers["x-id-card-package-password"]
    with pyzipper.AESZipFile(BytesIO(response.content)) as archive:
        archive.setpassword(password.encode("ascii"))
        names = archive.namelist()
    assert any(name.endswith("badgy-import.xlsx") for name in names)
    assert any("/images/" in name for name in names)
    assert all(name.endswith("badgy-import.xlsx") or "/images/" in name for name in names)


def test_template_versions_are_centre_scoped_and_configurable(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "TPL")
    user = _make_user(session, "template-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    invalid = authz_client.post(
        f"{API}/templates",
        json={
            "centre_id": centre.id,
            "version": "v2",
            "sos_label": "Configured SOS",
            "return_address_label": "Return this card to:",
            "badgy_barcode_template": "https://cards.example/qr/{token}/{other}",
            "badgy_local_root": r"C:\SIMS-CardPrint",
            "card_id_column": "Text5",
        },
    )
    assert invalid.status_code == 422, invalid.text

    response = authz_client.post(
        f"{API}/templates",
        json={
            "centre_id": centre.id,
            "version": "v2",
            "sos_label": "Configured SOS",
            "return_address_label": "Return this card to:",
            "badgy_barcode_template": "{token}",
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
    assert "x-id-card-batch-id" not in paper.headers
    assert_no_uuid_in_download(paper)
    paper_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == paper.headers["x-id-card-batch-number"]
        )
    ).one()
    badgy = authz_client.post(
        f"{API}/badgy-print",
        json={**body, "batch_id": paper_batch.id},
    )
    assert badgy.status_code == 200, badgy.text
    assert "x-id-card-batch-id" not in badgy.headers
    assert_no_uuid_in_download(badgy)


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
    assert "x-id-card-batch-id" not in paper.headers
    assert_no_uuid_in_download(paper)
    paper_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == paper.headers["x-id-card-batch-number"]
        )
    ).one()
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
            "batch_id": paper_batch.id,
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


def test_id_card_qr_image_uses_batch_snapshot_and_audits(
    authz_client, session: Session, tmp_path
) -> None:
    centre = _make_centre(session, "QRIMG")
    user = _make_user(session, "qr-image-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "QrImage")

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )
    assert rendered.status_code == 200, rendered.text
    batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == rendered.headers["x-id-card-batch-number"]
        )
    ).one()
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    item = session.exec(
        select(IdCardBatchItem).where(IdCardBatchItem.batch_id == batch.id)
    ).one()
    expected_payload = check_in_url(_decrypt_qr_token(item.qr_token_ciphertext or ""))
    expected_path = tmp_path / "expected-qr.png"
    _generate_qr_image(expected_payload, expected_path)

    response = authz_client.get(f"{API}/{card.id}/qr-image")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["cache-control"] == "no-store"
    assert response.content == expected_path.read_bytes()
    with Image.open(BytesIO(response.content)) as image:
        assert image.mode == "RGB"
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.action == "id_card.qr_image.read",
            AuditLog.entity_id == card.id,
        )
    ).all()
    assert len(audits) == 1
    assert item.qr_token_ciphertext not in (audits[0].old_value, audits[0].new_value)


def test_id_card_qr_image_reports_missing_and_legacy_snapshots(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "QRERR")
    user = _make_user(session, "qr-image-errors")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "QrErrors")
    issued = authz_client.post(
        API,
        json={"sevadar_id": sevadar.id, "initial_status": "DRAFT"},
    )
    assert issued.status_code == 201, issued.text
    card_id = issued.json()["id"]

    missing = authz_client.get(f"{API}/{card_id}/qr-image")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Printed QR snapshot is unavailable."

    credential = session.get(QrCredential, issued.json()["qr_credential_id"])
    assert credential is not None
    credential.kind = QrCredentialKind.LEGACY
    session.add(credential)
    session.commit()

    legacy = authz_client.get(f"{API}/{card_id}/qr-image")
    assert legacy.status_code == 404
    assert legacy.json()["detail"] == (
        "This is a SIMS v1 card. Its code cannot be displayed. "
        "Print a new card to replace it."
    )
