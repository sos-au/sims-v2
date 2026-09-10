"""File ingest / serve / lifecycle service.

Centralises validation, image normalization (the security + compression step),
storage writes, and the DB-row-as-source-of-truth discipline that keeps the blob
store free of orphans.

Ingest order is blob-then-row with a compensating delete, so a failed DB write
never leaves an orphan; a GC sweep (purge_files) cleans up anything that slips
through plus soft-deleted files past their grace period.
"""

from __future__ import annotations

import hashlib
import io
import logging
from datetime import timedelta

from fastapi import HTTPException, status
from PIL import Image, ImageOps
from sqlalchemy import text
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import utc_now, utc_now_naive
from app.models.base import new_uuid
from app.models.file import File
from app.services.headshots import ensure_headshot_derivatives
from app.storage import get_storage

# Allowlist of decodable image formats. MPO is a multi-frame JPEG (some phones);
# convert("RGB") takes the primary frame, so it normalizes to a plain JPEG.
_ALLOWED_IMAGE = {"JPEG", "PNG", "WEBP", "MPO"}
_HEADSHOT_SIZE = (800, 1000)  # v1 canonical 4:5 master, fixed for card/profile use
_MIN_HEADSHOT_SIZE = (400, 500)
_JPEG_QUALITY = 85
_MAX_PIXELS = 40_000_000  # ~40 Mpx hard cap (decompression-bomb guard, checked pre-decode)

# Belt-and-suspenders: also cap Pillow's process-global bomb threshold. A small
# compressed file (PNG/WEBP compress flat rasters >1000:1) can declare a
# multi-gigapixel canvas; we reject on declared dimensions before decoding.
Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
logger = logging.getLogger(__name__)


def _validate_and_normalize_image(
    raw: bytes,
    *,
    x: float = 0,
    y: float = 0,
    width: float = 1,
    height: float = 1,
) -> tuple[bytes, str, str]:
    """Validate by decoding (not by trusting the client), then re-encode.

    Re-encoding strips EXIF (incl. GPS/PII), applies EXIF orientation, maps the
    normalised crop rectangle, and emits a clean JPEG. Returns
    (bytes, mime, ext).
    """
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — max {settings.MAX_UPLOAD_MB} MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file.")
    if min(x, y, width, height) < 0 or max(x, y, width, height) > 1:
        raise HTTPException(status_code=400, detail="Crop coordinates must be in [0, 1].")
    if width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
        raise HTTPException(status_code=400, detail="Crop rectangle is outside image bounds.")

    # First pass: read header (lazy — no pixel decode yet), bound dimensions BEFORE
    # the expensive verify()/decode, then verify it's a real image.
    try:
        probe = Image.open(io.BytesIO(raw))
        fmt = (probe.format or "").upper()
        source_width, source_height = probe.size
        n_frames = getattr(probe, "n_frames", 1)
        probe.verify()
        orientation = probe.getexif().get(274, 1)
    except Exception:
        raise HTTPException(status_code=400, detail="Not a valid image file.")
    if fmt not in _ALLOWED_IMAGE:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image type ({fmt or 'unknown'}). Use JPEG, PNG, or WEBP.",
        )
    if source_width * source_height > _MAX_PIXELS:
        raise HTTPException(status_code=400, detail="Image dimensions are too large.")
    oriented_width, oriented_height = (
        (source_height, source_width)
        if orientation in {5, 6, 7, 8}
        else (source_width, source_height)
    )
    if oriented_width < _MIN_HEADSHOT_SIZE[0] or oriented_height < _MIN_HEADSHOT_SIZE[1]:
        raise HTTPException(
            status_code=400,
            detail="Image is too small for a headshot; minimum dimensions are 400x500 pixels.",
        )
    has_submitted_crop = (x, y, width, height) != (0, 0, 1, 1)
    if has_submitted_crop:
        crop_width = width * oriented_width
        crop_height = height * oriented_height
        if crop_width < _MIN_HEADSHOT_SIZE[0] or crop_height < _MIN_HEADSHOT_SIZE[1]:
            raise HTTPException(
                status_code=400,
                detail="Crop is too small; minimum dimensions are 400x500 pixels.",
            )
        if abs((crop_width / crop_height) - (4 / 5)) > 0.01:
            raise HTTPException(status_code=400, detail="Crop rectangle must use a 4:5 ratio.")
    # Reject animated (GIF/APNG/animated-WEBP). MPO is multi-frame by design (stereo
    # JPEG) — we intentionally keep its primary frame, so it's exempt.
    if fmt != "MPO" and n_frames and n_frames > 1:
        raise HTTPException(status_code=400, detail="Animated images are not supported.")

    # Second pass: re-open (verify() consumes the image), normalize, re-encode.
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img)  # honour orientation, then drop EXIF
        img = img.convert("RGB")  # flatten alpha/palette for JPEG
        if (x, y, width, height) != (0, 0, 1, 1):
            image_width, image_height = img.size
            img = img.crop(
                (
                    round(x * image_width),
                    round(y * image_height),
                    round((x + width) * image_width),
                    round((y + height) * image_height),
                )
            )
        img = ImageOps.fit(
            img,
            _HEADSHOT_SIZE,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Could not process the image.")
    return out.getvalue(), "image/jpeg", "jpg"


def ingest_image(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    document_type: str,
    raw: bytes,
    original_filename: str | None,
    created_by: str | None,
    x: float = 0,
    y: float = 0,
    width: float = 1,
    height: float = 1,
    commit: bool = True,
) -> File:
    """Validate + normalize an image, store it, and create the authoritative row."""
    data, content_type, ext = _validate_and_normalize_image(
        raw, x=x, y=y, width=width, height=height
    )
    file_id = new_uuid()
    key = f"{entity_id}/{document_type}/{file_id}.{ext}"
    checksum = hashlib.sha256(data).hexdigest()

    storage = get_storage()
    storage.save(key, data, content_type)
    try:
        f = File(
            id=file_id,
            entity_type=entity_type,
            entity_id=entity_id,
            document_type=document_type,
            storage_key=key,
            original_filename=(original_filename or "")[:255] or None,
            content_type=content_type,
            size_bytes=len(data),
            checksum=checksum,
            created_by=created_by,
            updated_by=created_by,
            variant="master",
            image_width=_HEADSHOT_SIZE[0],
            image_height=_HEADSHOT_SIZE[1],
        )
        db.add(f)
        if commit:
            db.commit()
            db.refresh(f)
        else:
            db.flush()
            db.refresh(f)
        return f
    except Exception:
        # Compensate: never leave an orphan blob if the row write fails. Guard the
        # cleanup so a delete error can't mask the original exception.
        db.rollback()
        try:
            storage.delete(key)
        except Exception:
            logger.exception(
                "Failed to remove image blob after row failure", extra={"storage_key": key}
            )
        raise


_ALLOWED_DOCUMENT_EXT = {"pdf", "doc", "docx", "jpg", "jpeg", "png"}
_EXT_CONTENT_TYPE = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}
# Spec 05 / Plan 09b: reject oversized multi-page scans by default.
MAX_DOCUMENT_PDF_PAGES = 50

