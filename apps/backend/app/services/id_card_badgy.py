"""Badgy workstation package for approved ID-card batches."""

from __future__ import annotations

import hashlib
import re
import secrets
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import PureWindowsPath

import pyzipper
from fastapi import HTTPException, status
from PIL import Image, ImageOps
from sqlmodel import Session

from app.core.config import settings
from app.models.id_card import IdCardOutputFormat, IdCardTemplate
from app.services.id_card_paper_pdf import return_address_for_centre
from app.services.id_card_paper_print import (
    PreparedPrintBatch,
    _next_batch_number,
    paper_print_selection_revision,
    persist_print_batch,
    prepare_print_batch,
)

BADGY_COLUMNS = ("Text1", "Text2", "Image1", "Barcode1", "Text3", "Text5", "Text4")
CARD_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MAX_PHOTO_PIXELS = 40_000_000


@dataclass(frozen=True)
class BadgyPrintResult:
    archive_bytes: bytes
    batch_id: str
    batch_number: str
    item_count: int
    skipped_missing_photo: int
    placeholder_count: int
    checksum: str
    filename: str
    package_password: str | None


def validate_local_root(root: str) -> PureWindowsPath:
    path = PureWindowsPath(root.strip())
    if not path.is_absolute() or path.anchor.startswith("\\\\") or ".." in path.parts:
        raise ValueError("Badgy local extraction root must be an absolute Windows path.")
    return path


def _excel_text(value: str) -> str:
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _jpeg_bytes(raw: bytes) -> bytes:
    try:
        with Image.open(BytesIO(raw)) as source:
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > MAX_PHOTO_PIXELS:
                raise ValueError("Card photo dimensions exceed the allowed limit.")
            image = ImageOps.exif_transpose(source).convert("RGB")
        output = BytesIO()
        image.save(output, format="JPEG", quality=92, optimize=True)
    except Exception as exc:
        raise ValueError("Card photo could not be converted to JPEG.") from exc
    return output.getvalue()


def _barcode_value(template: str, token: str) -> str:
    if template.count("{token}") != 1 or any(
        marker in template.replace("{token}", "") for marker in ("{", "}")
    ):
        raise ValueError("Badgy barcode template must contain one {token} placeholder.")
    # Legacy templates may wrap token for old printer imports. QR payload must stay
    # identical to Paper Print, so wrapper text is intentionally not applied.
    return token


def validate_template_fields(template: IdCardTemplate) -> None:
    validate_local_root(template.badgy_local_root)
    _barcode_value(template.badgy_barcode_template, "token")
    if template.card_id_column not in {"Text4", "Text5"}:
        raise ValueError("Card ID column must be Text4 or Text5.")


def _address_text(prepared: PreparedPrintBatch) -> str:
    centre = prepared.centre
    state = centre.state.value if hasattr(centre.state, "value") else str(centre.state or "")
    lines = return_address_for_centre(
        label=prepared.template.return_address_label,
        street_address=centre.street_address,
        suburb=centre.suburb,
        state=state,
        postcode=centre.postcode,
    )
    return "\n".join(lines)


