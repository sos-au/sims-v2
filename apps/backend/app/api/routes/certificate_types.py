"""Certificate & license type catalog endpoints.

GET    /certificate-types          — list a centre's certificate/license types
POST   /certificate-types          — create a certificate/license type for a centre (admin only)
PATCH  /certificate-types/{id}     — edit/deactivate a certificate/license type (admin only)

Each centre manages its own catalog (matching how sevadars, waitlist, and
rotation are all centre-scoped) — an admin decides what certificates/licenses
their centre tracks (e.g. "Working With Children Certificate") and whether
recording it requires an ID/license number and/or an expiry date. Per-sevadar
certificate records themselves are still managed via the sevadar edit form
(unchanged by this catalog).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    require_permission,
)
from app.models.sevadar import (
    CertificateType,
    CertificateTypeCreate,
    CertificateTypeRead,
    CertificateTypeUpdate,
)
from app.services import audit_service

router = APIRouter(tags=["certificate-types"])


def _to_read(ct: CertificateType) -> CertificateTypeRead:
    return CertificateTypeRead(
        id=ct.id,
        centre_id=ct.centre_id,
        name=ct.name,
        code=ct.code,
        requires_id_number=ct.requires_id_number,
        requires_expiry=ct.requires_expiry,
        show_on_report=ct.show_on_report,
        is_active=ct.is_active,
    )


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
    centre_id: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> list[CertificateTypeRead]:
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids == []:
        return []
    where_parts = [] if include_inactive else ["is_active = 1"]
    params: dict = {}
    if scoped_ids is not None:
        where_parts.append("centre_id IN :cids")
        params["cids"] = scoped_ids
    where = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    stmt = text(
        "SELECT id, centre_id, name, code, requires_id_number, requires_expiry, "
        f"show_on_report, is_active FROM certificate_type {where} ORDER BY name"
    )
    if scoped_ids is not None:
        stmt = stmt.bindparams(bindparam("cids", expanding=True))
    rows = db.execute(stmt, params).all()
    return [
        CertificateTypeRead(
            id=r.id,
            centre_id=r.centre_id,
            name=r.name,
            code=r.code,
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
    allowed_centre_ids_for_permission(access, "certificate_type.manage", body.centre_id)
    code = body.code.strip().upper() if body.code and body.code.strip() else None
    existing = db.execute(
        text("SELECT id FROM certificate_type WHERE name = :n AND centre_id = :cid"),
        {"n": body.name, "cid": body.centre_id},
    ).first()
    if existing is None and code is not None:
        existing = db.execute(
            text("SELECT id FROM certificate_type WHERE centre_id = :cid AND UPPER(code) = :code"),
            {"cid": body.centre_id, "code": code},
        ).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="A certificate type with this name or code already exists"
        )
    ct = CertificateType(
        centre_id=body.centre_id,
        name=body.name,
        code=code,
        requires_id_number=body.requires_id_number,
        requires_expiry=body.requires_expiry,
        show_on_report=body.show_on_report,
        created_by=current_user.id,
    )
    db.add(ct)
    db.flush()
    audit_service.record_registered(
        db,
        action="certificate_type.create",
        entity_type="certificate_type",
        entity_id=ct.id,
        actor_id=current_user.id,
        centre_id=ct.centre_id,
        field="catalogue",
        old_value=None,
        new_value={
            "catalogue_label": ct.name,
            "code": ct.code,
            "requires_id_number": ct.requires_id_number,
            "requires_expiry": ct.requires_expiry,
            "show_on_report": ct.show_on_report,
            "is_active": ct.is_active,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A certificate type with this code already exists.",
        ) from exc
    db.refresh(ct)
    return _to_read(ct)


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
    allowed_centre_ids_for_permission(access, "certificate_type.manage", ct.centre_id)
    data = body.model_dump(exclude_unset=True)
    if "code" in data and data["code"] is not None:
        raw = str(data["code"]).strip()
        data["code"] = raw.upper() if raw else None
    if data.get("code") is not None:
        conflict = db.execute(
            text(
                "SELECT id FROM certificate_type "
                "WHERE centre_id = :cid AND UPPER(code) = :code AND id != :id"
            ),
            {"cid": ct.centre_id, "code": data["code"], "id": ct.id},
        ).first()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A certificate type with this code already exists.",
            )
    before = {
        "name": ct.name,
        "code": ct.code,
        "requires_id_number": ct.requires_id_number,
        "requires_expiry": ct.requires_expiry,
        "show_on_report": ct.show_on_report,
        "is_active": ct.is_active,
    }
    for field, value in data.items():
        setattr(ct, field, value)
    ct.updated_by = current_user.id
    db.add(ct)
    after = {
        "name": ct.name,
        "code": ct.code,
        "requires_id_number": ct.requires_id_number,
        "requires_expiry": ct.requires_expiry,
        "show_on_report": ct.show_on_report,
        "is_active": ct.is_active,
    }
    audit_service.record_field_changes(
        db,
        entity_type="certificate_type",
        entity_id=ct.id,
        actor_id=current_user.id,
        centre_id=ct.centre_id,
        before=before,
        after=after,
        action="certificate_type.update",
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A certificate type with this code already exists.",
        ) from exc
    db.refresh(ct)
    return _to_read(ct)
