"""Paper Print (PDF) — Plan 08 Package 2b-paper."""

from __future__ import annotations

import itertools
import json
import zipfile
from io import BytesIO

import pytest
import pyzipper
import qrcode
from openpyxl import load_workbook
from PIL import Image, ImageDraw
from sqlmodel import Session, col, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import (
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardStatus,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import id_card_badgy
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
from app.services.id_card_paper_print import prepare_print_batch
from app.services.id_card_placeholders import PLACEHOLDER_FEMALE
from app.services.pdf_fonts import bundled_pdf_font_paths
from app.services.qr_credentials import (
    active_qr_credential_for_print,
    issue_qr_credential,
    resolve_qr_credential,
    utc_now,
)
from app.services.qr_payload import check_in_url
from app.storage import get_storage
from app.tests.card_helpers import give_card
from app.tests.export_assertions import assert_no_uuid_in_download
from app.tests.test_card_qr_reset import _reset
from app.tests.test_card_qr_reset import _setup as _reset_setup

_V1_IDS = itertools.count(9001)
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


def _png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (450, 450), color="white").save(buf, format="PNG")
    return buf.getvalue()


def _make_sevadar_with_photo(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    with_photo: bool = True,
    with_card: bool = True,
    simsv1_sevadar_id: int | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Print", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        simsv1_sevadar_id=simsv1_sevadar_id or next(_V1_IDS),
    )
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
    if with_card:
        give_card(session, sd, centre_id)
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


def test_paper_print_reuses_draft_card_qr(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    with_photo = _make_sevadar_with_photo(session, centre.id, "Ready")
    no_photo = _make_sevadar_with_photo(session, centre.id, "NoPhoto", with_photo=False)

    body = {
        "centre_id": centre.id,
        "sevadar_ids": [with_photo.id, no_photo.id],
        "require_photo": True,
    }
    rendered = authz_client.post(f"{API}/paper-print", json=body)
    assert rendered.status_code == 200, rendered.text
    assert rendered.headers["content-type"].startswith("application/pdf")
    assert rendered.content.startswith(b"%PDF")
    assert rendered.headers["x-id-card-item-count"] == "1"
    assert rendered.headers["x-id-card-skipped-missing-photo"] == "1"
    assert "x-id-card-batch-id" not in rendered.headers
    assert_no_uuid_in_download(rendered)

    first_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == rendered.headers["x-id-card-batch-number"]
        )
    ).one()
    assert first_batch.template_id is None
    assert first_batch.template_version == "v1"
    assert first_batch.template_hash

    card = session.exec(select(IdCard).where(IdCard.sevadar_id == with_photo.id)).one()
    assert card.status == IdCardStatus.DRAFT
    assert card.active_key == with_photo.id

    repeated = authz_client.post(f"{API}/paper-print", json=body)
    assert repeated.status_code == 200, repeated.text
    assert repeated.headers["x-id-card-item-count"] == "1"
    assert "x-id-card-batch-id" not in repeated.headers
    assert_no_uuid_in_download(repeated)
    second_batch = session.exec(
        select(IdCardBatch).where(
            IdCardBatch.batch_number == repeated.headers["x-id-card-batch-number"]
        )
    ).one()
    assert second_batch.id != first_batch.id
    assert second_batch.output_checksum

    batches = session.exec(select(IdCardBatch)).all()
    assert len(batches) == 2
    items = session.exec(select(IdCardBatchItem).where(IdCardBatchItem.card_id == card.id)).all()
    assert len(items) == 2
    assert len({item.qr_token_ciphertext for item in items}) == 1


def test_prepared_print_card_code_is_the_sevadar_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CID")
    user = _make_user(session, "canonical-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Canonical")
    sevadar.card_id = "3000425"
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    session.add_all([sevadar, card])
    session.commit()

    prepared = prepare_print_batch(
        session, centre_id=centre.id, sevadar_ids=[sevadar.id], actor_id=user.id
    )

    assert [item.card_code for item in prepared.cards] == ["3000425"]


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
    assert rendered.json()["detail"] == (
        "Print as PDF cannot be completed because a name or address on the cards uses "
        "characters that PDF printing cannot draw. Use Print for Badgy for these cards, or "
        "change the name to Latin letters on the profile, then try again."
    )