def _build_workbook(
    prepared: PreparedPrintBatch,
    *,
    archive_folder: str,
    image_names: dict[str, str],
    address_text: str,
) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font

    validate_template_fields(prepared.template)
    card_id_column = prepared.template.card_id_column

    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "Cards"
    worksheet.append(list(BADGY_COLUMNS))
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    root = validate_local_root(prepared.template.badgy_local_root)
    for card in prepared.cards:
        image_path = str(root / archive_folder / "images" / image_names[card.card_id])
        values = {
            "Text1": _excel_text(prepared.template.sos_label),
            "Text2": _excel_text(card.centre_name),
            "Image1": _excel_text(image_path),
            "Barcode1": _excel_text(
                _barcode_value(prepared.template.badgy_barcode_template, card.qr_payload)
            ),
            "Text3": _excel_text(card.sevadar_name),
            "Text4": _excel_text(address_text),
            "Text5": _excel_text(address_text) if card_id_column == "Text4" else "",
        }
        values[card_id_column] = _excel_text(card.card_code)
        worksheet.append([values[column] for column in BADGY_COLUMNS])

    worksheet.freeze_panes = "A2"
    for column in worksheet.columns:
        letter = column[0].column_letter
        worksheet.column_dimensions[letter].width = 34 if letter in {"C", "D", "G"} else 22
        for cell in column:
            cell.number_format = "@"
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_archive(
    prepared: PreparedPrintBatch,
    *,
    batch_number: str,
    package_password: str | None,
) -> bytes:
    archive_folder = f"{batch_number}-R01"
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", archive_folder):
        raise ValueError("Batch number contains characters not allowed in archive paths.")
    image_names: dict[str, str] = {}
    image_bytes: dict[str, bytes] = {}
    for card in prepared.cards:
        if not CARD_CODE_RE.fullmatch(card.card_code):
            raise ValueError("Card ID contains characters not allowed in an archive filename.")
        photo = _jpeg_bytes(card.photo_bytes)
        filename = f"{card.print_order:04d}_{card.card_code}.jpg"
        image_names[card.card_id] = filename
        image_bytes[filename] = photo

    address_text = _address_text(prepared)
    workbook = _build_workbook(
        prepared,
        archive_folder=archive_folder,
        image_names=image_names,
        address_text=address_text,
    )
    output = BytesIO()
    with pyzipper.AESZipFile(
        output,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES if package_password else None,
    ) as archive:
        if package_password:
            archive.setpassword(package_password.encode("ascii"))
        archive.writestr(f"{archive_folder}/badgy-import.xlsx", workbook)
        for filename, photo in image_bytes.items():
            archive.writestr(f"{archive_folder}/images/{filename}", photo)
    return output.getvalue()


def render_badgy_print(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
    actor_id: str,
    require_photo: bool = True,
    batch_id: str | None = None,
    placeholder_sevadar_ids: list[str] | None = None,
    placeholder_reason: str | None = None,
    allow_placeholder: bool = False,
    expected_selection_revision: str | None = None,
) -> BadgyPrintResult:
    if expected_selection_revision is not None:
        current_revision = paper_print_selection_revision(
            db,
            centre_id=centre_id,
            sevadar_ids=sevadar_ids,
        )
        if current_revision != expected_selection_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Selected card inputs changed. Run preflight again.",
            )
    prepared = prepare_print_batch(
        db,
        centre_id=centre_id,
        sevadar_ids=sevadar_ids,
        actor_id=actor_id,
        require_photo=require_photo,
        batch_id=batch_id,
        placeholder_sevadar_ids=placeholder_sevadar_ids,
        placeholder_reason=placeholder_reason,
        allow_placeholder=allow_placeholder,
    )
    batch_number = _next_batch_number(db, prepared.centre)
    package_password = (
        secrets.token_urlsafe(18) if settings.BADGY_PACKAGE_PASSWORD_ENABLED else None
    )
    archive = _build_archive(
        prepared,
        batch_number=batch_number,
        package_password=package_password,
    )
    checksum = hashlib.sha256(archive).hexdigest()
    batch = persist_print_batch(
        db,
        prepared=prepared,
        output_format=IdCardOutputFormat.BADGY_XLSX,
        actor_id=actor_id,
        output_checksum=checksum,
        batch_number=batch_number,
    )
    return BadgyPrintResult(
        archive_bytes=archive,
        batch_id=batch.id,
        batch_number=batch.batch_number,
        item_count=len(prepared.cards),
        skipped_missing_photo=prepared.skipped_missing_photo,
        placeholder_count=prepared.placeholder_count,
        checksum=checksum,
        filename=f"{batch.batch_number}-badgy-print.zip",
        package_password=package_password,
    )