_MAGIC_SIGNATURES: tuple[tuple[bytes, str, frozenset[str]], ...] = (
    (b"%PDF", "application/pdf", frozenset({"pdf"})),
    (b"\xff\xd8\xff", "image/jpeg", frozenset({"jpg", "jpeg"})),
    (b"\x89PNG\r\n\x1a\n", "image/png", frozenset({"png"})),
    (b"\xd0\xcf\x11\xe0", "application/msword", frozenset({"doc"})),
    (
        b"PK\x03\x04",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        frozenset({"docx"}),
    ),
)


def _sniff_document_content_type(raw: bytes) -> str | None:
    for magic, content_type, _exts in _MAGIC_SIGNATURES:
        if raw.startswith(magic):
            if content_type.endswith("document") or magic == b"PK\x03\x04":
                # DOCX is a ZIP; require the Word document part when claimed later.
                return content_type
            return content_type
    return None


def _count_pdf_pages(raw: bytes) -> int:
    """Count PDF page objects without an external PDF library.

    Matches ``/Type /Page`` (not ``/Pages``). Sufficient for ingest bounds.
    """
    import re

    return len(re.findall(rb"/Type\s*/Page(?!\s*s)\b", raw))


def ingest_document(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    document_type: str,
    raw: bytes,
    original_filename: str | None,
    created_by: str | None,
    commit: bool = True,
) -> File:
    """Store a general document (PDF/Word/scan).

    Validates size, extension allowlist, MIME sniff from bytes, and PDF page
    bounds. Does not re-encode (unlike images).
    """
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — max {settings.MAX_UPLOAD_MB} MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file.")

    name = original_filename or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in _ALLOWED_DOCUMENT_EXT:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type — use PDF, Word, JPG or PNG.",
        )
    expected_type = _EXT_CONTENT_TYPE[ext]
    sniffed = _sniff_document_content_type(raw)
    if sniffed is None:
        raise HTTPException(
            status_code=400,
            detail="Could not determine file content type from bytes.",
        )
    # JPEG/PNG/PDF must match extension. DOC vs DOCX: magic distinguishes OLE vs ZIP.
    if ext in {"pdf", "jpg", "jpeg", "png"}:
        if sniffed != expected_type:
            raise HTTPException(
                status_code=400,
                detail="File content type does not match the file extension.",
            )
    elif ext == "doc":
        if not raw.startswith(b"\xd0\xcf\x11\xe0"):
            raise HTTPException(
                status_code=400,
                detail="File content type does not match the file extension.",
            )
    elif ext == "docx":
        if not raw.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=400,
                detail="File content type does not match the file extension.",
            )
        # Lightweight OOXML check — reject arbitrary ZIPs named .docx.
        if b"word/" not in raw[:8192] and b"word/" not in raw:
            raise HTTPException(
                status_code=400,
                detail="File content type does not match the file extension.",
            )

    content_type = expected_type
    if content_type == "application/pdf":
        pages = _count_pdf_pages(raw)
        if pages > MAX_DOCUMENT_PDF_PAGES:
            raise HTTPException(
                status_code=400,
                detail=(f"PDF has too many pages ({pages}); maximum is {MAX_DOCUMENT_PDF_PAGES}."),
            )
        if pages < 1:
            raise HTTPException(status_code=400, detail="PDF has no readable pages.")

    file_id = new_uuid()
    key = f"{entity_id}/{document_type}/{file_id}.{ext}"
    checksum = hashlib.sha256(raw).hexdigest()

    storage = get_storage()
    storage.save(key, raw, content_type)
    try:
        f = File(
            id=file_id,
            entity_type=entity_type,
            entity_id=entity_id,
            document_type=document_type,
            storage_key=key,
            original_filename=(original_filename or "")[:255] or None,
            content_type=content_type,
            size_bytes=len(raw),
            checksum=checksum,
            created_by=created_by,
            updated_by=created_by,
        )
        db.add(f)
        if commit:
            db.commit()
        else:
            db.flush()
        db.refresh(f)
        return f
    except Exception:
        db.rollback()
        try:
            storage.delete(key)
        except Exception:
            logger.exception(
                "Failed to remove document blob after row failure", extra={"storage_key": key}
            )
        raise