def test_print_reuses_active_card_without_qr_snapshot(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BOUND")
    user = _make_user(session, "bound-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "BoundCard", with_card=False)
    issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id=user.id,
    )
    session.commit()
    existing_card = give_card(session, sevadar, centre.id)
    before = session.exec(select(QrCredential).where(QrCredential.sevadar_id == sevadar.id)).all()
    assert existing_card.qr_credential_id == before[0].id
    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 200, rendered.text
    assert rendered.headers["x-id-card-item-count"] == "1"
    assert_no_uuid_in_download(rendered)
    after = session.exec(select(QrCredential).where(QrCredential.sevadar_id == sevadar.id)).all()
    assert [(item.id, item.status) for item in after] == [(item.id, item.status) for item in before]


V1_TOKEN = "NjkxNDoyMDIzMDEwMTEwMzAwMA=="


def _sevadar_with_v1_code(
    session: Session, centre_id: str, name: str
) -> tuple[Sevadar, QrCredential]:
    sevadar = _make_sevadar_with_photo(session, centre_id, name, with_card=False)
    legacy = QrCredential(
        sevadar_id=sevadar.id,
        centre_id=centre_id,
        id_qr_code=V1_TOKEN,
        kind=QrCredentialKind.LEGACY,
        status=QrCredentialStatus.ACTIVE,
        issued_at=utc_now(),
    )
    session.add(legacy)
    session.commit()
    give_card(session, sevadar, centre_id)
    session.refresh(legacy)
    return sevadar, legacy


def _print_tokens(session: Session, sevadar_id: str) -> list[str | None]:
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar_id)).one()
    items = session.exec(
        select(IdCardBatchItem)
        .where(IdCardBatchItem.card_id == card.id)
        .order_by(col(IdCardBatchItem.created_at))
    ).all()
    return [item.qr_token_ciphertext for item in items]


