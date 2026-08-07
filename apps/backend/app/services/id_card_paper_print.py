"""Paper Print (PDF) batch — Plan 08 Package 2b-paper / Decision 021.

Eligible filter: sevadars with no live register card. Render issues DRAFT cards,
refreshes QR into the PDF snapshot, streams PDF. Does **not** mark PRINTED.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.sql import cast_text_expr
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
    PaperPrintCandidate,
    PaperPrintCandidateList,
)
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services import id_cards as id_card_service
from app.services.files import open_file
from app.services.files import photo_url as _photo_url
from app.services.headshots import ensure_headshot_derivatives
from app.services.id_card_paper_pdf import (
    PaperCardRenderInput,
    generate_paper_print_pdf_bytes,
    return_address_for_centre,
)
from app.services.identifiers import current_human_references
from app.services.qr_credentials import issue_qr_credential
from app.storage import get_storage

MAX_PAPER_PRINT_BATCH = 500


@dataclass(frozen=True)
class PaperPrintRenderResult:
    pdf_bytes: bytes
    batch: IdCardBatch
    card_ids: list[str]
    skipped_missing_photo: int
    filename: str


def _centre_state_value(centre: Centre) -> str | None:
    if centre.state is None:
        return None
    return centre.state.value if hasattr(centre.state, "value") else str(centre.state)


def list_paper_print_candidates(
    db: Session,
    *,
    centre_id: str,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> PaperPrintCandidateList:
    params: dict = {"centre_id": centre_id, "lim": limit, "off": offset}
    where = [
        "m.centre_id = :centre_id",
        "m.deleted_at IS NULL",
        "m.status = 'ACTIVE'",
        "sd.deleted_at IS NULL",
        "sd.status = 'ACTIVE'",
        "NOT EXISTS (SELECT 1 FROM id_card c WHERE c.active_key = sd.id)",
    ]
    if q:
        where.append(
            "(m.first_name LIKE :q OR m.last_name LIKE :q "
            f"OR {cast_text_expr('sd.legacy_sevadar_id', db)} LIKE :q OR EXISTS ("
            "SELECT 1 FROM external_identifier_alias alias "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.entity_uuid = sd.id "
            "AND alias.identifier_type = 'HUMAN_REF' "
            "AND alias.valid_from <= CURRENT_TIMESTAMP "
            "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
            "AND alias.external_id LIKE :q))"
        )
        params["q"] = f"%{q.strip()}%"
    where_sql = " AND ".join(where)
    total = db.execute(
        text(
            "SELECT COUNT(*) FROM sevadar sd "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"WHERE {where_sql}"
        ),
        params,
    ).scalar_one()
    rows = db.execute(
        text(
            "SELECT sd.id, m.first_name, m.last_name, sd.legacy_sevadar_id, m.photo_file_id, "
            "EXISTS ("
            "  SELECT 1 FROM qr_credential q "
            "  WHERE q.sevadar_id = sd.id AND q.status = 'ACTIVE'"
            ") AS has_qr "
            "FROM sevadar sd "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"WHERE {where_sql} "
            "ORDER BY m.last_name, m.first_name, sd.id "
            "LIMIT :lim OFFSET :off"
        ),
        params,
    ).all()
    sevadar_refs = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[row[0] for row in rows],
    )
    items = [
        PaperPrintCandidate(
            sevadar_id=row[0],
            sevadar_human_ref=sevadar_refs.get(row[0]),
            first_name=row[1],
            last_name=row[2],
            legacy_sevadar_id=row[3],
            photo_url=_photo_url(row[4]),
            has_photo=bool(row[4]),
            has_active_qr=bool(row[5]),
        )
        for row in rows
    ]
    return PaperPrintCandidateList(total=int(total), items=items)


def _next_batch_number(db: Session, centre: Centre) -> str:
    db.exec(select(Centre.id).where(Centre.id == centre.id).with_for_update()).first()
    today = utc_now().strftime("%Y%m%d")
    prefix = f"{centre.code}-ID-{today}-"
    existing = db.exec(
        select(IdCardBatch)
        .where(
            IdCardBatch.centre_id == centre.id,
            col(IdCardBatch.batch_number).like(f"{prefix}%"),
        )
        .order_by(col(IdCardBatch.batch_number).desc())
    ).first()
    seq = 1
    if existing is not None:
        try:
            seq = int(existing.batch_number.rsplit("-", 1)[-1]) + 1
        except ValueError:
            seq = 1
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
    if derivative is None:
        try:
            ensure_headshot_derivatives(db, master, commit=False)
        except Exception:
            derivative = None
        else:
            derivative = db.exec(
                select(File).where(
                    File.source_file_id == photo_file_id,
                    File.variant == "card_print",
                    col(File.deleted_at).is_(None),
                )
            ).first()
    target = derivative or master
    try:
        stream, _ = open_file(target)
        with stream:
            data = stream.read()
    except Exception:
        storage = get_storage()
        if not storage.exists(target.storage_key):
            return None, ".jpg"
        with storage.open(target.storage_key) as stream:
            data = stream.read()
    suffix = ".jpg"
    name = (target.original_filename or target.storage_key or "").lower()
    for ext in (".png", ".webp", ".jpeg", ".jpg"):
        if name.endswith(ext):
            suffix = ".jpg" if ext == ".jpeg" else ext
            break
    return data, suffix


def render_paper_print(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
    actor_id: str,
    require_photo: bool = True,
) -> PaperPrintRenderResult:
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
    seen: set[str] = set()
    ordered_ids: list[str] = []
    for sid in sevadar_ids:
        if sid not in seen:
            seen.add(sid)
            ordered_ids.append(sid)

    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")

    skipped_missing_photo = 0
    render_inputs: list[PaperCardRenderInput] = []
    card_ids: list[str] = []
    item_rows: list[tuple[str, str, int]] = []

    for order, sevadar_id in enumerate(ordered_ids, start=1):
        sevadar = db.get(Sevadar, sevadar_id)
        if sevadar is None or sevadar.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sevadar not found: {sevadar_id}",
            )
        centre_row = db.execute(
            text(
                "SELECT centre_id, first_name, last_name, photo_file_id FROM sangat WHERE id = :sid"
            ),
            {"sid": sevadar.sangat_id},
        ).first()
        if centre_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sangat person not found",
            )
        if centre_row[0] != centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="All selected sevadars must belong to the requested centre.",
            )
        live = db.exec(select(IdCard).where(IdCard.active_key == sevadar_id)).first()
        if live is not None:
            live_code = id_card_service.display_card_code(
                live.card_code,
                human_reference=current_human_references(
                    db, entity_type="sevadar", entity_uuids=[sevadar.id]
                ).get(sevadar.id),
                legacy_id=sevadar.legacy_sevadar_id,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Sevadar already has a live ID card ({live_code}). "
                    "Revoke, void or replace it before reprinting."
                ),
            )

        photo_bytes, photo_suffix = _load_card_print_bytes(db, centre_row[3])
        if require_photo and not photo_bytes:
            skipped_missing_photo += 1
            continue

        issued_qr = issue_qr_credential(
            db,
            sevadar_id=sevadar_id,
            centre_id=centre_id,
            actor_id=actor_id,
        )
        detail = id_card_service.issue_id_card(
            db,
            body=IdCardCreate(
                sevadar_id=sevadar_id,
                qr_credential_id=issued_qr.credential.id,
                initial_status=IdCardStatus.DRAFT,
                comments="Paper Print (PDF) batch",
            ),
            actor_id=actor_id,
            source=IdCardEventSource.API,
            commit=False,
        )
        first = (centre_row[1] or "").strip()
        last = (centre_row[2] or "").strip()
        name = f"{first} {last}".strip() or "Sevadar"
        render_inputs.append(
            PaperCardRenderInput(
                card_code=detail.card_code,
                sevadar_name=name,
                centre_name=centre.name,
                qr_token=issued_qr.token,
                photo_bytes=photo_bytes,
                photo_suffix=photo_suffix,
            )
        )
        card_ids.append(detail.id)
        item_rows.append((detail.id, sevadar_id, order))

    if not render_inputs:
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

    addr = return_address_for_centre(
        street_address=centre.street_address,
        suburb=centre.suburb,
        state=_centre_state_value(centre),
        postcode=centre.postcode,
    )
    pdf_bytes = generate_paper_print_pdf_bytes(render_inputs, return_address_lines=addr)
    checksum = hashlib.sha256(pdf_bytes).hexdigest()
    selection_hash = hashlib.sha256(
        ("|".join(sid for _, sid, _ in item_rows)).encode("utf-8")
    ).hexdigest()

    batch = IdCardBatch(
        centre_id=centre_id,
        batch_number=_next_batch_number(db, centre),
        status=IdCardBatchStatus.OUTPUT_GENERATED,
        output_format=IdCardOutputFormat.PAPER_PDF,
        item_count=len(render_inputs),
        warning_count=skipped_missing_photo,
        output_checksum=checksum,
        selection_snapshot_hash=selection_hash,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(batch)
    db.flush()
    for card_id, sevadar_id, order in item_rows:
        db.add(
            IdCardBatchItem(
                batch_id=batch.id,
                card_id=card_id,
                sevadar_id=sevadar_id,
                print_order=order,
                validation_state="OK",
                created_by=actor_id,
                updated_by=actor_id,
            )
        )

    audit_service.record_registered(
        db,
        action="id_card.paper_print.render",
        entity_type="id_card_batch",
        entity_id=batch.id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="output_format",
        old_value=None,
        new_value={
            "format": IdCardOutputFormat.PAPER_PDF.value,
            "items": len(render_inputs),
            "checksum": checksum,
            "skipped_missing_photo": skipped_missing_photo,
        },
    )
    db.commit()
    db.refresh(batch)

    fname = f"{batch.batch_number}-paper-print.pdf"
    return PaperPrintRenderResult(
        pdf_bytes=pdf_bytes,
        batch=batch,
        card_ids=card_ids,
        skipped_missing_photo=skipped_missing_photo,
        filename=fname,
    )
