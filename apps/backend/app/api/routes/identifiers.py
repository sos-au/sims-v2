"""Exact, authenticated resolution of human and legacy identifiers."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.deps import CurrentAccess, CurrentUser, SessionDep, assert_centre_access
from app.models.identifier_alias import (
    IdentifierAliasRead,
    IdentifierErrorResponse,
    IdentifierResolveRequest,
    IdentifierSearchRequest,
    IdentifierSearchResponse,
    IdentifierSearchResult,
)
from app.services.identifiers import (
    ENTITY_PREFIXES,
    IdentifierError,
    IdentifierSearchRateLimit,
    alias_to_http_error,
    check_search_rate_limit,
    resolve_identifier,
    search_identifiers,
)

router = APIRouter(prefix="/identifiers", tags=["identifiers"])

ENTITY_PERMISSIONS = {
    "member": "member.read",
    "family": "member.read",
    "sevadar": "sevadar.read",
}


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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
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


@router.post(
    "/search",
    response_model=IdentifierSearchResponse,
    responses={
        403: {
            "model": IdentifierErrorResponse,
            "description": "Centre or entity permission denied",
        },
        429: {"model": IdentifierErrorResponse, "description": "Search rate limit exceeded"},
    },
)
def search_aliases(
    *,
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: IdentifierSearchRequest,
) -> IdentifierSearchResponse:
    """Search names and identifiers without placing terms in URLs or caches."""
    response.headers["Cache-Control"] = "no-store"
    if request.query_params:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[
                {
                    "loc": ["query"],
                    "msg": "Search terms must be sent in the request body",
                    "type": "extra_forbidden",
                }
            ],
            headers={"Cache-Control": "no-store"},
        )
    assert_centre_access(access, body.centre_id)
    try:
        check_search_rate_limit(f"{current_user.id}:{body.centre_id}")
    except IdentifierSearchRateLimit as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc
    requested_types = (body.entity_type,) if body.entity_type else tuple(ENTITY_PREFIXES)
    for entity_type in requested_types:
        permission = ENTITY_PERMISSIONS.get(entity_type)
        if permission is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=[
                    {
                        "loc": ["body", "entity_type"],
                        "msg": "Unsupported identifier entity type",
                        "type": "literal_error",
                    }
                ],
            )
        if permission not in access.permissions_for(body.centre_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires permission: {permission}",
            )
    scoped_permissions = access.permissions_for(body.centre_id)
    items, truncated = search_identifiers(
        db,
        centre_id=body.centre_id,
        term=body.term,
        entity_types=requested_types,
        include_phone=(
            ("member" in requested_types and "member.read" in scoped_permissions)
            or ("sevadar" in requested_types and "sevadar.read" in scoped_permissions)
        ),
        limit=body.limit,
    )
    return IdentifierSearchResponse(
        items=[IdentifierSearchResult.model_validate(item) for item in items],
        truncated=truncated,
    )
