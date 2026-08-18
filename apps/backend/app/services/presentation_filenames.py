"""Server-generated presentation filenames for document/certificate downloads.

Plan 09b Package 3 / Decision 020: storage keys stay UUID-based; download
names use ``SVD-{number}-{typecode}-v{NN}.{ext}`` (no centre namespace).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from sqlmodel import Session

    from app.models.file import File

_SAFE_SEGMENT = re.compile(r"[^a-z0-9]+")
_EXT_FROM_CONTENT_TYPE = {
    "application/pdf": "pdf",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "image/jpeg": "jpg",
    "image/png": "png",
}


def slug_type_code(code: str | None, name: str | None = None) -> str:
    """Lowercase filesystem-safe type segment; prefer stable ``code``."""
    raw = (code or name or "doc").strip().lower()
    slug = _SAFE_SEGMENT.sub("-", raw).strip("-")
    return slug or "doc"


def format_sevadar_number(legacy_sevadar_id: int | None, *, min_width: int = 4) -> str:
    """Zero-padded sevadar display number for presentation names."""
    if legacy_sevadar_id is not None and legacy_sevadar_id >= 0:
        text = str(legacy_sevadar_id)
        return text.zfill(max(min_width, len(text)))
    return "0000"


def canonical_extension(
    *,
    storage_key: str | None = None,
    content_type: str | None = None,
    original_filename: str | None = None,
) -> str:
    """Pick a lowercase extension from metadata."""
    for candidate in (storage_key, original_filename):
        if candidate and "." in candidate:
            ext = candidate.rsplit(".", 1)[-1].lower()
            if ext.isalnum() and 1 <= len(ext) <= 8:
                return "jpg" if ext == "jpeg" else ext
    if content_type:
        mapped = _EXT_FROM_CONTENT_TYPE.get(content_type.lower())
        if mapped:
            return mapped
    return "bin"


def format_version(version: int) -> str:
    """Zero-padded ``vNN`` segment (minimum two digits)."""
    n = max(1, int(version))
    return f"v{n:02d}"


def build_presentation_filename(
    *,
    sevadar_number: str,
    type_code: str,
    version: int,
    extension: str,
) -> str:
    """Build ``SVD-{number}-{typecode}-v{NN}.{ext}``."""
    number = sevadar_number.strip() or "0000"
    code = slug_type_code(type_code)
    ext = extension.strip(".").lower() or "bin"
    if ext == "jpeg":
        ext = "jpg"
    return f"SVD-{number}-{code}-{format_version(version)}.{ext}"


def build_guest_handoff_filename(*, sevadar_number: str, ops_centre_code: str) -> str:
    """Presentation name for a portable guest-handoff JSON download."""
    return build_presentation_filename(
        sevadar_number=sevadar_number,
        type_code=f"guest-handoff-{slug_type_code(ops_centre_code)}",
        version=1,
        extension="json",
    )


def content_disposition_attachment(filename: str) -> str:
    """RFC 6266 attachment header with ASCII fallback + UTF-8 filename*."""
    ascii_name = filename.encode("ascii", "ignore").decode("ascii") or "download"
    ascii_name = ascii_name.replace('"', "").replace("\\", "").replace(";", "")
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"


def _number_from_human_ref(external_id: str | None) -> str | None:
    if not external_id:
        return None
    match = re.search(r"(\d+)$", external_id.strip())
    if match is None:
        return None
    return format_sevadar_number(int(match.group(1)), min_width=max(4, len(match.group(1))))


def resolve_sevadar_presentation_number(db: Session, sevadar_id: str) -> str | None:
    """Resolve zero-padded sevadar display number for presentation filenames.

    Returns ``None`` when the sevadar row is missing/soft-deleted.
    """
    from sqlalchemy import text

    from app.models.identifier_alias import IdentifierType

    sevadar = db.execute(
        text("SELECT legacy_sevadar_id FROM sevadar WHERE id = :id AND deleted_at IS NULL"),
        {"id": sevadar_id},
    ).first()
    if sevadar is None:
        return None

    number = format_sevadar_number(sevadar[0])
    if number != "0000":
        return number

    # Raw SQL elsewhere stores enum *names* (HUMAN_REF); accept both name and value.
    human = db.execute(
        text(
            "SELECT external_id FROM external_identifier_alias "
            "WHERE entity_type = 'sevadar' AND entity_uuid = :id "
            "AND identifier_type IN (:itype_name, :itype_value) AND valid_to IS NULL "
            "ORDER BY valid_from DESC LIMIT 1"
        ),
        {
            "id": sevadar_id,
            "itype_name": IdentifierType.HUMAN_REF.name,
            "itype_value": IdentifierType.HUMAN_REF.value,
        },
    ).first()
    return _number_from_human_ref(human[0] if human else None) or number


def resolve_sevadar_evidence_filename(db: Session, file: File) -> str | None:
    """Build a presentation name for an active sevadar document or certificate scan.

    Returns ``None`` for profile photos and other non-evidence files (callers keep
    ``Content-Disposition: inline``).
    """
    from sqlalchemy import text

    if file.entity_type != "sevadar" or file.deleted_at is not None:
        return None

    number = resolve_sevadar_presentation_number(db, file.entity_id)
    if number is None:
        return None

    # Named document slot (active only — serve_file already filters superseded).
    doc = db.execute(
        text(
            "SELECT sd.id, sd.document_type_id, sd.created_at, dt.code, dt.name "
            "FROM sevadar_document sd "
            "JOIN sevadar_document_type dt ON dt.id = sd.document_type_id "
            "WHERE sd.file_id = :fid AND sd.sevadar_id = :sid AND sd.superseded_at IS NULL"
        ),
        {"fid": file.id, "sid": file.entity_id},
    ).first()
    if doc is not None:
        version_row = db.execute(
            text(
                "SELECT COUNT(*) FROM sevadar_document "
                "WHERE sevadar_id = :sid AND document_type_id = :tid "
                "AND created_at <= :created"
            ),
            {"sid": file.entity_id, "tid": doc[1], "created": doc[2]},
        ).first()
        version = int(version_row[0]) if version_row else 1
        return build_presentation_filename(
            sevadar_number=number,
            type_code=slug_type_code(doc[3], doc[4]),
            version=version,
            extension=canonical_extension(
                storage_key=file.storage_key,
                content_type=file.content_type,
                original_filename=file.original_filename,
            ),
        )

    cert = db.execute(
        text(
            "SELECT sc.id, ct.code, ct.name, f.created_at "
            "FROM sevadar_certificate sc "
            "JOIN certificate_type ct ON ct.id = sc.certificate_type_id "
            "JOIN file f ON f.id = sc.file_id "
            "WHERE sc.file_id = :fid AND sc.sevadar_id = :sid"
        ),
        {"fid": file.id, "sid": file.entity_id},
    ).first()
    if cert is None:
        return None

    version_row = db.execute(
        text(
            "SELECT COUNT(*) FROM file "
            "WHERE entity_type = 'sevadar' AND entity_id = :sid "
            "AND document_type = 'certificate' AND created_at <= :created"
        ),
        {"sid": file.entity_id, "created": cert[3]},
    ).first()
    version = int(version_row[0]) if version_row else 1
    return build_presentation_filename(
        sevadar_number=number,
        type_code=slug_type_code(cert[1], cert[2]),
        version=version,
        extension=canonical_extension(
            storage_key=file.storage_key,
            content_type=file.content_type,
            original_filename=file.original_filename,
        ),
    )
