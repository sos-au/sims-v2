"""Canonical internal codes for centre-scoped catalogue types."""

from __future__ import annotations

import re
from typing import TypeAlias

from sqlmodel import Session, select

from app.models.sevadar import CertificateType
from app.models.sevadar_document import SevadarDocumentType
from app.services.seva_area_taxonomy import canonical_reference

MAX_CATALOGUE_CODE_LENGTH = 32
CatalogueType: TypeAlias = type[CertificateType] | type[SevadarDocumentType]


def canonical_catalogue_code(
    name: str,
    *,
    certificate: bool = False,
    fallback: str = "item",
) -> str:
    """Return the bounded uppercase code used inside catalogue records."""
    compact = re.sub(r"[^a-z0-9]", "", name.casefold())
    if certificate and (compact == "wwcc" or "workingwithchildren" in compact):
        return "WWCC"
    return canonical_reference(
        name,
        fallback=fallback,
        max_length=MAX_CATALOGUE_CODE_LENGTH,
    ).upper()


def _generate_code(
    db: Session,
    model: CatalogueType,
    name: str,
    centre_id: str,
    *,
    certificate: bool,
    exclude_id: str | None = None,
) -> str:
    base = canonical_catalogue_code(name, certificate=certificate)
    for suffix_number in range(1, 1000):
        suffix = "" if suffix_number == 1 else f"_{suffix_number}"
        candidate = f"{base[: MAX_CATALOGUE_CODE_LENGTH - len(suffix)]}{suffix}"
        statement = select(model).where(
            model.centre_id == centre_id,
            model.code == candidate,
        )
        if exclude_id is not None:
            statement = statement.where(model.id != exclude_id)
        if db.exec(statement).first() is None:
            return candidate
    raise RuntimeError(f"unable to allocate catalogue code for {name!r}")


def generate_certificate_type_code(
    db: Session,
    name: str,
    centre_id: str,
    *,
    exclude_id: str | None = None,
) -> str:
    return _generate_code(
        db,
        CertificateType,
        name,
        centre_id,
        certificate=True,
        exclude_id=exclude_id,
    )


def generate_document_type_code(
    db: Session,
    name: str,
    centre_id: str,
    *,
    exclude_id: str | None = None,
) -> str:
    return _generate_code(
        db,
        SevadarDocumentType,
        name,
        centre_id,
        certificate=False,
        exclude_id=exclude_id,
    )
