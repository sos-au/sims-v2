"""Document ingest hardening (Plan 09b Package 1)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.services.files import ingest_document

pytestmark = [pytest.mark.unit]


def _minimal_pdf(*, pages: int = 1) -> bytes:
    """Build a tiny valid-enough PDF with ``pages`` page objects for sniff tests."""
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, then page objects
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objects.append(b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n")
    objects.append(f"2 0 obj<< /Type /Pages /Kids [{kids}] /Count {pages} >>endobj\n".encode())
    for i in range(pages):
        objects.append(
            f"{3 + i} 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>endobj\n".encode()
        )
    body = b"%PDF-1.4\n" + b"".join(objects) + b"trailer<< /Root 1 0 R >>\n%%EOF\n"
    return body


def test_ingest_document_rejects_extension_mime_mismatch(session) -> None:
    pdf = _minimal_pdf()
    with pytest.raises(HTTPException) as exc:
        ingest_document(
            session,
            entity_type="sevadar",
            entity_id="entity-1",
            document_type="Police Check",
            raw=pdf,
            original_filename="scan.png",  # claims PNG, bytes are PDF
            created_by=None,
        )
    assert exc.value.status_code == 400
    assert "content" in str(exc.value.detail).lower() or "type" in str(exc.value.detail).lower()


def test_ingest_document_accepts_pdf_with_matching_extension(session) -> None:
    pdf = _minimal_pdf()
    f = ingest_document(
        session,
        entity_type="sevadar",
        entity_id="entity-1",
        document_type="Police Check",
        raw=pdf,
        original_filename="scan.pdf",
        created_by=None,
    )
    assert f.content_type == "application/pdf"
    assert f.checksum
    assert f.size_bytes == len(pdf)


def test_ingest_document_rejects_pdf_over_page_limit(session, monkeypatch) -> None:
    from app.services import files as files_mod

    monkeypatch.setattr(files_mod, "MAX_DOCUMENT_PDF_PAGES", 2)
    pdf = _minimal_pdf(pages=5)
    with pytest.raises(HTTPException) as exc:
        ingest_document(
            session,
            entity_type="sevadar",
            entity_id="entity-1",
            document_type="Police Check",
            raw=pdf,
            original_filename="big.pdf",
            created_by=None,
        )
    assert exc.value.status_code == 400
    assert "page" in str(exc.value.detail).lower()


def test_ingest_document_rejects_empty(session) -> None:
    with pytest.raises(HTTPException) as exc:
        ingest_document(
            session,
            entity_type="sevadar",
            entity_id="entity-1",
            document_type="Police Check",
            raw=b"",
            original_filename="empty.pdf",
            created_by=None,
        )
    assert exc.value.status_code == 400
