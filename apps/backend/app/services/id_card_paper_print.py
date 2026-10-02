"""Shared preparation and audit persistence for physical ID-card output.

Generated files create output records but never change card lifecycle status.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass

from fastapi import HTTPException, status
from PIL import Image
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import (
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardBatchStatus,
    IdCardCreate,
    IdCardEventSource,
    IdCardOutputFormat,
    IdCardStatus,
)
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services import id_cards as id_card_service
from app.services.id_card_paper_pdf import (
    PaperCardRenderInput,
    generate_paper_print_pdf_bytes,
    return_address_for_centre,
)
from app.services.id_card_placeholders import (
    PLACEHOLDER_SOURCES,
    load_placeholder,
    source_for_gender,
)
from app.services.qr_credentials import (
    active_opaque_qr_credential,
    issue_qr_credential,
)
from app.services.qr_payload import check_in_url, public_app_origin
from app.storage import get_storage

MAX_PAPER_PRINT_BATCH = 500
MAX_PRINT_PHOTO_BYTES = 128 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000


@dataclass(frozen=True)
class ApprovedTemplate:
    """Finalised card layout shipped as application code."""

    template_key: str = "PERMANENT"
    version: str = "v1"
    sos_label: str = "SOS"
    return_address_label: str = "If lost/found, please return to:"
    badgy_barcode_template: str = "{token}"
    badgy_local_root: str = r"C:\SIMS-CardPrint"
    card_id_column: str = "Text5"


APPROVED_TEMPLATE = ApprovedTemplate()


@dataclass(frozen=True)
class PaperPrintRenderResult:
    pdf_bytes: bytes
    batch: IdCardBatch
    card_ids: list[str]
    skipped_missing_photo: int
    placeholder_count: int
    filename: str


def _centre_state_value(centre: Centre) -> str | None:
    if centre.state is None:
        return None
    return centre.state.value if hasattr(centre.state, "value") else str(centre.state)


def get_approved_template() -> ApprovedTemplate:
    """Return the finalised card layout without a database query."""
    return APPROVED_TEMPLATE


def template_snapshot_hash(template: ApprovedTemplate) -> str:
    snapshot = {
        "template_key": template.template_key,
        "version": template.version,
        "sos_label": template.sos_label,
        "return_address_label": template.return_address_label,
        "badgy_barcode_template": template.badgy_barcode_template,
        "badgy_local_root": template.badgy_local_root,
        "card_id_column": template.card_id_column,
    }
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def qr_payload_from_snapshot(token: str) -> str:
    return check_in_url(token)


def _lock_centre_for_batch(db: Session, centre: Centre) -> None:
    # Write-lock centre row so SQLite and MySQL serialise batch-number allocation.
    db.execute(
        text("UPDATE centre SET updated_at = updated_at WHERE id = :centre_id"),
        {"centre_id": centre.id},
    )


def _next_batch_number(db: Session, centre: Centre) -> str:
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", centre.code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Centre code is not safe for generated output filenames.",
        )
    _lock_centre_for_batch(db, centre)
    today = utc_now().strftime("%Y%m%d")
    prefix = f"{centre.code}-ID-{today}-"
    max_seq = db.execute(
        text(
            "SELECT COALESCE(MAX(CAST(SUBSTR(batch_number, :prefix_offset) AS INTEGER)), 0) "
            "FROM id_card_batch WHERE centre_id = :centre_id AND batch_number LIKE :prefix"
        ),
        {
            "centre_id": centre.id,
            "prefix": f"{prefix}%",
            "prefix_offset": len(prefix) + 1,
        },
    ).scalar_one()
    seq = int(max_seq) + 1
    return f"{prefix}{seq:03d}"


def _load_card_print_bytes(db: Session, photo_file_id: str | None) -> tuple[bytes | None, str]:
    if not photo_file_id:
        return None, ".jpg"
    master = db.get(File, photo_file_id)
    if master is None or master.deleted_at is not None:
        return None, ".jpg"
    derivative = db.exec(
        select(File).where(
            File.source_file_id == photo_file_id,
            File.variant == "card_print",
            col(File.deleted_at).is_(None),
        )
    ).first()
    target = derivative or master
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    storage = get_storage()
    try:
        with storage.open_bounded(target.storage_key, max_bytes) as stream:
            data = stream.read(max_bytes + 1)
    except Exception:
        if not storage.exists(target.storage_key):
            return None, ".jpg"
        return None, ".jpg"
    if len(data) > max_bytes:
        return None, ".jpg"
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PHOTO_PIXELS:
                return None, ".jpg"
            image.verify()
    except Exception:
        return None, ".jpg"
    suffix = ".jpg"
    name = (target.original_filename or target.storage_key or "").lower()
    for ext in (".png", ".webp", ".jpeg", ".jpg"):
        if name.endswith(ext):
            suffix = ".jpg" if ext == ".jpeg" else ext
            break
    return data, suffix


def _load_photo_for_source(
    db: Session,
    *,
    photo_file_id: str | None,
    gender: str | None,
    photo_source: str,
) -> tuple[bytes | None, str]:
    if photo_source == "PHOTO":
        return _load_card_print_bytes(db, photo_file_id)
    if photo_source not in PLACEHOLDER_SOURCES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unsupported placeholder photo source.",
        )
    try:
        return load_placeholder(photo_source)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Configured ID-card placeholder artwork is unavailable.",
        ) from exc


@dataclass(frozen=True)
class PreparedPrintCard:
    card_id: str
    sevadar_id: str
    print_order: int
    card_code: str
    sevadar_name: str
    centre_name: str
    qr_token: str
    qr_payload: str
    photo_bytes: bytes
    photo_suffix: str
    photo_source: str


@dataclass(frozen=True)
class PreparedPrintBatch:
    centre: Centre
    template: ApprovedTemplate
    cards: list[PreparedPrintCard]
    skipped_missing_photo: int
    selected_sevadar_ids: list[str]
    excluded_sevadar_ids: list[str]
    placeholder_reason: str | None
    placeholder_count: int


def prepare_print_batch(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
    actor_id: str,
    require_photo: bool = True,
    placeholder_sevadar_ids: list[str] | None = None,
    placeholder_reason: str | None = None,
    allow_placeholder: bool = False,
) -> PreparedPrintBatch:
    if not sevadar_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select at least one sevadar.",
        )
    if len(sevadar_ids) > MAX_PAPER_PRINT_BATCH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Batch limited to {MAX_PAPER_PRINT_BATCH} cards.",
        )
    requested_placeholder_ids = set(placeholder_sevadar_ids or [])
    if requested_placeholder_ids - set(sevadar_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Placeholder selections must be part of the selected cards.",
        )
    if requested_placeholder_ids and not allow_placeholder:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="id_cards.placeholder_photo.approve is required for placeholder photos.",
        )
    if requested_placeholder_ids and not (placeholder_reason or "").strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A reason is required when using placeholder photos.",
        )

    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    _lock_centre_for_batch(db, centre)
    template = get_approved_template()
    if not centre.name.strip() or not template.sos_label.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Centre name and SOS label are required by the approved template.",
        )
    try:
        return_address_for_centre(
            label=template.return_address_label,
            street_address=centre.street_address,
            suburb=centre.suburb,
            state=_centre_state_value(centre),
            postcode=centre.postcode,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    ordered_ids: list[str] = []
    seen: set[str] = set()
    for sevadar_id in sevadar_ids:
        if sevadar_id not in seen:
            seen.add(sevadar_id)
            ordered_ids.append(sevadar_id)

    skipped_missing_photo = 0
    placeholder_count = 0
    photo_bytes_total = 0
    cards: list[PreparedPrintCard] = []
    excluded_sevadar_ids: list[str] = []
    for sevadar_id in ordered_ids:
        sevadar = db.get(Sevadar, sevadar_id)
        if sevadar is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sevadar not found: {sevadar_id}",
            )
        centre_row = db.execute(
            text(
                "SELECT m.centre_id, m.status, NULL, m.first_name, m.last_name, "
                "sd.photo_file_id, m.gender "
                "FROM sangat m JOIN sevadar sd ON sd.sangat_id = m.id "
                "WHERE m.id = :sid AND sd.id = :sevadar_id"
            ),
            {"sid": sevadar.sangat_id, "sevadar_id": sevadar.id},
        ).first()
        if centre_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sangat person not found",
            )
        if (
            centre_row[0] != centre_id
            or centre_row[1] != "ACTIVE"
            or sevadar.status.value != "Active"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only active sevadars in the requested centre may be printed.",
            )

        live = db.exec(select(IdCard).where(IdCard.active_key == sevadar_id)).first()
        if live is not None and live.centre_id != centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Sevadar already has an ID card at another centre.",
            )
        if live is not None and live.status in (
            IdCardStatus.REVOKED,
            IdCardStatus.RETURNED,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Revoked or returned cards cannot be printed "
                    f"(current status: {live.status.value})."
                ),
            )

        real_photo_bytes, real_photo_suffix = _load_card_print_bytes(db, centre_row[5])
        use_placeholder = sevadar_id in requested_placeholder_ids
        if use_placeholder:
            if real_photo_bytes:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Placeholder photos are only available when profile photo is missing.",
                )
            photo_source = source_for_gender(centre_row[6])
            photo_bytes, photo_suffix = _load_photo_for_source(
                db,
                photo_file_id=centre_row[5],
                gender=centre_row[6],
                photo_source=photo_source,
            )
            placeholder_count += 1
        else:
            photo_source = "PHOTO"
            photo_bytes, photo_suffix = real_photo_bytes, real_photo_suffix
        if require_photo and not photo_bytes:
            skipped_missing_photo += 1
            excluded_sevadar_ids.append(sevadar_id)
            continue
        photo_bytes_total += len(photo_bytes or b"")
        if photo_bytes_total > MAX_PRINT_PHOTO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Selected card photos exceed the batch size limit.",
            )

        active_credential = active_opaque_qr_credential(
            db,
            sevadar_id=sevadar_id,
            centre_id=centre_id,
        )
        reusable_qr_token: str | None = None
        if active_credential is not None:
            bound_card = db.exec(
                select(IdCard).where(IdCard.qr_credential_id == active_credential.id)
            ).first()
            if bound_card is not None:
                batch_item = db.exec(
                    select(IdCardBatchItem)
                    .where(IdCardBatchItem.card_id == bound_card.id)
                    .order_by(
                        col(IdCardBatchItem.created_at).desc(),
                        col(IdCardBatchItem.print_order).desc(),
                    )
                ).first()
                if batch_item is not None and batch_item.qr_token_ciphertext:
                    snapshot_token = batch_item.qr_token_ciphertext
                    if active_credential.token_digest == snapshot_token:
                        reusable_qr_token = snapshot_token
                    else:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=(
                                "Active QR credential token does not match "
                                "the last printed QR snapshot."
                            ),
                        )
                else:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "Active QR credential is bound to a card "
                            "that has no printable QR snapshot."
                        ),
                    )

        if reusable_qr_token is None:
            issued_qr = issue_qr_credential(
                db,
                sevadar_id=sevadar_id,
                centre_id=centre_id,
                actor_id=actor_id,
            )
            qr_token = issued_qr.token
            qr_credential_id = issued_qr.credential.id
        else:
            assert active_credential is not None
            qr_token = reusable_qr_token
            qr_credential_id = active_credential.id

        if live is None:
            detail = id_card_service.issue_id_card(
                db,
                body=IdCardCreate(
                    sevadar_id=sevadar_id,
                    qr_credential_id=qr_credential_id,
                    comments="ID-card output batch",
                ),
                actor_id=actor_id,
                source=IdCardEventSource.API,
                commit=False,
            )
            card_id = detail.id
            card_code = detail.card_code
        else:
            live.qr_credential_id = qr_credential_id
            live.updated_by = actor_id
            db.add(live)
            db.flush()
            card_id = live.id
            card_code = live.card_code
        first = (centre_row[3] or "").strip()
        last = (centre_row[4] or "").strip()
        name = f"{first} {last}".strip() or "Sevadar"
        cards.append(
            PreparedPrintCard(
                card_id=card_id,
                sevadar_id=sevadar_id,
                print_order=len(cards) + 1,
                card_code=card_code,
                sevadar_name=name,
                centre_name=centre.name,
                qr_token=qr_token,
                qr_payload=check_in_url(qr_token),
                photo_bytes=photo_bytes or b"",
                photo_suffix=photo_suffix,
                photo_source=photo_source,
            )
        )

    if not cards:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "No eligible sevadars to print."
                + (
                    f" Skipped missing photo: {skipped_missing_photo}."
                    if skipped_missing_photo
                    else ""
                )
            ),
        )
    return PreparedPrintBatch(
        centre=centre,
        template=template,
        cards=cards,
        skipped_missing_photo=skipped_missing_photo,
        selected_sevadar_ids=ordered_ids,
        excluded_sevadar_ids=excluded_sevadar_ids,
        placeholder_reason=(placeholder_reason or "").strip() or None,
        placeholder_count=placeholder_count,
    )


def selection_snapshot_hash(prepared: PreparedPrintBatch) -> str:
    selection_snapshot = {
        "selected_sevadar_ids": prepared.selected_sevadar_ids,
        "excluded_missing_photo": prepared.excluded_sevadar_ids,
        "centre": {
            "id": prepared.centre.id,
            "name": prepared.centre.name,
            "street_address": prepared.centre.street_address,
            "suburb": prepared.centre.suburb,
            "state": _centre_state_value(prepared.centre),
            "postcode": prepared.centre.postcode,
        },
        "cards": [],
    }
    for card in prepared.cards:
        card_snapshot = {
            "sevadar_id": card.sevadar_id,
            "card_code": card.card_code,
            "sevadar_name": card.sevadar_name,
            "photo_sha256": hashlib.sha256(card.photo_bytes).hexdigest(),
            "qr_token_sha256": hashlib.sha256(card.qr_token.encode("utf-8")).hexdigest(),
        }
        if card.photo_source != "PHOTO":
            card_snapshot["photo_source"] = card.photo_source
        selection_snapshot["cards"].append(card_snapshot)
    if prepared.placeholder_reason is not None:
        selection_snapshot["placeholder_reason"] = prepared.placeholder_reason
    return hashlib.sha256(
        json.dumps(selection_snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def persist_print_batch(
    db: Session,
    *,
    prepared: PreparedPrintBatch,
    output_format: IdCardOutputFormat,
    actor_id: str,
    output_checksum: str,
    batch_number: str | None = None,
) -> IdCardBatch:
    selection_hash = selection_snapshot_hash(prepared)
    selection_snapshot = json.dumps(
        {
            "selected_sevadar_ids": prepared.selected_sevadar_ids,
            "excluded_missing_photo": prepared.excluded_sevadar_ids,
            "placeholder_sevadar_ids": [
                card.sevadar_id for card in prepared.cards if card.photo_source != "PHOTO"
            ],
            "placeholder_reason": prepared.placeholder_reason,
            "qr_origin": public_app_origin(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    batch = IdCardBatch(
        centre_id=prepared.centre.id,
        template_id=None,
        template_version=prepared.template.version,
        template_hash=template_snapshot_hash(prepared.template),
        batch_number=batch_number or _next_batch_number(db, prepared.centre),
        status=IdCardBatchStatus.OUTPUT_GENERATED,
        output_format=output_format,
        item_count=len(prepared.cards),
        warning_count=prepared.skipped_missing_photo + prepared.placeholder_count,
        output_checksum=output_checksum,
        selection_snapshot_hash=selection_hash,
        selection_snapshot=selection_snapshot,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(batch)
    db.flush()
    for card in prepared.cards:
        db.add(
            IdCardBatchItem(
                batch_id=batch.id,
                card_id=card.card_id,
                sevadar_id=card.sevadar_id,
                print_order=card.print_order,
                validation_state="OK",
                photo_source=card.photo_source,
                qr_token_ciphertext=card.qr_token,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )

    audit_service.record_registered(
        db,
        action=(
            "id_card.paper_print.render"
            if output_format == IdCardOutputFormat.PAPER_PDF
            else "id_card.badgy_print.render"
        ),
        entity_type="id_card_batch",
        entity_id=batch.id,
        actor_id=actor_id,
        centre_id=prepared.centre.id,
        field="output_format",
        old_value=None,
        new_value={
            "format": output_format.value,
            "items": len(prepared.cards),
            "checksum": output_checksum,
            "skipped_missing_photo": prepared.skipped_missing_photo,
            "placeholder_count": prepared.placeholder_count,
            "placeholder_sources": sorted(
                {card.photo_source for card in prepared.cards if card.photo_source != "PHOTO"}
            ),
            "template_key": prepared.template.template_key,
            "template_version": prepared.template.version,
            "template_hash": template_snapshot_hash(prepared.template),
        },
    )
    db.commit()
    db.refresh(batch)
    return batch


def render_paper_print(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
    actor_id: str,
    require_photo: bool = True,
    placeholder_sevadar_ids: list[str] | None = None,
    placeholder_reason: str | None = None,
    allow_placeholder: bool = False,
) -> PaperPrintRenderResult:
    prepared = prepare_print_batch(
        db,
        centre_id=centre_id,
        sevadar_ids=sevadar_ids,
        actor_id=actor_id,
        require_photo=require_photo,
        placeholder_sevadar_ids=placeholder_sevadar_ids,
        placeholder_reason=placeholder_reason,
        allow_placeholder=allow_placeholder,
    )
    render_inputs = [
        PaperCardRenderInput(
            card_code=card.card_code,
            sevadar_name=card.sevadar_name,
            centre_name=card.centre_name,
            qr_payload=card.qr_payload,
            photo_bytes=card.photo_bytes,
            photo_suffix=card.photo_suffix,
        )
        for card in prepared.cards
    ]
    try:
        addr = return_address_for_centre(
            label=prepared.template.return_address_label,
            street_address=prepared.centre.street_address,
            suburb=prepared.centre.suburb,
            state=_centre_state_value(prepared.centre),
            postcode=prepared.centre.postcode,
        )
        pdf_bytes = generate_paper_print_pdf_bytes(
            render_inputs,
            return_address_lines=addr,
            sos_label=prepared.template.sos_label,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    checksum = hashlib.sha256(pdf_bytes).hexdigest()
    batch = persist_print_batch(
        db,
        prepared=prepared,
        output_format=IdCardOutputFormat.PAPER_PDF,
        actor_id=actor_id,
        output_checksum=checksum,
    )

    fname = f"{batch.batch_number}-paper-print.pdf"
    return PaperPrintRenderResult(
        pdf_bytes=pdf_bytes,
        batch=batch,
        card_ids=[card.card_id for card in prepared.cards],
        skipped_missing_photo=prepared.skipped_missing_photo,
        placeholder_count=prepared.placeholder_count,
        filename=fname,
    )
