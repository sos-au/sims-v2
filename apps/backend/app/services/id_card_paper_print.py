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
from sqlalchemy import Row, text
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import (
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardBatchStatus,
    IdCardOutputFormat,
    IdCardStatus,
)
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services.card_messages import (
    NOTHING_PRINTED,
    CardProblem,
    CardSubject,
    problems_text,
    refusal,
    render_problem,
    status_label,
)
from app.services.display_time import database_today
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
    active_qr_credential_for_print,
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


PDF_ACTION = "Print as PDF"
BADGY_ACTION = "Print for Badgy"


def _next_batch_number(db: Session, centre: Centre, action: str) -> str:
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", centre.code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=refusal(
                action,
                "the centre code has characters that cannot be used in file names",
                "Ask the system administrator to correct the centre code, then try again.",
            ),
        )
    _lock_centre_for_batch(db, centre)
    today = database_today(db).strftime("%Y%m%d")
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
    action: str,
) -> tuple[bytes | None, str]:
    if photo_source == "PHOTO":
        return _load_card_print_bytes(db, photo_file_id)
    if photo_source not in PLACEHOLDER_SOURCES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=refusal(
                action,
                "this placeholder photo type is not supported",
                "Choose a different placeholder photo, then try again.",
            ),
        )
    try:
        return load_placeholder(photo_source)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=refusal(
                action,
                "the placeholder photo artwork is not available",
                "Ask the system administrator to check the placeholder photo files, "
                "then try again.",
            ),
        ) from exc


ACTION_FOR_FORMAT: dict[IdCardOutputFormat, str] = {
    IdCardOutputFormat.PAPER_PDF: PDF_ACTION,
    IdCardOutputFormat.BADGY_XLSX: BADGY_ACTION,
}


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


@dataclass(frozen=True)
class _Eligible:
    sevadar: Sevadar
    centre_row: Row
    live: IdCard
    subject: CardSubject


def _problem(
    code: int, subject: CardSubject, reason: str, fix: str, short: str, bulk_fix: str
) -> CardProblem:
    return CardProblem(
        status_code=code, subject=subject, reason=reason, fix=fix, short=short, bulk_fix=bulk_fix
    )


def _other_centre(db: Session, subject: CardSubject, centre_row_id: str) -> CardProblem:
    centre = db.get(Centre, centre_row_id)
    name = centre.name if centre is not None else "another centre"
    return _problem(
        status.HTTP_409_CONFLICT,
        subject,
        f"{subject.possessive} card belongs to another centre ({name})",
        "Switch to that centre, then try again.",
        f"belongs to another centre ({name})",
        "Switch to that centre.",
    )


def _live_card_or_refuse(
    db: Session, sevadar: Sevadar, centre_id: str, subject: CardSubject
) -> IdCard:
    cards = db.exec(
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar.id)
        .order_by(col(IdCard.issued_at).desc())
        .limit(50)
    ).all()
    if sevadar.card_id is None:
        raise _problem(
            status.HTTP_409_CONFLICT,
            subject,
            f"{subject.name} has no card ID yet",
            f"Ask the system administrator to add {subject.possessive} card ID, then try again.",
            "has no card ID yet",
            "Ask the system administrator to add the missing card IDs.",
        )
    if not cards:
        # No screen can make the row; migration 0141 logs each such sevadar by name.
        raise _problem(
            status.HTTP_409_CONFLICT,
            subject,
            f"{subject.label} has a card ID but no card record",
            "Ask the system administrator to add the card record for "
            f"{subject.name}, then try again.",
            "has a card ID but no card record",
            "Ask the system administrator to add the missing card records.",
        )
    live = next((card for card in cards if card.active_key == sevadar.id), None)
    if live is None:
        # Undo leaves a newer Cancelled row; the card the operator knows is the one before it.
        shown = next((c for c in cards if c.status != IdCardStatus.CANCELLED), cards[0])
        label = status_label(IdCardStatus(shown.status).value)
        raise _problem(
            status.HTTP_409_CONFLICT,
            subject,
            f"{subject.card} is {label}",
            f"Open {subject.possessive} profile and choose Reinstate card or Issue new card, "
            "then try again.",
            label,
            "Reinstate or reissue these cards on their profiles.",
        )
    if live.centre_id != centre_id:
        raise _other_centre(db, subject, live.centre_id)
    return live


