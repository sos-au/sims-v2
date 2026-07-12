"""Sevadar document endpoints.

GET    /sevadar-document-types          — list document types (the upload dropdown + admin catalog)
POST   /sevadar-document-types          — create a document type (admin only)
PATCH  /sevadar-document-types/{id}     — edit/deactivate a document type (admin only)
GET    /sevadars/{id}/documents         — list a sevadar's uploaded documents
POST   /sevadars/{id}/documents         — upload a document (multipart)
DELETE /sevadars/{id}/documents/{doc_id} — remove a document

Document types are an admin-managed catalog (mirrors CertificateType) — an
admin decides what documents the centre needs (e.g. "Working With Children
Check") and whether it's required, which drives the "missing required
documents" indicator on a sevadar's profile. Actual files are stored via the
existing generic File infrastructure (app.services.files), not a bespoke
upload field.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from fastapi import File as FileParam
from sqlalchemy import bindparam, text

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.models.sevadar_document import (
    SevadarDocument,
    SevadarDocumentRead,
    SevadarDocumentType,
    SevadarDocumentTypeCreate,
    SevadarDocumentTypeRead,
    SevadarDocumentTypeUpdate,
)
from app.services.files import ingest_document, soft_delete_file

router = APIRouter(tags=["sevadar-documents"])


def _sevadar_centre_id(db, sevadar_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN member m ON m.id = s.member_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    return row[0] if row else None


@router.get(
    "/sevadar-document-types",
    response_model=list[SevadarDocumentTypeRead],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_document_types(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> list[SevadarDocumentTypeRead]:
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
        f"SELECT id, centre_id, name, is_required, is_active FROM sevadar_document_type {where} "
        "ORDER BY name"
    )
    if scoped_ids is not None:
        stmt = stmt.bindparams(bindparam("cids", expanding=True))
    rows = db.execute(stmt, params).all()
    return [
        SevadarDocumentTypeRead(
            id=r.id,
            centre_id=r.centre_id,
            name=r.name,
            is_required=bool(r.is_required),
            is_active=bool(r.is_active),
        )
        for r in rows
    ]


@router.post(
    "/sevadar-document-types",
    response_model=SevadarDocumentTypeRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("document_type.manage"))],
)
def create_document_type(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SevadarDocumentTypeCreate,
) -> SevadarDocumentTypeRead:
    assert_centre_access(access, body.centre_id)
    existing = db.execute(
        text("SELECT id FROM sevadar_document_type WHERE name = :n AND centre_id = :cid"),
        {"n": body.name, "cid": body.centre_id},
    ).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="A document type with this name already exists"
        )
    dt = SevadarDocumentType(
        centre_id=body.centre_id,
        name=body.name,
        is_required=body.is_required,
        created_by=current_user.id,
    )
    db.add(dt)
    db.commit()
    db.refresh(dt)
    return SevadarDocumentTypeRead(
        id=dt.id,
        centre_id=dt.centre_id,
        name=dt.name,
        is_required=dt.is_required,
        is_active=dt.is_active,
    )


@router.patch(
    "/sevadar-document-types/{type_id}",
    response_model=SevadarDocumentTypeRead,
    dependencies=[Depends(require_permission("document_type.manage"))],
)
def update_document_type(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    type_id: str,
    body: SevadarDocumentTypeUpdate,
) -> SevadarDocumentTypeRead:
    dt = db.get(SevadarDocumentType, type_id)
    if dt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document type not found")
    assert_centre_access(access, dt.centre_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(dt, field, value)
    dt.updated_by = current_user.id
    db.add(dt)
    db.commit()
    db.refresh(dt)
    return SevadarDocumentTypeRead(
        id=dt.id,
        centre_id=dt.centre_id,
        name=dt.name,
        is_required=dt.is_required,
        is_active=dt.is_active,
    )


_DOC_SELECT = (
    "SELECT sd.id, sd.sevadar_id, sd.document_type_id, dt.name AS document_type_name, "
    "sd.document_date, sd.file_id, f.original_filename, f.size_bytes, sd.created_at "
    "FROM sevadar_document sd "
    "JOIN sevadar_document_type dt ON dt.id = sd.document_type_id "
    "JOIN file f ON f.id = sd.file_id"
)


def _doc_record(row) -> SevadarDocumentRead:
    return SevadarDocumentRead(
        id=row.id,
        sevadar_id=row.sevadar_id,
        document_type_id=row.document_type_id,
        document_type_name=row.document_type_name,
        document_date=row.document_date,
        file_id=row.file_id,
        original_filename=row.original_filename,
        size_bytes=row.size_bytes,
        uploaded_at=row.created_at.isoformat(),
    )


@router.get(
    "/sevadars/{sevadar_id}/documents",
    response_model=list[SevadarDocumentRead],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_sevadar_documents(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> list[SevadarDocumentRead]:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    rows = db.execute(
        text(
            f"{_DOC_SELECT} WHERE sd.sevadar_id = :sid AND f.deleted_at IS NULL "
            "ORDER BY sd.created_at DESC"
        ),
        {"sid": sevadar_id},
    ).all()
    return [_doc_record(r) for r in rows]


@router.post(
    "/sevadars/{sevadar_id}/documents",
    response_model=SevadarDocumentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def upload_sevadar_document(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    document_type_id: str = Form(...),
    document_date: date | None = Form(default=None),
    file: UploadFile = FileParam(...),
) -> SevadarDocumentRead:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    doc_type = db.get(SevadarDocumentType, document_type_id)
    if doc_type is None or doc_type.centre_id != centre_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document type not found")

    raw = file.file.read()
    f = ingest_document(
        db,
        entity_type="sevadar",
        entity_id=sevadar_id,
        document_type=doc_type.name,
        raw=raw,
        original_filename=file.filename,
        created_by=current_user.id,
    )

    doc = SevadarDocument(
        sevadar_id=sevadar_id,
        document_type_id=document_type_id,
        document_date=document_date,
        file_id=f.id,
        created_by=current_user.id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    row = db.execute(text(f"{_DOC_SELECT} WHERE sd.id = :id"), {"id": doc.id}).first()
    return _doc_record(row)


@router.delete(
    "/sevadars/{sevadar_id}/documents/{document_id}",
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def delete_sevadar_document(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    document_id: str,
) -> dict:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    doc = db.get(SevadarDocument, document_id)
    if doc is None or doc.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_id = doc.file_id
    db.delete(doc)
    db.commit()
    soft_delete_file(db, file_id, current_user.id)
    return {"deleted": True}
