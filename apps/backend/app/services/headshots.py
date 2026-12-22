"""Deterministic headshot derivative generation."""

from __future__ import annotations

import hashlib
import io
import logging

from PIL import Image, ImageOps
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import settings
from app.models.base import new_uuid
from app.models.file import File
from app.storage import get_storage

HEADSHOT_MASTER_SIZE = (800, 1000)
HEADSHOT_MAX_PIXELS = 40_000_000
HEADSHOT_VARIANTS: dict[str, tuple[int, int]] = {
    "card_print": HEADSHOT_MASTER_SIZE,
    "profile": (400, 500),
    "thumbnail": (160, 200),
}
_JPEG_QUALITY = 85
Image.MAX_IMAGE_PIXELS = HEADSHOT_MAX_PIXELS
logger = logging.getLogger(__name__)


def normalise_headshot_bytes(
    raw: bytes,
    *,
    size: tuple[int, int] = HEADSHOT_MASTER_SIZE,
    crop: tuple[float, float, float, float] | None = None,
    allow_multiframe: bool = False,
) -> bytes:
    """Decode one image and emit an oriented, centre-cropped JPEG."""
    try:
        image = decode_headshot(raw, allow_multiframe=allow_multiframe)
        return render_headshot(image, size=size, crop=crop)
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("could not process headshot image") from error


def decode_headshot(raw: bytes, *, allow_multiframe: bool = False) -> Image.Image:
    """Decode one image once and apply its EXIF orientation."""
    if not raw:
        raise ValueError("headshot image is empty")
    with Image.open(io.BytesIO(raw)) as source:
        source_width, source_height = source.size
        if source_width * source_height > HEADSHOT_MAX_PIXELS:
            raise ValueError("headshot image is too large")
        if getattr(source, "n_frames", 1) > 1 and not allow_multiframe:
            raise ValueError("animated headshot images are not supported")
        return ImageOps.exif_transpose(source).convert("RGB")


def render_headshot(
    image: Image.Image,
    *,
    size: tuple[int, int] = HEADSHOT_MASTER_SIZE,
    crop: tuple[float, float, float, float] | None = None,
) -> bytes:
    """Emit a decoded, oriented image as a centre-cropped JPEG."""
    if crop is not None:
        x, y, width, height = crop
        image_width, image_height = image.size
        image = image.crop(
            (
                round(x * image_width),
                round(y * image_height),
                round((x + width) * image_width),
                round((y + height) * image_height),
            )
        )
    image = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
    return output.getvalue()


def headshot_variant_bytes(master_data: bytes, variant: str) -> bytes:
    """Render one named derivative from canonical master bytes."""
    try:
        size = HEADSHOT_VARIANTS[variant]
    except KeyError as error:
        raise ValueError(f"unknown headshot variant: {variant}") from error
    if variant == "card_print":
        return master_data
    try:
        with Image.open(io.BytesIO(master_data)) as source:
            if source.size[0] * source.size[1] > HEADSHOT_MAX_PIXELS:
                raise ValueError("headshot image is too large")
            if getattr(source, "n_frames", 1) > 1:
                raise ValueError("animated headshot images are not supported")
            image = source.convert("RGB").resize(size, Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
            return output.getvalue()
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("could not process headshot variant") from error


def _active_variants(db: Session, master_id: str) -> list[File]:
    return list(
        db.exec(
            select(File).where(
                File.source_file_id == master_id,
            )
        ).all()
    )


def _stored_checksum(storage, key: str) -> tuple[str | None, bytes | None]:
    if not storage.exists(key):
        return None, None
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    with storage.open_bounded(key, max_bytes) as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"stored derivative exceeds {settings.MAX_UPLOAD_MB} MB")
    return hashlib.sha256(data).hexdigest(), data


def _restore_storage(storage, saved_keys: list[str], replaced: list[tuple[str, bytes]]) -> None:
    for key in saved_keys:
        try:
            storage.delete(key)
        except Exception:
            logger.exception(
                "Failed to remove derivative blob during rollback", extra={"storage_key": key}
            )
    for key, data in replaced:
        try:
            storage.save(key, data, "image/jpeg")
        except Exception:
            logger.exception(
                "Failed to restore derivative blob during rollback", extra={"storage_key": key}
            )


def ensure_headshot_derivatives(
    db: Session,
    master: File,
    *,
    commit: bool = True,
    master_data: bytes | None = None,
) -> list[File]:
    """Create or repair named variants for one immutable canonical master."""
    if master.variant != "master" or master.deleted_at is not None:
        raise ValueError("Headshot derivatives require a master file")

    existing = {row.variant: row for row in _active_variants(db, master.id)}
    storage = get_storage()
    if master_data is None:
        with storage.open(master.storage_key) as stream:
            master_data = stream.read()

    result: list[File] = []
    saved_keys: list[str] = []
    replaced: list[tuple[str, bytes]] = []
    try:
        for variant, size in HEADSHOT_VARIANTS.items():
            data = headshot_variant_bytes(master_data, variant)
            checksum = hashlib.sha256(data).hexdigest()
            row = existing.get(variant)
            if row is None:
                file_id = new_uuid()
                document_type = f"{master.document_type}_{variant}"
                key = f"{master.entity_id}/{document_type}/{file_id}.jpg"
                row = File(
                    id=file_id,
                    entity_type=master.entity_type,
                    entity_id=master.entity_id,
                    document_type=document_type,
                    storage_key=key,
                    content_type="image/jpeg",
                    size_bytes=len(data),
                    checksum=checksum,
                    created_by=master.created_by,
                    updated_by=master.updated_by,
                    variant=variant,
                    source_file_id=master.id,
                    image_width=size[0],
                    image_height=size[1],
                )
                db.add(row)
            else:
                row.content_type = "image/jpeg"
                row.deleted_at = None
                row.image_width = size[0]
                row.image_height = size[1]
                row.size_bytes = len(data)
                row.checksum = checksum
                db.add(row)

            actual_checksum, previous_data = _stored_checksum(storage, row.storage_key)
            if actual_checksum != checksum:
                if previous_data is not None:
                    replaced.append((row.storage_key, previous_data))
                else:
                    saved_keys.append(row.storage_key)
                storage.save(row.storage_key, data, "image/jpeg")
            result.append(row)
    except Exception:
        db.rollback()
        _restore_storage(storage, saved_keys, replaced)
        raise

    if not commit:
        try:
            db.flush()
        except Exception:
            db.rollback()
            _restore_storage(storage, saved_keys, replaced)
            raise
        return result

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        _restore_storage(storage, saved_keys, replaced)
        committed = [row for row in _active_variants(db, master.id) if row.deleted_at is None]
        if len(committed) == len(HEADSHOT_VARIANTS) and all(
            storage.exists(row.storage_key) for row in committed
        ):
            return committed
        raise
    except Exception:
        db.rollback()
        _restore_storage(storage, saved_keys, replaced)
        raise

    # Rows and blobs are committed. A refresh failure must not delete committed blobs.
    for row in result:
        db.refresh(row)
    return result