def _check_selected(db: Session, sevadar_id: str, centre_id: str) -> _Eligible:
    """Check one selected sevadar; raises CardProblem and writes nothing."""
    sevadar = db.get(Sevadar, sevadar_id)
    missing = _problem(
        status.HTTP_404_NOT_FOUND,
        CardSubject(None, None, None),
        "a selected sevadar no longer exists",
        "Refresh the page, then try again.",
        "no longer exists",
        "Refresh the page.",
    )
    if sevadar is None:
        raise missing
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
        raise missing
    subject = CardSubject(centre_row[3], centre_row[4], sevadar.card_id)
    if centre_row[0] != centre_id:
        raise _other_centre(db, subject, centre_row[0])
    if centre_row[1] != "ACTIVE" or sevadar.status.value != "Active":
        raise _problem(
            status.HTTP_409_CONFLICT,
            subject,
            f"{subject.label} is not Active",
            f"Change {subject.possessive} status to Active on the profile, then try again.",
            "not Active",
            "Remove these cards from your selection.",
        )
    live = _live_card_or_refuse(db, sevadar, centre_id, subject)
    return _Eligible(sevadar=sevadar, centre_row=centre_row, live=live, subject=subject)


def _print_refusal(action: str, problems: list[CardProblem], total: int) -> HTTPException:
    """One selected card reads as a single refusal; several read as a list of cards."""
    if total == 1:
        return HTTPException(
            status_code=problems[0].status_code, detail=problems[0].single_text(action)
        )
    conflict = any(p.status_code == status.HTTP_409_CONFLICT for p in problems)
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT if conflict else problems[0].status_code,
        detail=problems_text(action, problems, total, NOTHING_PRINTED),
    )


def _eligible_sevadars(
    db: Session, sevadar_ids: list[str], centre_id: str, action: str
) -> list[_Eligible]:
    eligible: list[_Eligible] = []
    problems: list[CardProblem] = []
    for sevadar_id in sevadar_ids:
        try:
            eligible.append(_check_selected(db, sevadar_id, centre_id))
        except CardProblem as problem:
            problems.append(problem)
    if problems:
        raise _print_refusal(action, problems, len(sevadar_ids))
    return eligible


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _check_request(
    action: str,
    sevadar_ids: list[str],
    *,
    placeholder_ids: set[str],
    placeholder_reason: str | None,
    allow_placeholder: bool,
) -> None:
    if not sevadar_ids:
        raise _unprocessable(
            refusal(
                action, "no sevadars are selected", "Select at least one sevadar, then try again."
            )
        )
    if len(sevadar_ids) > MAX_PAPER_PRINT_BATCH:
        raise _unprocessable(
            refusal(
                action,
                f"{len(sevadar_ids)} sevadars are selected and the limit is "
                f"{MAX_PAPER_PRINT_BATCH} cards at a time",
                f"Select {MAX_PAPER_PRINT_BATCH} or fewer, then try again.",
            )
        )
    if placeholder_ids - set(sevadar_ids):
        raise _unprocessable(
            refusal(
                action,
                "a placeholder photo is chosen for a sevadar who is not selected",
                "Remove that placeholder choice, then try again.",
            )
        )
    if placeholder_ids and not allow_placeholder:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=refusal(
                action,
                "your role does not allow placeholder photos",
                "Ask the system administrator to let your role use placeholder photos, "
                "or add real photos on the profiles, then try again.",
            ),
        )
    if placeholder_ids and not (placeholder_reason or "").strip():
        raise _unprocessable(
            refusal(
                action,
                "no reason was typed for using placeholder photos",
                "Type the reason, then try again.",
            )
        )