def photo_url(photo_file_id: str | None) -> str | None:
    """Relative serve URL for a photo file id (the frontend prepends the API base)."""
    return f"/api/v1/files/{photo_file_id}" if photo_file_id else None


def open_file(file: File):
    """Open the stored bytes for streaming. Returns (stream, content_type)."""
    storage = get_storage()
    try:
        stream = storage.open(file.storage_key)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File is missing from storage.")
    return stream, file.content_type


def soft_delete_file(
    db: Session,
    file_id: str | None,
    by: str | None,
    *,
    commit: bool = True,
) -> None:
    if not file_id:
        return
    f = db.get(File, file_id)
    if f is None:
        return
    files = [f]
    files.extend(
        db.exec(
            select(File).where(
                File.source_file_id == file_id,
                File.deleted_at.is_(None),
            )
        ).all()
    )
    deleted_at = utc_now()
    for row in files:
        if row.deleted_at is None:
            row.deleted_at = deleted_at
            row.updated_by = by
            db.add(row)
    if files and commit:
        db.commit()


def _sevadar_photo_file_id(db: Session, sevadar_id: str) -> str | None:
    row = db.execute(
        text("SELECT photo_file_id FROM sevadar WHERE id = :sid"), {"sid": sevadar_id}
    ).first()
    return row[0] if row else None


def set_sevadar_photo(
    db: Session,
    sevadar_id: str,
    raw: bytes,
    original_filename: str | None,
    by: str | None,
    *,
    x: float = 0,
    y: float = 0,
    width: float = 1,
    height: float = 1,
    expected_old_id: str | None = None,
    require_expected_old: bool = False,
) -> File:
    """Replace linked Sevadar profile photo; soft-deletes previous one."""
    f = ingest_image(
        db,
        entity_type="sevadar",
        entity_id=sevadar_id,
        document_type="profile_photo",
        raw=raw,
        original_filename=original_filename,
        created_by=by,
        x=x,
        y=y,
        width=width,
        height=height,
    )
    derivatives: list[File] = []
    try:
        derivatives = ensure_headshot_derivatives(db, f, commit=False)
        old_id = _sevadar_photo_file_id(db, sevadar_id)
        update_sql = (
            "UPDATE sevadar SET photo_file_id = :fid, updated_by = :by, updated_at = :now "
            "WHERE id = :sid"
        )
        update_params = {"fid": f.id, "by": by, "now": utc_now_naive(), "sid": sevadar_id}
        if expected_old_id is not None or require_expected_old:
            update_sql += (
                " AND ((photo_file_id = :expected_old_id) "
                "OR (:expected_old_id IS NULL AND photo_file_id IS NULL))"
            )
            update_params["expected_old_id"] = expected_old_id
        updated = db.execute(
            text(update_sql),
            update_params,
        )
        if updated.rowcount != 1:
            raise RuntimeError("Sevadar photo changed during backfill")
        if old_id and old_id != f.id:
            soft_delete_file(db, old_id, by, commit=False)
        db.commit()
    except Exception:
        # The file row + blob already committed; mark the new file for GC so a
        # failed pointer update doesn't leak an unreferenced, never-purged file.
        db.rollback()
        try:
            soft_delete_file(db, f.id, by)
        except Exception:
            logger.exception("Failed to retire failed headshot generation", extra={"file_id": f.id})
        storage = get_storage()
        for derivative in derivatives:
            try:
                storage.delete(derivative.storage_key)
            except Exception:
                logger.exception(
                    "Failed to remove uncommitted derivative blob",
                    extra={"storage_key": derivative.storage_key},
                )
        raise
    return f