def test_v1_code_is_printed_unchanged(authz_client, session: Session) -> None:
    centre = _make_centre(session, "V1PR")
    user = _make_user(session, "v1-print-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, legacy = _sevadar_with_v1_code(session, centre.id, "V1Print")

    prepared = prepare_print_batch(
        session, centre_id=centre.id, sevadar_ids=[sevadar.id], actor_id=user.id
    )

    assert prepared.cards[0].qr_token == V1_TOKEN
    assert prepared.cards[0].qr_payload == check_in_url(V1_TOKEN)
    resolved = resolve_qr_credential(session, token=V1_TOKEN, centre_id=centre.id)
    assert resolved is not None and resolved.id == legacy.id
    session.refresh(legacy)
    assert legacy.status == QrCredentialStatus.ACTIVE
    assert session.exec(
        select(QrCredential).where(QrCredential.sevadar_id == sevadar.id)
    ).all() == [legacy]


def test_v1_code_reprint_reuses_same_code(authz_client, session: Session) -> None:
    centre = _make_centre(session, "V1RE")
    user = _make_user(session, "v1-reprint-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, _ = _sevadar_with_v1_code(session, centre.id, "V1Reprint")
    body = {"centre_id": centre.id, "sevadar_ids": [sevadar.id]}

    for _ in range(2):
        response = authz_client.post(f"{API}/paper-print", json=body)
        assert response.status_code == 200, response.text

    assert _print_tokens(session, sevadar.id) == [V1_TOKEN, V1_TOKEN]


def test_after_reset_new_random_code_is_printed(authz_client, session: Session) -> None:
    centre = _make_centre(session, "V1RS")
    user = _make_user(session, "v1-reset-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, legacy = _sevadar_with_v1_code(session, centre.id, "V1Reset")
    legacy.status = QrCredentialStatus.REVOKED
    session.add(legacy)
    session.commit()

    prepared = prepare_print_batch(
        session, centre_id=centre.id, sevadar_ids=[sevadar.id], actor_id=user.id
    )

    assert prepared.cards[0].qr_token != V1_TOKEN
    active = active_qr_credential_for_print(session, sevadar_id=sevadar.id, centre_id=centre.id)
    assert active is not None and active.kind == QrCredentialKind.OPAQUE
    assert active.id_qr_code == prepared.cards[0].qr_token


def test_badgy_prints_v1_code_unchanged(authz_client, session: Session) -> None:
    centre = _make_centre(session, "V1BG")
    user = _make_user(session, "v1-badgy-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, _ = _sevadar_with_v1_code(session, centre.id, "V1Badgy")

    response = authz_client.post(
        f"{API}/badgy-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )

    assert response.status_code == 200, response.text
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        xlsx_name = next(name for name in archive.namelist() if name.endswith("badgy-import.xlsx"))
        rows = list(
            load_workbook(BytesIO(archive.read(xlsx_name)), data_only=True).active.iter_rows(
                values_only=True
            )
        )
    assert rows[1][3] == check_in_url(V1_TOKEN)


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
            "placeholder_sevadar_ids": [sevadar.id],
            "placeholder_reason": "urgent batch before photo appointment",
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
    denied_placeholder = authz_client.post(
        f"{API}/paper-print",
        json={
            "centre_id": centre.id,
            "sevadar_ids": [sevadar.id],
            "placeholder_sevadar_ids": [sevadar.id],
            "placeholder_reason": "urgent batch before photo appointment",
        },
    )
    assert denied_placeholder.status_code == 403, denied_placeholder.text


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


def test_badgy_package_uses_code_template_and_photos(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BADGY")
    user = _make_user(session, "badgy-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "=Badgy", simsv1_sevadar_id=9001)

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
    assert row[1][0] == "SOS"
    assert row[1][1] == "Melbourne"
    assert row[1][2].startswith(r"C:\SIMS-CardPrint")
    assert f"{batch_number}-R01" in row[1][2]
    batch = session.exec(select(IdCardBatch).where(IdCardBatch.batch_number == batch_number)).one()
    batch_item = session.exec(
        select(IdCardBatchItem).where(IdCardBatchItem.batch_id == batch.id)
    ).first()
    assert batch_item is not None
    raw_token = batch_item.qr_token_ciphertext or ""
    assert row[1][3] == check_in_url(raw_token)
    assert row[1][4] == "'=Badgy Print"
    assert row[1][5] == "39001"
    assert row[1][6] == "If lost/found, please return to:\n2 Boundary Road\nCarrum Downs VIC 3201"
    assert image_name.endswith("0001_39001.jpg")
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


def test_paper_and_badgy_print_create_independent_batches(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DUAL")
    user = _make_user(session, "dual-output-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Dual")
    body = {"centre_id": centre.id, "sevadar_ids": [sevadar.id], "require_photo": True}

    paper = authz_client.post(f"{API}/paper-print", json=body)
    assert paper.status_code == 200, paper.text
    assert_no_uuid_in_download(paper)
    badgy = authz_client.post(f"{API}/badgy-print", json=body)
    assert badgy.status_code == 200, badgy.text
    assert_no_uuid_in_download(badgy)

    batches = session.exec(select(IdCardBatch).order_by(IdCardBatch.created_at)).all()
    assert len(batches) == 2
    assert batches[0].id != batches[1].id
    items = session.exec(
        select(IdCardBatchItem).where(IdCardBatchItem.sevadar_id == sevadar.id)
    ).all()
    assert len(items) == 2
    assert len({item.qr_token_ciphertext for item in items}) == 1


def test_new_print_uses_current_person_data(authz_client, session: Session) -> None:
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
    assert_no_uuid_in_download(paper)

    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.first_name = "After"
    session.add(sangat)
    session.commit()

    badgy = authz_client.post(
        f"{API}/badgy-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )
    assert badgy.status_code == 200, badgy.text
    assert_no_uuid_in_download(badgy)
    with zipfile.ZipFile(BytesIO(badgy.content)) as archive:
        workbook_name = next(
            name for name in archive.namelist() if name.endswith("/badgy-import.xlsx")
        )
        workbook = load_workbook(BytesIO(archive.read(workbook_name)), data_only=True)
        rows = list(workbook.active.iter_rows(values_only=True))
    assert rows[1][4] == "After Print"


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


def _expected_qr_png(tmp_path, token: str) -> bytes:
    path = tmp_path / f"expected-{token[:8]}.png"
    _generate_qr_image(check_in_url(token), path)
    return path.read_bytes()


def _sevadar_with_own_code(
    session: Session, centre_id: str, user_id: str, name: str
) -> tuple[Sevadar, IdCard]:
    sevadar = _make_sevadar_with_photo(session, centre_id, name, with_card=False)
    issue_qr_credential(session, sevadar_id=sevadar.id, centre_id=centre_id, actor_id=user_id)
    session.commit()
    return sevadar, give_card(session, sevadar, centre_id)


def _qr_audits(session: Session, card_id: str) -> list[AuditLog]:
    return list(
        session.exec(
            select(AuditLog).where(
                AuditLog.action == "id_card.qr_image.read", AuditLog.entity_id == card_id
            )
        ).all()
    )


def test_id_card_qr_image_shows_the_own_code_before_and_after_print(
    authz_client, session: Session, tmp_path
) -> None:
    centre = _make_centre(session, "QRIMG")
    user = _make_user(session, "qr-image-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, card = _sevadar_with_own_code(session, centre.id, user.id, "QrImage")
    credential = session.get(QrCredential, card.qr_credential_id)
    assert credential is not None
    expected = _expected_qr_png(tmp_path, credential.id_qr_code)

    before = authz_client.get(f"{API}/{card.id}/qr-image")

    assert before.status_code == 200, before.text
    assert before.headers["content-type"].startswith("image/png")
    assert before.headers["cache-control"] == "no-store"
    assert before.content == expected
    with Image.open(BytesIO(before.content)) as image:
        assert image.mode == "RGB"
    assert len(_qr_audits(session, card.id)) == 1

    rendered = authz_client.post(
        f"{API}/paper-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )
    assert rendered.status_code == 200, rendered.text
    after = authz_client.get(f"{API}/{card.id}/qr-image")

    assert after.status_code == 200, after.text
    assert after.content == expected
    audits = _qr_audits(session, card.id)
    assert len(audits) == 2
    assert all(credential.id_qr_code not in (a.old_value, a.new_value) for a in audits)


def test_id_card_qr_image_shows_the_new_code_after_a_qr_reset(
    authz_client, session: Session, tmp_path
) -> None:
    _, sevadar, old_card, old_credential = _reset_setup(authz_client, session, "QRRST")
    old_png = authz_client.get(f"{API}/{old_card.id}/qr-image")
    assert old_png.status_code == 200, old_png.text
    assert old_png.content == _expected_qr_png(tmp_path, old_credential.id_qr_code)

    assert _reset(authz_client, sevadar).status_code == 200
    session.expire_all()
    new_card = session.exec(
        select(IdCard).where(IdCard.sevadar_id == sevadar.id, IdCard.id != old_card.id)
    ).one()
    new_credential = session.get(QrCredential, new_card.qr_credential_id)
    assert new_credential is not None
    assert new_credential.id_qr_code != old_credential.id_qr_code

    response = authz_client.get(f"{API}/{new_card.id}/qr-image")

    assert response.status_code == 200, response.text
    assert response.content == _expected_qr_png(tmp_path, new_credential.id_qr_code)
    assert len(_qr_audits(session, new_card.id)) == 1


def test_id_card_qr_image_needs_read_at_the_card_centre(authz_client, session: Session) -> None:
    centre = _make_centre(session, "QRDENY")
    owner = _make_user(session, "qr-image-owner")
    _assign(session, owner, centre.id)
    authz_client.set_user(owner)
    _, card = _sevadar_with_own_code(session, centre.id, owner.id, "QrDeny")
    other = _make_centre(session, "QRDENX")
    user = _make_user(session, "qr-image-outsider")
    _assign(session, user, other.id)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/{card.id}/qr-image")

    assert response.status_code == 403, response.text
    assert response.json()["detail"] == (
        "Show QR code cannot be completed because your role does not allow you to see "
        f"ID cards at {centre.name}. Ask your administrator for access, then try again."
    )
    assert _qr_audits(session, card.id) == []


def test_id_card_qr_image_reports_a_card_without_a_code(authz_client, session: Session) -> None:
    centre = _make_centre(session, "QRNONE")
    user = _make_user(session, "qr-image-none")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "QrNone", with_card=False)
    card = give_card(session, sevadar, centre.id)
    card.qr_credential_id = None
    session.add(card)
    session.commit()

    response = authz_client.get(f"{API}/{card.id}/qr-image")

    assert response.status_code == 404, response.text
    who = f"QrNone Print's card (card {sevadar.card_id})"
    assert response.json()["detail"] == (
        f"Show QR code cannot be completed because {who} has no QR code yet. "
        "Ask the system administrator to check this sevadar's card."
    )
    assert _qr_audits(session, card.id) == []


def test_id_card_qr_image_shows_a_printed_v1_code(authz_client, session: Session, tmp_path) -> None:
    centre = _make_centre(session, "QRV1")
    user = _make_user(session, "qr-image-v1")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar, _ = _sevadar_with_v1_code(session, centre.id, "V1Image")
    rendered = authz_client.post(
        f"{API}/paper-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )
    assert rendered.status_code == 200, rendered.text
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    expected_path = tmp_path / "expected-v1-qr.png"
    _generate_qr_image(check_in_url(V1_TOKEN), expected_path)

    response = authz_client.get(f"{API}/{card.id}/qr-image")

    assert response.status_code == 200, response.text
    assert response.content == expected_path.read_bytes()


def test_print_without_card_row_is_refused(authz_client, session: Session) -> None:
    centre = _make_centre(session, "NOCARD")
    user = _make_user(session, "no-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "NoRow", with_card=False)

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 409, rendered.text
    assert rendered.json()["detail"] == (
        "Print as PDF cannot be completed because NoRow Print has no card ID yet. "
        "Ask the system administrator to add NoRow Print's card ID, then try again."
    )
    assert session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).all() == []


def test_print_with_card_id_but_no_card_row_asks_the_administrator(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "NOROW")
    user = _make_user(session, "no-row-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Rowless", with_card=False)
    sevadar.card_id = "48123"
    session.add(sevadar)
    session.commit()

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 409, rendered.text
    assert rendered.json()["detail"] == (
        "Print as PDF cannot be completed because Rowless Print (card 48123) has a card ID "
        "but no card record. Ask the system administrator to add the card record for "
        "Rowless Print, then try again."
    )
    assert session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).all() == []


def test_print_refuses_sevadar_whose_card_is_revoked(authz_client, session: Session) -> None:
    centre = _make_centre(session, "REVOKED")
    user = _make_user(session, "revoked-card-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Revoked")
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    card.status = IdCardStatus.REVOKED
    card.active_key = None
    session.add(card)
    session.commit()

    rendered = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]},
    )

    assert rendered.status_code == 409, rendered.text
    assert rendered.json()["detail"] == (
        "Print as PDF cannot be completed because Revoked Print's card "
        f"(card {sevadar.card_id}) is Revoked. Open Revoked Print's profile and choose "
        "Reinstate card or Issue new card, then try again."
    )