def _check_centre(db: Session, centre_id: str, template: ApprovedTemplate, action: str) -> Centre:
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                action, "the centre no longer exists", "Refresh the page, then try again."
            ),
        )
    if not centre.name.strip() or not template.sos_label.strip():
        raise _unprocessable(
            refusal(
                action,
                "the centre name or the SOS label is missing from the card template",
                "Ask the system administrator to add it, then try again.",
            )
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
        raise _unprocessable(
            refusal(
                action,
                f"the centre's return address is incomplete ({str(exc).rstrip('.')})",
                "Ask the system administrator to complete the address of the centre, "
                "then try again.",
            )
        ) from exc
    return centre


def _qr_for_print(
    db: Session, *, item: _Eligible, centre_id: str, actor_id: str, action: str
) -> tuple[str, str]:
    """The QR token and credential id to print: the active one, or a newly issued one."""
    sevadar_id = item.sevadar.id
    active_credential = active_qr_credential_for_print(
        db, sevadar_id=sevadar_id, centre_id=centre_id
    )
    bound_card = (
        db.exec(select(IdCard).where(IdCard.qr_credential_id == active_credential.id)).first()
        if active_credential is not None
        else None
    )
    if active_credential is None or bound_card is None:
        issued_qr = issue_qr_credential(
            db, sevadar_id=sevadar_id, centre_id=centre_id, actor_id=actor_id
        )
        return issued_qr.token, issued_qr.credential.id
    batch_item = db.exec(
        select(IdCardBatchItem)
        .where(IdCardBatchItem.card_id == bound_card.id)
        .order_by(
            col(IdCardBatchItem.created_at).desc(),
            col(IdCardBatchItem.print_order).desc(),
        )
    ).first()
    snapshot_token = batch_item.qr_token_ciphertext if batch_item is not None else None
    if snapshot_token and active_credential.id_qr_code != snapshot_token:
        raise _conflict(
            refusal(
                action,
                f"the QR code saved for {item.subject.label} does not match the one last printed",
                "Ask the system administrator to check the QR code of this card, then try again.",
            )
        )
    # No batch history (e.g. SIMS v1 migrated card): reuse the credential token for reprinting.
    return active_credential.id_qr_code, active_credential.id


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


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
    action: str = PDF_ACTION,
) -> PreparedPrintBatch:
    requested_placeholder_ids = set(placeholder_sevadar_ids or [])
    _check_request(
        action,
        sevadar_ids,
        placeholder_ids=requested_placeholder_ids,
        placeholder_reason=placeholder_reason,
        allow_placeholder=allow_placeholder,
    )
    template = get_approved_template()
    centre = db.get(Centre, centre_id)
    if centre is not None:
        _lock_centre_for_batch(db, centre)
    centre = _check_centre(db, centre_id, template, action)

    ordered_ids = list(dict.fromkeys(sevadar_ids))
    eligible = _eligible_sevadars(db, ordered_ids, centre_id, action)

    skipped_missing_photo = 0
    placeholder_count = 0
    photo_bytes_total = 0
    cards: list[PreparedPrintCard] = []
    excluded_sevadar_ids: list[str] = []
    missing_photo: list[CardProblem] = []
    for item in eligible:
        sevadar, centre_row, live, subject = item.sevadar, item.centre_row, item.live, item.subject
        sevadar_id = sevadar.id
        real_photo_bytes, real_photo_suffix = _load_card_print_bytes(db, centre_row[5])
        use_placeholder = sevadar_id in requested_placeholder_ids
        if use_placeholder:
            if real_photo_bytes:
                raise _print_refusal(
                    action,
                    [
                        _problem(
                            status.HTTP_409_CONFLICT,
                            subject,
                            f"{subject.label} already has a profile photo, so a placeholder "
                            "photo cannot be used",
                            f"Remove the placeholder choice for {subject.name}, then try again.",
                            "already has a profile photo",
                            "Remove the placeholder choice for these sevadars.",
                        )
                    ],
                    len(ordered_ids),
                )
            photo_source = source_for_gender(centre_row[6])
            photo_bytes, photo_suffix = _load_photo_for_source(
                db,
                photo_file_id=centre_row[5],
                gender=centre_row[6],
                photo_source=photo_source,
                action=action,
            )
            placeholder_count += 1
        else:
            photo_source = "PHOTO"
            photo_bytes, photo_suffix = real_photo_bytes, real_photo_suffix
        if require_photo and not photo_bytes:
            skipped_missing_photo += 1
            excluded_sevadar_ids.append(sevadar_id)
            missing_photo.append(
                _problem(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    subject,
                    f"{subject.label} has no profile photo",
                    "Add a photo on the profile, or choose a placeholder photo, then try again.",
                    "no profile photo",
                    "Add photos on the profiles, or choose placeholder photos.",
                )
            )
            continue
        photo_bytes_total += len(photo_bytes or b"")
        if photo_bytes_total > MAX_PRINT_PHOTO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=refusal(
                    action,
                    "the selected photos are too large to print together",
                    "Select fewer cards, then try again.",
                ),
            )

        qr_token, qr_credential_id = _qr_for_print(
            db, item=item, centre_id=centre_id, actor_id=actor_id, action=action
        )

        live.qr_credential_id = qr_credential_id
        live.updated_by = actor_id
        db.add(live)
        db.flush()
        card_id = live.id
        assert sevadar.card_id is not None
        card_code = sevadar.card_id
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
        raise _print_refusal(action, missing_photo, len(ordered_ids))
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
        batch_number=batch_number
        or _next_batch_number(db, prepared.centre, ACTION_FOR_FORMAT[output_format]),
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
        action=PDF_ACTION,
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
            detail=render_problem(PDF_ACTION, str(exc)),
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