def clear_sevadar_photo(
    db: Session,
    sevadar_id: str,
    by: str | None,
    *,
    expected_old_id: str | None = None,
    require_expected_old: bool = False,
) -> None:
    old_id = _sevadar_photo_file_id(db, sevadar_id)
    if old_id is None:
        if not require_expected_old:
            return
        if expected_old_id is not None:
            raise RuntimeError("Sevadar photo changed during clear")
        updated = db.execute(
            text(
                "UPDATE sevadar SET updated_by = :by, updated_at = :now "
                "WHERE id = :sid AND photo_file_id IS NULL"
            ),
            {"by": by, "now": utc_now_naive(), "sid": sevadar_id},
        )
        if updated.rowcount != 1:
            db.rollback()
            raise RuntimeError("Sevadar photo changed during clear")
        db.commit()
        return
    expected_id = expected_old_id if require_expected_old else (expected_old_id or old_id)
    where_sql = "photo_file_id = :expected_old_id"
    if require_expected_old:
        where_sql = (
            "((photo_file_id = :expected_old_id) "
            "OR (:expected_old_id IS NULL AND photo_file_id IS NULL))"
        )
    updated = db.execute(
        text(
            "UPDATE sevadar SET photo_file_id = NULL, updated_by = :by, "
            f"updated_at = :now WHERE id = :sid AND {where_sql}"
        ),
        {
            "by": by,
            "now": utc_now_naive(),
            "sid": sevadar_id,
            "expected_old_id": expected_id,
        },
    )
    if updated.rowcount != 1:
        db.rollback()
        raise RuntimeError("Sevadar photo changed during clear")
    soft_delete_file(db, old_id, by, commit=False)
    db.commit()


def retire_file_if_not_current(db: Session, file_id: str, sevadar_id: str, by: str) -> None:
    """Retire master and variants only while Sevadar points elsewhere."""
    db.execute(
        text(
            "UPDATE file SET deleted_at = :now, updated_by = :by "
            "WHERE (id = :file_id OR source_file_id = :file_id) "
            "AND deleted_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM sevadar WHERE id = :sevadar_id "
            "AND photo_file_id = :file_id)"
        ),
        {"now": utc_now_naive(), "by": by, "file_id": file_id, "sevadar_id": sevadar_id},
    )
    db.commit()


def purge_files(db: Session, *, older_than_days: int = 7, dry_run: bool = False) -> dict:
    """Reconciliation/GC: hard-delete soft-deleted files past the grace period,
    and remove orphan blobs (keys in storage with no File row at all)."""
    storage = get_storage()
    cutoff = utc_now_naive() - timedelta(days=older_than_days)

    if not dry_run:
        db.execute(
            text(
                "UPDATE file SET deleted_at = :now "
                "WHERE entity_type = 'sevadar' "
                "AND document_type LIKE 'profile_photo%' AND deleted_at IS NULL "
                "AND created_at < :cutoff "
                "AND NOT EXISTS ("
                "SELECT 1 FROM sevadar s "
                "WHERE s.id = file.entity_id "
                "AND (s.photo_file_id = file.id OR s.photo_file_id = file.source_file_id)"
                ")"
            ),
            {"now": utc_now_naive(), "cutoff": cutoff},
        )
        db.commit()

    purged = 0
    stale = sorted(
        db.exec(select(File).where(File.deleted_at.is_not(None), File.deleted_at < cutoff)).all(),
        key=lambda row: row.source_file_id is None,
    )
    for f in stale:
        if not dry_run:
            shared = db.exec(
                select(File.id).where(File.storage_key == f.storage_key, File.id != f.id)
            ).first()
            if shared is None:
                storage.delete(f.storage_key)
            db.delete(f)
            db.commit()
        purged += 1

    known_keys = {f.storage_key for f in db.exec(select(File)).all()}
    orphans = 0
    for key in storage.list():
        if key not in known_keys:
            if not dry_run:
                storage.delete(key)
            orphans += 1

    return {"purged_deleted": purged, "removed_orphans": orphans, "dry_run": dry_run}
