"""Bounded backfill for legacy sangat profile photos."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from functools import lru_cache

from PIL import Image
from sqlalchemy import text
from sqlmodel import Session, select

from app.core.config import settings
from app.models.file import File
from app.services.files import retire_file_if_not_current, set_sevadar_photo
from app.services.headshots import ensure_headshot_derivatives
from app.storage import get_storage

MAX_BACKFILL_LIMIT = 500
MAX_INSPECTED_MASTERS = 5000
_DERIVATIVE_VARIANTS = ("card_print", "profile", "thumbnail")


@dataclass
class BackfillReport:
    scanned: int = 0
    scan_truncated: bool = False
    next_cursor: str | None = None
    would_normalise: int = 0
    would_generate_derivatives: int = 0
    normalised: int = 0
    generated_derivatives: int = 0
    skipped_stale: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class _Candidate:
    master: File
    needs_normalisation: bool
    repair_count: int
    error: str | None = None


def _current_master_ids(db: Session, after_id: str | None, batch_size: int = 100) -> list[str]:
    rows = db.execute(
        text(
            "SELECT f.id FROM file f "
            "JOIN sevadar s ON s.id = f.entity_id AND s.photo_file_id = f.id "
            "JOIN sangat m ON m.id = s.sangat_id AND m.deleted_at IS NULL "
            "WHERE f.entity_type = 'sevadar' AND f.document_type = 'profile_photo' "
            "AND f.variant = 'master' AND f.deleted_at IS NULL AND s.deleted_at IS NULL "
            "AND (:after_id IS NULL OR f.id > :after_id) "
            "ORDER BY f.id LIMIT :limit"
        ),
        {"limit": batch_size, "after_id": after_id},
    ).all()
    return [row[0] for row in rows]


def _needs_normalisation(master: File) -> bool:
    return master.image_width != 800 or master.image_height != 1000


def _read_bounded(storage, key: str) -> bytes:
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    opener = getattr(storage, "open_bounded", None)
    if opener is None:
        raise RuntimeError("storage backend does not support bounded reads")
    stream = opener(key, max_bytes)
    with stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"legacy file exceeds {settings.MAX_UPLOAD_MB} MB")
    return raw


def _is_canonical_master(master: File, raw: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(raw)) as image:
            metadata_valid = (
                master.content_type == "image/jpeg"
                and master.checksum == hashlib.sha256(raw).hexdigest()
                and image.format == "JPEG"
                and image.size == (800, 1000)
                and image.mode == "RGB"
                and image.getexif() == {}
                and raw.endswith(b"\xff\xd9")
                and not {
                    "xmp",
                    "icc_profile",
                    "comment",
                    "photoshop",
                    "iptc",
                }.intersection(image.info)
            )
            image.load()
            return metadata_valid and _quantization(image) == _canonical_quantization()
    except Exception:
        return False


def _quantization(image: Image.Image) -> dict[int, tuple[int, ...]]:
    return {key: tuple(values) for key, values in (image.quantization or {}).items()}


@lru_cache(maxsize=1)
def _canonical_quantization() -> dict[int, tuple[int, ...]]:
    output = io.BytesIO()
    Image.new("RGB", (800, 1000), (0, 0, 0)).save(output, format="JPEG", quality=85, optimize=True)
    with Image.open(io.BytesIO(output.getvalue())) as image:
        return _quantization(image)


def _derivative_repair_count(db: Session, master_id: str, storage) -> int:
    rows = db.exec(select(File).where(File.source_file_id == master_id)).all()
    by_variant = {row.variant: row for row in rows}
    repairs = 0
    sizes = {"card_print": (800, 1000), "profile": (400, 500), "thumbnail": (160, 200)}
    for variant, size in sizes.items():
        row = by_variant.get(variant)
        if (
            row is None
            or row.deleted_at is not None
            or row.image_width != size[0]
            or row.image_height != size[1]
            or row.content_type != "image/jpeg"
        ):
            repairs += 1
            continue
        try:
            if not storage.exists(row.storage_key):
                repairs += 1
                continue
            if hashlib.sha256(_read_bounded(storage, row.storage_key)).hexdigest() != row.checksum:
                repairs += 1
        except Exception:
            repairs += 1
    return repairs


def _collect_candidates(
    db: Session, limit: int, storage, after_id: str | None
) -> tuple[list[_Candidate], int, bool, str | None]:
    candidates: list[_Candidate] = []
    inspected = 0
    truncated = False
    cursor = after_id
    retry_cursor: str | None = None
    read_failed = False
    while len(candidates) < limit and inspected < MAX_INSPECTED_MASTERS:
        ids = _current_master_ids(db, cursor)
        if not ids:
            break
        for file_id in ids:
            if inspected >= MAX_INSPECTED_MASTERS:
                truncated = True
                break
            previous_cursor = cursor
            cursor = file_id
            master = db.get(File, file_id)
            if master is None or master.variant != "master" or master.deleted_at is not None:
                continue
            inspected += 1
            try:
                raw = _read_bounded(storage, master.storage_key)
            except Exception as exc:  # noqa: BLE001
                if not read_failed:
                    retry_cursor = previous_cursor
                    read_failed = True
                candidates.append(_Candidate(master, False, 0, str(exc)))
                if len(candidates) >= limit:
                    break
                continue
            needs_normalisation = _needs_normalisation(master) or not _is_canonical_master(
                master, raw
            )
            repair_count = (
                0 if needs_normalisation else _derivative_repair_count(db, master.id, storage)
            )
            if needs_normalisation or repair_count:
                candidates.append(_Candidate(master, needs_normalisation, repair_count))
                if len(candidates) >= limit:
                    break
        if len(ids) < 100:
            break
    if inspected >= MAX_INSPECTED_MASTERS and len(candidates) < limit:
        truncated = True
    return candidates, inspected, truncated, retry_cursor if retry_cursor is not None else cursor


def _sevadar_points_to_master(db: Session, master: File) -> bool:
    row = db.execute(
        text("SELECT photo_file_id FROM sevadar WHERE id = :sevadar_id AND deleted_at IS NULL"),
        {"sevadar_id": master.entity_id},
    ).first()
    return bool(row and row[0] == master.id)


def backfill_headshots(
    db: Session,
    *,
    limit: int = 100,
    dry_run: bool = True,
    actor: str = "photo-backfill",
    after_id: str | None = None,
) -> BackfillReport:
    """Backfill at most ``limit`` current legacy masters in one invocation."""
    if limit < 1 or limit > MAX_BACKFILL_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_BACKFILL_LIMIT}")

    report = BackfillReport()
    storage = get_storage()
    (
        candidates,
        report.scanned,
        report.scan_truncated,
        report.next_cursor,
    ) = _collect_candidates(db, limit, storage, after_id)
    for candidate in candidates:
        master = candidate.master
        if candidate.error:
            report.errors.append(f"{master.id}: {candidate.error}")
            continue
        needs_normalisation = candidate.needs_normalisation
        if needs_normalisation:
            report.would_normalise += 1
            report.would_generate_derivatives += len(_DERIVATIVE_VARIANTS)
        else:
            report.would_generate_derivatives += candidate.repair_count
        if dry_run:
            continue

        try:
            if not _sevadar_points_to_master(db, master):
                report.skipped_stale += 1
                continue
            if needs_normalisation:
                raw = _read_bounded(storage, master.storage_key)
                set_sevadar_photo(
                    db,
                    master.entity_id,
                    raw,
                    master.original_filename,
                    actor,
                    expected_old_id=master.id,
                )
                report.normalised += 1
                report.generated_derivatives += len(_DERIVATIVE_VARIANTS)
            else:
                ensure_headshot_derivatives(
                    db,
                    master,
                    master_data=_read_bounded(storage, master.storage_key),
                )
                if not _sevadar_points_to_master(db, master):
                    retire_file_if_not_current(db, master.id, master.entity_id, actor)
                    report.skipped_stale += 1
                else:
                    report.generated_derivatives += candidate.repair_count
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            report.errors.append(f"{master.id}: {exc}")
    return report
