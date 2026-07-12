"""Certificate & license type catalog endpoints.

GET    /certificate-types          — list certificate/license types (admin catalog)
POST   /certificate-types          — create a certificate/license type (admin only)
PATCH  /certificate-types/{id}     — edit/deactivate a certificate/license type (admin only)

Mirrors the sevadar-document-types catalog: an admin decides what
certificates/licenses the centre tracks (e.g. "Working With Children
Certificate") and whether recording it requires an ID/license number and/or
an expiry date. Per-sevadar certificate records themselves are still managed
via the sevadar edit form (unchanged by this catalog).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text

from app.api.deps import CurrentAccess, CurrentUser, SessionDep, require_permission
from app.models.sevadar import (
    CertificateType,
    CertificateTypeCreate,
    CertificateTypeRead,
    CertificateTypeUpdate,
)

router = APIRouter(tags=["certificate-types"])


@router.get(
    "/certificate-types",
    response_model=list[CertificateTypeRead],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_certificate_types(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    include_inactive: bool = Query(default=False),
) -> list[CertificateTypeRead]:
    where = "" if include_inactive else "WHERE is_active = 1"
    rows = db.execute(
        text(
            "SELECT id, name, requires_id_number, requires_expiry, show_on_report, "
            f"is_active FROM certificate_type {where} ORDER BY name"
        )
    ).all()
    return [
        CertificateTypeRead(
            id=r.id,
            name=r.name,
            requires_id_number=bool(r.requires_id_number),
            requires_expiry=bool(r.requires_expiry),
            show_on_report=bool(r.show_on_report),
            is_active=bool(r.is_active),
        )
        for r in rows
    ]


@router.post(
    "/certificate-types",
    response_model=CertificateTypeRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("certificate_type.manage"))],
)
def create_certificate_type(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: CertificateTypeCreate,
) -> CertificateTypeRead:
    existing = db.execute(
        text("SELECT id FROM certificate_type WHERE name = :n"), {"n": body.name}
    ).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="A certificate type with this name already exists"
        )
    ct = CertificateType(
        name=body.name,
        requires_id_number=body.requires_id_number,
        requires_expiry=body.requires_expiry,
        show_on_report=body.show_on_report,
        created_by=current_user.id,
    )
    db.add(ct)
    db.commit()
    db.refresh(ct)
    return CertificateTypeRead(
        id=ct.id,
        name=ct.name,
        requires_id_number=ct.requires_id_number,
        requires_expiry=ct.requires_expiry,
        show_on_report=ct.show_on_report,
        is_active=ct.is_active,
    )


@router.patch(
    "/certificate-types/{type_id}",
    response_model=CertificateTypeRead,
    dependencies=[Depends(require_permission("certificate_type.manage"))],
)
def update_certificate_type(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    type_id: str,
    body: CertificateTypeUpdate,
) -> CertificateTypeRead:
    ct = db.get(CertificateType, type_id)
    if ct is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certificate type not found"
        )
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(ct, field, value)
    ct.updated_by = current_user.id
    db.add(ct)
    db.commit()
    db.refresh(ct)
    return CertificateTypeRead(
        id=ct.id,
        name=ct.name,
        requires_id_number=ct.requires_id_number,
        requires_expiry=ct.requires_expiry,
        show_on_report=ct.show_on_report,
        is_active=ct.is_active,
    )
