"""Paper Print (PDF) batch — Plan 08 Package 2b-paper / Decision 021.

Eligible filter: sevadars with no card or an unprinted DRAFT/READY card. Render
issues or refreshes a QR into the output snapshot and streams the result.
Successful download advances DRAFT cards to READY ("output downloaded — ready
for physical print"). It never auto-marks cards PRINTED (Decision 021).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from base64 import urlsafe_b64encode
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status
from PIL import Image
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.sql import cast_text_expr
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.file import File
from app.models.id_card import (
    LIVE_ID_CARD_STATUSES,
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardBatchRead,
    IdCardBatchStatus,
    IdCardCreate,
    IdCardEventSource,
    IdCardOutputFormat,
    IdCardStatus,
    IdCardTemplate,
    IdCardTransition,
    PaperPrintCandidate,
    PaperPrintCandidateList,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services import id_cards as id_card_service
from app.services.files import photo_url as _photo_url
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
from app.services.identifiers import current_human_references
from app.services.qr_credentials import active_opaque_qr_credential, issue_qr_credential
from app.services.qr_payload import check_in_url, public_app_origin
from app.storage import get_storage

MAX_PAPER_PRINT_BATCH = 500
MAX_PRINT_PHOTO_BYTES = 128 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000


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


def get_approved_template(db: Session, *, centre_id: str) -> IdCardTemplate:
    templates = db.exec(
        select(IdCardTemplate)
        .where(
            IdCardTemplate.centre_id == centre_id,
            IdCardTemplate.template_key == "PERMANENT",
            IdCardTemplate.is_approved.is_(True),
            IdCardTemplate.is_active.is_(True),
        )
        .order_by(col(IdCardTemplate.version).desc())
    ).all()
    if not templates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No approved ID-card template is configured for this centre.",
        )
    return max(templates, key=_template_version_key)


def validate_paper_print_preflight(db: Session, *, centre_id: str) -> None:
    """Validate centre and approved template without creating card records."""
    from app.services.id_card_badgy import validate_template_fields

    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    template = get_approved_template(db, centre_id=centre_id)
    try:
        validate_template_fields(template)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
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


def _template_version_key(template: IdCardTemplate) -> tuple[int, int | str]:
    match = re.fullmatch(r"v?(\d+)", template.version.strip(), re.IGNORECASE)
    if match:
        return (1, int(match.group(1)))
    return (0, template.version)


def template_snapshot_hash(template: IdCardTemplate) -> str:
    snapshot = {
        "centre_id": template.centre_id,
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


def _qr_token_cipher() -> Fernet:
    key = urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def _encrypt_qr_token(token: str) -> str:
    return _qr_token_cipher().encrypt(token.encode("utf-8")).decode("ascii")


def _decrypt_qr_token(ciphertext: str) -> str:
    try:
        return _qr_token_cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stored QR snapshot cannot be reused.",
        ) from exc



def qr_payload_from_snapshot(ciphertext: str) -> str:
    return check_in_url(_decrypt_qr_token(ciphertext))

def create_default_template(
    db: Session,
    *,
    centre_id: str,
    actor_id: str,
) -> IdCardTemplate:
    template = IdCardTemplate(
        centre_id=centre_id,
        template_key="PERMANENT",
        version="v1",
        sos_label="SOS",
        return_address_label="If lost/found, please return to:",
        badgy_barcode_template="{token}",
        badgy_local_root=r"C:\SIMS-CardPrint",
        card_id_column="Text5",
        is_approved=True,
        is_active=True,
        approved_by=actor_id,
        approved_at=utc_now(),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(template)
    return template


def list_paper_print_candidates(
    db: Session,
    *,
    centre_id: str,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> PaperPrintCandidateList:
    params: dict = {
        "centre_id": centre_id,
        "lim": limit,
        "off": offset,
    }
    where = [
        "m.centre_id = :centre_id",
        "m.status = 'ACTIVE'",
        "sd.status = 'Active'",
        "("
        "NOT EXISTS (SELECT 1 FROM id_card c WHERE c.active_key = sd.id) "
        "OR EXISTS ("
        "SELECT 1 FROM id_card c "
        "WHERE c.active_key = sd.id AND c.centre_id = :centre_id "
        "AND c.status IN ('DRAFT', 'READY') "
        "AND NOT EXISTS (SELECT 1 FROM id_card_batch_item i WHERE i.card_id = c.id)"
        ")"
        ")",
    ]
    if q:
        where.append(
            "(m.first_name LIKE :q OR m.last_name LIKE :q "
            f"OR {cast_text_expr('sd.simsv1_sevadar_id', db)} LIKE :q "
            "OR sd.simsv1_card_id LIKE :q OR EXISTS ("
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
            "SELECT sd.id, m.first_name, m.last_name, sd.simsv1_sevadar_id, "
            "sd.simsv1_card_id, sd.photo_file_id, "
            "m.gender, "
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
            gender=str(row[6]) if row[6] is not None else None,
            simsv1_sevadar_id=row[3],
            simsv1_card_id=row[4],
            photo_url=_photo_url(row[5]),
            has_photo=bool(row[5]),
            has_active_qr=bool(row[7]),
        )
        for row in rows
    ]
    return PaperPrintCandidateList(total=int(total), items=items)


def preflight_paper_print_selection(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
) -> list[dict[str, object]]:
    """Check selected card inputs without issuing QR or card records."""
    if not sevadar_ids:
        return []
    keys = [f"sid{i}" for i in range(len(sevadar_ids))]
    rows = db.execute(
        text(
            "SELECT sd.id, sd.status, NULL, m.centre_id, m.status, NULL, sd.photo_file_id, "
            "EXISTS (SELECT 1 FROM qr_credential q "
            "WHERE q.sevadar_id = sd.id AND q.status = 'ACTIVE'), "
            "(SELECT q.id FROM qr_credential q WHERE q.sevadar_id = sd.id "
            "ORDER BY q.updated_at DESC LIMIT 1), "
            "(SELECT q.expires_at FROM qr_credential q WHERE q.sevadar_id = sd.id "
            "ORDER BY q.updated_at DESC LIMIT 1), "
            "(SELECT q.updated_at FROM qr_credential q WHERE q.sevadar_id = sd.id "
            "ORDER BY q.updated_at DESC LIMIT 1), "
            "c.centre_id, c.status, EXISTS (SELECT 1 FROM id_card_batch_item bi "
            "WHERE bi.card_id = c.id), m.first_name, m.last_name, m.gender, "
            "sd.updated_at, m.updated_at, c.updated_at "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "LEFT JOIN id_card c ON c.active_key = sd.id "
            "WHERE sd.id IN (" + ",".join(f":{key}" for key in keys) + ")"
        ),
        dict(zip(keys, sevadar_ids, strict=True)),
    ).all()
    by_id = {row[0]: row for row in rows}
    result: list[dict[str, object]] = []
    photo_bytes_total = 0
    for sevadar_id in sevadar_ids:
        row = by_id.get(sevadar_id)
        if row is None:
            result.append({"sevadar_id": sevadar_id, "eligible": False, "reason": "not_found"})
            continue
        reason: str | None = None
        photo_bytes: bytes | None = None
        if row[3] != centre_id:
            reason = "not_accessible"
        elif row[2] is not None or row[5] is not None:
            reason = "deleted"
        elif (
            str(getattr(row[1], "value", row[1])).lower() != "active"
            or str(getattr(row[4], "value", row[4])).upper() != "ACTIVE"
        ):
            reason = "not_active"
        elif row[11] not in (None, centre_id):
            reason = "card_other_centre"
        elif row[12] not in (None, "DRAFT", "READY") or row[13]:
            reason = "already_generated"
        else:
            photo_bytes, _ = _load_card_print_bytes(db, row[6])
            if not photo_bytes:
                reason = "missing_photo"
            elif photo_bytes_total + len(photo_bytes) > MAX_PRINT_PHOTO_BYTES:
                reason = "photo_bytes_limit"
            else:
                photo_bytes_total += len(photo_bytes)
        photo_checksum = hashlib.sha256(photo_bytes).hexdigest() if photo_bytes else None
        result.append(
            {
                "sevadar_id": sevadar_id,
                "eligible": reason is None,
                "reason": reason or "",
                "has_active_qr": bool(row[7]),
                "photo_checksum": photo_checksum,
                "source_fields": [str(row[index]) for index in range(8, 20)],
            }
        )
    return result


def paper_print_selection_revision(
    db: Session,
    *,
    centre_id: str,
    sevadar_ids: list[str],
    preflight: list[dict[str, object]] | None = None,
) -> str:
    if preflight is None:
        preflight = preflight_paper_print_selection(
            db,
            centre_id=centre_id,
            sevadar_ids=sevadar_ids,
        )
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    template = get_approved_template(db, centre_id=centre_id)
    payload = {
        "centre_id": centre_id,
        "centre": {key: str(value) for key, value in centre.model_dump().items()},
        "qr_origin": public_app_origin(),
        "template": template_snapshot_hash(template),
        "items": preflight,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def list_print_batches(
    db: Session,
    *,
    centre_id: str,
    limit: int = 20,
) -> list[IdCardBatchRead]:
    batches = db.exec(
        select(IdCardBatch)
        .where(
            IdCardBatch.centre_id == centre_id,
            IdCardBatch.status == IdCardBatchStatus.OUTPUT_GENERATED,
        )
        .order_by(col(IdCardBatch.created_at).desc())
        .limit(limit)
    ).all()
    result: list[IdCardBatchRead] = []
    for batch in batches:
        try:
            snapshot = json.loads(batch.selection_snapshot or "{}")
        except TypeError, ValueError, json.JSONDecodeError:
            snapshot = {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        selected = snapshot.get("selected_sevadar_ids", [])
        placeholders = snapshot.get("placeholder_sevadar_ids", [])
        result.append(
            IdCardBatchRead(
                id=batch.id,
                centre_id=batch.centre_id,
                batch_number=batch.batch_number,
                status=batch.status,
                output_format=batch.output_format,
                item_count=batch.item_count,
                warning_count=batch.warning_count,
                output_checksum=batch.output_checksum,
                template_version=batch.template_version,
                created_at=batch.created_at,
                selected_sevadar_ids=(
                    [value for value in selected if isinstance(value, str)]
                    if isinstance(selected, list)
                    else []
                ),
                placeholder_sevadar_ids=(
                    [value for value in placeholders if isinstance(value, str)]
                    if isinstance(placeholders, list)
                    else []
                ),
                placeholder_reason=(
                    snapshot.get("placeholder_reason")
                    if isinstance(snapshot.get("placeholder_reason"), str)
                    else None
                ),
            )
        )
    return result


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
    template: IdCardTemplate
    cards: list[PreparedPrintCard]
    skipped_missing_photo: int
    selected_sevadar_ids: list[str]
    excluded_sevadar_ids: list[str]
    placeholder_reason: str | None
    placeholder_count: int


def _prepare_existing_print_batch(
    db: Session,
    *,
    centre_id: str,
    batch_id: str,
    sevadar_ids: list[str],
) -> PreparedPrintBatch:
    source_batch = db.get(IdCardBatch, batch_id)
    if source_batch is None or source_batch.centre_id != centre_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Print batch not found")
    if source_batch.status != IdCardBatchStatus.OUTPUT_GENERATED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only generated print batches can be downloaded again.",
        )
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Print batch centre is unavailable.",
        )
    # Re-generation uses current approved template. Original batch metadata remains
    # immutable, while operators receive current layout fixes and labels.
    template = get_approved_template(db, centre_id=centre_id)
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
    items = db.exec(
        select(IdCardBatchItem)
        .where(IdCardBatchItem.batch_id == source_batch.id)
        .order_by(IdCardBatchItem.print_order)
    ).all()
    requested_ids = list(dict.fromkeys(sevadar_ids))
    item_ids = [item.sevadar_id for item in items]
    try:
        stored_selection = json.loads(source_batch.selection_snapshot or "")
        stored_selected_ids = stored_selection["selected_sevadar_ids"]
        stored_excluded_ids = stored_selection["excluded_missing_photo"]
        stored_placeholder_reason = stored_selection.get("placeholder_reason")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source print batch selection snapshot is unavailable.",
        ) from exc
    if (
        not isinstance(stored_selected_ids, list)
        or not isinstance(stored_excluded_ids, list)
        or not all(isinstance(value, str) for value in stored_selected_ids + stored_excluded_ids)
        or requested_ids != stored_selected_ids
        or item_ids != [value for value in stored_selected_ids if value not in stored_excluded_ids]
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Selected sevadars do not match the source print batch.",
        )
    stored_qr_origin = stored_selection.get("qr_origin")
    # Legacy batches stored raw tokens only; re-render upgrades them to the
    # current canonical URL and keeps subsequent outputs consistent.
    if stored_qr_origin is not None and stored_qr_origin != public_app_origin():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source print batch QR origin has changed and cannot be reused.",
        )

    cards: list[PreparedPrintCard] = []
    photo_bytes_total = 0
    for item in items:
        if not item.qr_token_ciphertext:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source print batch cannot reproduce its QR snapshot.",
            )
        card = db.get(IdCard, item.card_id)
        sevadar = db.get(Sevadar, item.sevadar_id)
        if card is None or sevadar is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source print batch item is unavailable.",
            )
        credential = db.get(QrCredential, card.qr_credential_id) if card.qr_credential_id else None
        if (
            card.active_key != sevadar.id
            or card.status not in LIVE_ID_CARD_STATUSES
            or card.status == IdCardStatus.DAMAGED
            or credential is None
            or credential.kind != QrCredentialKind.OPAQUE
            or credential.status != QrCredentialStatus.ACTIVE
            or (credential.expires_at is not None and credential.expires_at <= utc_now())
            or credential.sevadar_id != sevadar.id
            or credential.centre_id != centre_id
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source print batch card or QR credential is no longer live.",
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
        if (
            centre_row is None
            or centre_row[0] != centre_id
            or centre_row[1] != "ACTIVE"
            or sevadar.status.value != "Active"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source print batch item is outside the requested centre.",
            )
        photo_source = item.photo_source or "PHOTO"
        photo_bytes, photo_suffix = _load_photo_for_source(
            db,
            photo_file_id=centre_row[5],
            gender=centre_row[6],
            photo_source=photo_source,
        )
        if not photo_bytes:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source print batch photo is unavailable.",
            )
        photo_bytes_total += len(photo_bytes)
        if photo_bytes_total > MAX_PRINT_PHOTO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Source print batch photos exceed the batch size limit.",
            )
        name = f"{(centre_row[3] or '').strip()} {(centre_row[4] or '').strip()}".strip()
        qr_token = _decrypt_qr_token(item.qr_token_ciphertext)
        cards.append(
            PreparedPrintCard(
                card_id=card.id,
                sevadar_id=sevadar.id,
                print_order=item.print_order,
                card_code=card.card_code,
                sevadar_name=name or "Sevadar",
                centre_name=centre.name,
                qr_token=qr_token,
                qr_payload=check_in_url(qr_token),
                photo_bytes=photo_bytes,
                photo_suffix=photo_suffix,
                photo_source=photo_source,
            )
        )
    prepared = PreparedPrintBatch(
        centre=centre,
        template=template,
        cards=cards,
        skipped_missing_photo=len(stored_excluded_ids),
        selected_sevadar_ids=stored_selected_ids,
        excluded_sevadar_ids=stored_excluded_ids,
        placeholder_reason=stored_placeholder_reason,
        placeholder_count=sum(card.photo_source != "PHOTO" for card in cards),
    )
    if source_batch.selection_snapshot_hash is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source print batch was invalidated by person deletion and cannot be reused.",
        )
    if source_batch.selection_snapshot_hash != selection_snapshot_hash(prepared):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source print batch data has changed and cannot be reused.",
        )
    return prepared


def prepare_print_batch(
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
    if batch_id:
        prepared = _prepare_existing_print_batch(
            db,
            centre_id=centre_id,
            batch_id=batch_id,
            sevadar_ids=sevadar_ids,
        )
        if any(card.photo_source != "PHOTO" for card in prepared.cards) and not allow_placeholder:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="id_cards.placeholder_photo.approve is required for placeholder photos.",
            )
        return prepared

    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    _lock_centre_for_batch(db, centre)
    template = get_approved_template(db, centre_id=centre_id)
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
        existing_batch_item = (
            db.exec(select(IdCardBatchItem).where(IdCardBatchItem.card_id == live.id)).first()
            if live is not None
            else None
        )
        if live is not None and (
            live.status not in {IdCardStatus.DRAFT, IdCardStatus.READY}
            or existing_batch_item is not None
        ):
            live_code = id_card_service.display_card_code(
                live.card_code,
                human_reference=current_human_references(
                    db, entity_type="sevadar", entity_uuids=[sevadar.id]
                ).get(sevadar.id),
                simsv1_sevadar_id=sevadar.simsv1_sevadar_id,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Sevadar already has a completed ID-card output ({live_code}). "
                    "Reuse its original print batch or replace the card."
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
        if active_credential is not None:
            bound_card = db.exec(
                select(IdCard).where(IdCard.qr_credential_id == active_credential.id)
            ).first()
            if bound_card is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Active QR credential is bound to a card that has no printable "
                        "QR snapshot."
                    ),
                )
        issued_qr = issue_qr_credential(
            db,
            sevadar_id=sevadar_id,
            centre_id=centre_id,
            actor_id=actor_id,
        )
        if live is None:
            detail = id_card_service.issue_id_card(
                db,
                body=IdCardCreate(
                    sevadar_id=sevadar_id,
                    qr_credential_id=issued_qr.credential.id,
                    initial_status=IdCardStatus.DRAFT,
                    comments="ID-card output batch",
                ),
                actor_id=actor_id,
                source=IdCardEventSource.API,
                commit=False,
            )
            card_id = detail.id
            card_code = detail.card_code
        else:
            live.qr_credential_id = issued_qr.credential.id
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
                qr_token=issued_qr.token,
                qr_payload=check_in_url(issued_qr.token),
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
        template_id=prepared.template.id,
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
                qr_token_ciphertext=_encrypt_qr_token(card.qr_token),
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        # Download advances DRAFT → READY so the register shows "output
        # downloaded / ready to physically print". PRINTED stays an explicit
        # operator confirmation after the physical job (Decision 021).
        live_card = db.get(IdCard, card.card_id)
        if live_card is not None and live_card.status == IdCardStatus.DRAFT:
            id_card_service.transition_id_card(
                db,
                card_id=card.card_id,
                body=IdCardTransition(
                    to_status=IdCardStatus.READY,
                    reason="Print output downloaded",
                ),
                actor_id=actor_id,
                allow_revoke=False,
                source=IdCardEventSource.SYSTEM,
                commit=False,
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
            "template_id": prepared.template.id,
            "template_version": prepared.template.version,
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
    batch_id: str | None = None,
    placeholder_sevadar_ids: list[str] | None = None,
    placeholder_reason: str | None = None,
    allow_placeholder: bool = False,
    expected_selection_revision: str | None = None,
) -> PaperPrintRenderResult:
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
