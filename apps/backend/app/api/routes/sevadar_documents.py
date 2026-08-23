"""Sevadar document endpoints.

GET    /sevadar-document-types          — list document types (the upload dropdown + admin catalog)
POST   /sevadar-document-types          — create a document type (admin only)
PATCH  /sevadar-document-types/{id}     — edit/deactivate a document type (admin only)
GET    /sevadars/{id}/documents         — list a sevadar's active uploaded documents
POST   /sevadars/{id}/documents         — upload a document (multipart); may supersede prior slot
POST   /sevadars/{id}/documents/waive   — waive a required slot without a scan
GET    /sevadars/{id}/document-checklist — missing/present/expired/waived statuses
DELETE /sevadars/{id}/documents/{doc_id} — remove a document

Document types are an admin-managed catalog (mirrors CertificateType). Actual
files are stored via the generic File infrastructure (app.services.files).
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from fastapi import File as FileParam
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
)
from app.core.time import utc_now
from app.models.sevadar_document import (
    DocumentChecklistItem,
    DocumentWaiverCreate,
    SevadarDocument,
    SevadarDocumentRead,
    SevadarDocumentType,
    SevadarDocumentTypeCreate,
    SevadarDocumentTypeRead,
    SevadarDocumentTypeUpdate,
)
from app.services import audit_service
from app.services.files import ingest_document, soft_delete_file

router = APIRouter(tags=["sevadar-documents"])


def _sevadar_centre_id(db, sevadar_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    return row[0] if row else None


def _normalise_code(code: str | None) -> str | None:
    if code is None:
        return None
    stripped = code.strip().upper()
    return stripped or None


def _type_read(dt: SevadarDocumentType) -> SevadarDocumentTypeRead:
    return SevadarDocumentTypeRead(
        id=dt.id,
        centre_id=dt.centre_id,
        name=dt.name,
        code=dt.code,
        is_required=dt.is_required,
        allows_multiple=dt.allows_multiple,
        requires_expiry=dt.requires_expiry,
        is_active=dt.is_active,
    )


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
        "SELECT id, centre_id, name, code, is_required, allows_multiple, requires_expiry, "
        f"is_active FROM sevadar_document_type {where} ORDER BY name"
    )
    if scoped_ids is not None:
        stmt = stmt.bindparams(bindparam("cids", expanding=True))
    rows = db.execute(stmt, params).all()
    return [
        SevadarDocumentTypeRead(
            id=r.id,
            centre_id=r.centre_id,
            name=r.name,
            code=r.code,
            is_required=bool(r.is_required),
            allows_multiple=bool(r.allows_multiple),
            requires_expiry=bool(r.requires_expiry),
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
    allowed_centre_ids_for_permission(access, "document_type.manage", body.centre_id)
    code = _normalise_code(body.code)
    existing = db.execute(
        text("SELECT id FROM sevadar_document_type WHERE name = :n AND centre_id = :cid"),
        {"n": body.name, "cid": body.centre_id},
    ).first()
    if existing is None and code is not None:
        existing = db.execute(
            text(
                "SELECT id FROM sevadar_document_type "
                "WHERE centre_id = :cid AND UPPER(code) = :code"
            ),
            {"cid": body.centre_id, "code": code},
        ).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="A document type with this name or code already exists"
        )
    dt = SevadarDocumentType(
        centre_id=body.centre_id,
        name=body.name,
        code=code,
        is_required=body.is_required,
        allows_multiple=body.allows_multiple,
        requires_expiry=body.requires_expiry,
        created_by=current_user.id,
    )
    db.add(dt)
    db.flush()
    audit_service.record_registered(
        db,
        action="document_type.create",
        entity_type="sevadar_document_type",
        entity_id=dt.id,
        actor_id=current_user.id,
        centre_id=dt.centre_id,
        field="catalogue",
        old_value=None,
        new_value={
            "catalogue_label": dt.name,
            "code": dt.code,
            "is_required": dt.is_required,
            "allows_multiple": dt.allows_multiple,
            "requires_expiry": dt.requires_expiry,
            "is_active": dt.is_active,
        },
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A document type with this code already exists.",
        ) from None
    db.refresh(dt)
    return _type_read(dt)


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
    allowed_centre_ids_for_permission(access, "document_type.manage", dt.centre_id)
    data = body.model_dump(exclude_unset=True)
    if "code" in data:
        data["code"] = _normalise_code(data["code"])
        code = data["code"]
        if code is not None:
            clash = db.execute(
                text(
                    "SELECT id FROM sevadar_document_type "
                    "WHERE centre_id = :cid AND UPPER(code) = :code AND id != :id"
                ),
                {"cid": dt.centre_id, "code": code, "id": type_id},
            ).first()
            if clash:
                raise HTTPException(
                    status_code=409, detail="A document type with this code already exists."
                )
    before = {
        "name": dt.name,
        "code": dt.code,
        "is_required": dt.is_required,
        "allows_multiple": dt.allows_multiple,
        "requires_expiry": dt.requires_expiry,
        "is_active": dt.is_active,
    }
    for field, value in data.items():
        setattr(dt, field, value)
    dt.updated_by = current_user.id
    db.add(dt)
    after = {
        "name": dt.name,
        "code": dt.code,
        "is_required": dt.is_required,
        "allows_multiple": dt.allows_multiple,
        "requires_expiry": dt.requires_expiry,
        "is_active": dt.is_active,
    }
    audit_service.record_field_changes(
        db,
        entity_type="sevadar_document_type",
        entity_id=dt.id,
        actor_id=current_user.id,
        centre_id=dt.centre_id,
        before=before,
        after=after,
        action="document_type.update",
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A document type with this code already exists.",
        ) from None
    db.refresh(dt)
    return _type_read(dt)


_DOC_SELECT = (
    "SELECT sd.id, sd.sevadar_id, sd.document_type_id, dt.name AS document_type_name, "
    "sd.document_date, sd.expiry_date, sd.file_id, f.original_filename, f.size_bytes, "
    "sd.created_at, sd.waived_at, sd.waiver_note "
    "FROM sevadar_document sd "
    "JOIN sevadar_document_type dt ON dt.id = sd.document_type_id "
    "LEFT JOIN file f ON f.id = sd.file_id"
)


def _doc_record(row) -> SevadarDocumentRead:
    created_at = row.created_at
    uploaded_at = created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at)
    waived_at = row.waived_at
    waived_at_s = (
        None
        if waived_at is None
        else (waived_at.isoformat() if hasattr(waived_at, "isoformat") else str(waived_at))
    )
    return SevadarDocumentRead(
        id=row.id,
        sevadar_id=row.sevadar_id,
        document_type_id=row.document_type_id,
        document_type_name=row.document_type_name,
        document_date=row.document_date,
        expiry_date=row.expiry_date,
        file_id=row.file_id,
        original_filename=row.original_filename,
        size_bytes=row.size_bytes,
        uploaded_at=uploaded_at,
        waived_at=waived_at_s,
        waiver_note=row.waiver_note,
    )


def _active_docs_for_type(db, sevadar_id: str, document_type_id: str) -> list[SevadarDocument]:
    rows = db.execute(
        text(
            "SELECT id FROM sevadar_document "
            "WHERE sevadar_id = :sid AND document_type_id = :tid AND superseded_at IS NULL"
        ),
        {"sid": sevadar_id, "tid": document_type_id},
    ).all()
    docs: list[SevadarDocument] = []
    for row in rows:
        doc = db.get(SevadarDocument, row.id)
        if doc is not None:
            docs.append(doc)
    return docs


def _supersede_docs(
    db,
    docs: list[SevadarDocument],
    *,
    successor_id: str,
    by: str | None,
) -> list[str]:
    """Mark prior active docs superseded. Returns file ids to soft-delete after commit."""
    now = utc_now()
    file_ids: list[str] = []
    for doc in docs:
        if doc.file_id:
            file_ids.append(doc.file_id)
        doc.superseded_at = now
        doc.superseded_by_id = successor_id
        doc.updated_by = by
        db.add(doc)
    return file_ids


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
            f"{_DOC_SELECT} WHERE sd.sevadar_id = :sid AND sd.superseded_at IS NULL "
            "AND (sd.file_id IS NULL OR f.deleted_at IS NULL) "
            "ORDER BY sd.created_at DESC"
        ),
        {"sid": sevadar_id},
    ).all()
    return [_doc_record(r) for r in rows]


@router.get(
    "/sevadars/{sevadar_id}/document-checklist",
    response_model=list[DocumentChecklistItem],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def sevadar_document_checklist(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, sevadar_id: str
) -> list[DocumentChecklistItem]:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    types = db.execute(
        text(
            "SELECT id, name, code, is_required, requires_expiry FROM sevadar_document_type "
            "WHERE centre_id = :cid AND is_active = 1 ORDER BY name"
        ),
        {"cid": centre_id},
    ).all()
    today = date.today()
    items: list[DocumentChecklistItem] = []
    for dt in types:
        active = db.execute(
            text(
                "SELECT id, expiry_date, waived_at, file_id FROM sevadar_document "
                "WHERE sevadar_id = :sid AND document_type_id = :tid "
                "AND superseded_at IS NULL ORDER BY created_at DESC LIMIT 1"
            ),
            {"sid": sevadar_id, "tid": dt.id},
        ).first()
        if active is None:
            status_value = "missing"
            next_action = (
                "Upload required document" if dt.is_required else "Optional — upload if needed"
            )
            items.append(
                DocumentChecklistItem(
                    document_type_id=dt.id,
                    document_type_name=dt.name,
                    document_type_code=dt.code,
                    is_required=bool(dt.is_required),
                    requires_expiry=bool(dt.requires_expiry),
                    status=status_value,
                    next_action=next_action,
                )
            )
            continue
        expiry = active.expiry_date
        if isinstance(expiry, str):
            expiry = date.fromisoformat(expiry[:10])
        if active.waived_at is not None:
            status_value = "waived"
            next_action = "Waived — no further action"
        elif dt.requires_expiry and expiry is not None and expiry < today:
            status_value = "expired"
            next_action = "Upload a current document"
        elif active.file_id is None and active.waived_at is None:
            status_value = "missing"
            next_action = (
                "Upload required document" if dt.is_required else "Optional — upload if needed"
            )
        else:
            status_value = "present"
            next_action = "On file"
        items.append(
            DocumentChecklistItem(
                document_type_id=dt.id,
                document_type_name=dt.name,
                document_type_code=dt.code,
                is_required=bool(dt.is_required),
                requires_expiry=bool(dt.requires_expiry),
                status=status_value,
                document_id=active.id,
                expiry_date=expiry,
                next_action=next_action,
            )
        )
    return items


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
    expiry_date: date | None = Form(default=None),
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

    prior = (
        [] if doc_type.allows_multiple else _active_docs_for_type(db, sevadar_id, document_type_id)
    )
    replaced = bool(prior)
    doc = SevadarDocument(
        sevadar_id=sevadar_id,
        document_type_id=document_type_id,
        document_date=document_date,
        expiry_date=expiry_date,
        file_id=f.id,
        created_by=current_user.id,
    )
    db.add(doc)
    db.flush()
    retire_files: list[str] = []
    if prior:
        retire_files = _supersede_docs(db, prior, successor_id=doc.id, by=current_user.id)
    audit_service.record_registered(
        db,
        action="sevadar.document_replace" if replaced else "sevadar.document_upload",
        entity_type="sevadar_document",
        entity_id=doc.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="file_id",
        old_value="replaced" if replaced else None,
        new_value=f.id,
        reason=document_type_id,
    )
    db.commit()
    db.refresh(doc)
    for file_id in retire_files:
        soft_delete_file(db, file_id, current_user.id)

    row = db.execute(text(f"{_DOC_SELECT} WHERE sd.id = :id"), {"id": doc.id}).first()
    return _doc_record(row)


@router.post(
    "/sevadars/{sevadar_id}/documents/waive",
    response_model=SevadarDocumentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def waive_sevadar_document(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: DocumentWaiverCreate,
) -> SevadarDocumentRead:
    centre_id = _sevadar_centre_id(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)

    note = body.waiver_note.strip()
    if not note:
        raise HTTPException(status_code=400, detail="waiver_note is required")

    doc_type = db.get(SevadarDocumentType, body.document_type_id)
    if doc_type is None or doc_type.centre_id != centre_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document type not found")

    prior = (
        []
        if doc_type.allows_multiple
        else _active_docs_for_type(db, sevadar_id, body.document_type_id)
    )
    doc = SevadarDocument(
        sevadar_id=sevadar_id,
        document_type_id=body.document_type_id,
        file_id=None,
        waived_at=utc_now(),
        waiver_note=note[:255],
        created_by=current_user.id,
    )
    db.add(doc)
    db.flush()
    retire_files: list[str] = []
    if prior:
        retire_files = _supersede_docs(db, prior, successor_id=doc.id, by=current_user.id)
    audit_service.record_registered(
        db,
        action="sevadar.document_waive",
        entity_type="sevadar_document",
        entity_id=doc.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="waived_at",
        old_value=None,
        new_value="waived",
        reason=note[:255],
    )
    db.commit()
    db.refresh(doc)
    for file_id in retire_files:
        soft_delete_file(db, file_id, current_user.id)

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
    if doc is None or doc.sevadar_id != sevadar_id or doc.superseded_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_id = doc.file_id
    # Soft-supersede rather than hard-delete so history remains.
    doc.superseded_at = utc_now()
    doc.updated_by = current_user.id
    db.add(doc)
    audit_service.record_registered(
        db,
        action="sevadar.document_delete",
        entity_type="sevadar_document",
        entity_id=document_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="superseded_at",
        old_value=None,
        new_value="deleted",
        reason=sevadar_id,
    )
    db.commit()
    if file_id:
        soft_delete_file(db, file_id, current_user.id)
    return {"deleted": True}
