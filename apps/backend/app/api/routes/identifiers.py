"""Exact, authenticated resolution of human and legacy identifiers."""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentAccess, SessionDep, assert_centre_access
from app.models.identifier_alias import IdentifierAliasRead, IdentifierResolveRequest
from app.services.identifiers import IdentifierError, alias_to_http_error, resolve_identifier

router = APIRouter(prefix="/identifiers", tags=["identifiers"])


@router.post("/resolve", response_model=IdentifierAliasRead)
def resolve_alias(
    *,
    db: SessionDep,
    access: CurrentAccess,
    body: IdentifierResolveRequest,
) -> IdentifierAliasRead:
    """Resolve an exact alias without widening the caller's centre scope."""
    required_permission = {
        "member": "member.read",
        "family": "member.read",
        "sevadar": "sevadar.read",
    }.get(body.entity_type)
    if required_permission is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported identifier entity type",
        )
    if required_permission not in access.permissions_for(body.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {required_permission}",
        )
    assert_centre_access(access, body.centre_id)
    try:
        alias = resolve_identifier(
            db,
            external_id=body.external_id,
            entity_type=body.entity_type,
            centre_id=body.centre_id,
            namespace=body.namespace,
            identifier_type=body.identifier_type,
        )
    except IdentifierError as exc:
        raise alias_to_http_error(exc) from exc
    if alias is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Identifier not found")
    return IdentifierAliasRead.model_validate(alias, from_attributes=True)
