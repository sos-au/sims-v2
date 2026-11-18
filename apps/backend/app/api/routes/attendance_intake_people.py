"""Review-by-person and bulk routes of the attendance import (spec sections 9 and 10)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_permission,
    require_permission,
)
from app.models.attendance_reconciliation import (
    AcceptClearApplyCommand,
    AcceptClearItem,
    ActionResult,
    BulkAssignCommand,
    BulkDeleteCommand,
    BulkTagCommand,
    CandidateRead,
    ImportSummary,
    PeoplePage,
    PeopleTablePage,
    PersonMatchCommand,
    RowRefRead,
)
from app.services import attendance_import_actions as actions
from app.services import attendance_import_bulk as bulk
from app.services import attendance_import_people as people
from app.services.attendance_import_rows import import_centre_id
from app.services.auth import EffectiveAccess
from app.services.card_messages import refusal

router = APIRouter(prefix="/attendance-intake", tags=["attendance-intake"])

GRANT_FIX = "Ask a national administrator to give you one of those permissions."
SEARCH_CODES = frozenset({"attendance_import.match", "attendance_import.bulk"})
SEARCH_REFUSED = refusal(
    "Search for a sevadar",
    "your role cannot match imported check-ins or use bulk actions",
    GRANT_FIX,
)
GUIDED_CODES = frozenset({"attendance_import.match", "attendance_import.delete"})
GUIDED_REFUSED = refusal(
    "Show the people to review",
    "your role cannot match or delete imported check-ins",
    GRANT_FIX,
)


def _refs(rows: Sequence[RowRefRead]) -> list[actions.RowRef]:
    return [actions.RowRef(record_id=row.record_id, row_version=row.row_version) for row in rows]


def _photo_centres(access: EffectiveAccess, centre_id: str) -> frozenset[str]:
    """Centres whose sevadar photos the file route would serve to this user."""
    return (
        frozenset({centre_id})
        if "sevadar.read" in access.permissions_for(centre_id)
        else frozenset()
    )


def _assert_operator(
    access: EffectiveAccess, centre_id: str, codes: frozenset[str], refused: str
) -> None:
    """These reads show sevadar mobiles and emails; read-only users get names only."""
    if not codes & access.permissions_for(centre_id):
        raise HTTPException(status_code=403, detail=refused)


@router.get(
    "/summary",
    response_model=ImportSummary,
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def get_summary(*, db: SessionDep, access: CurrentAccess) -> ImportSummary:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    return people.import_summary(db, centre_id=centre_id)


@router.get(
    "/people",
    response_model=PeoplePage,
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def get_people(
    *,
    db: SessionDep,
    access: CurrentAccess,
    view: people.View = "review",
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=people.PERSON_CAP),
    person_key: str | None = Query(default=None, max_length=64),
) -> PeoplePage:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    _assert_operator(access, centre_id, GUIDED_CODES, GUIDED_REFUSED)
    return people.list_people(
        db,
        centre_id=centre_id,
        view=view,
        limit=limit,
        offset=offset,
        person_key=person_key,
        photo_centres=_photo_centres(access, centre_id),
    )


@router.get(
    "/people-table",
    response_model=PeopleTablePage,
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def get_people_table(
    *,
    db: SessionDep,
    access: CurrentAccess,
    search: str | None = Query(default=None, max_length=100),
    status: people.TableStatus | None = None,
    likely_contractor: people.ContractorMode = "hide",
    batch_id: str | None = Query(default=None, max_length=36),
    visitor_status: str | None = Query(default=None, max_length=64),
    event_from: datetime | None = None,
    event_to: datetime | None = None,
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=people.PERSON_CAP),
) -> PeopleTablePage:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    filters = people.PeopleFilters(
        search=search,
        status=status,
        likely_contractor=likely_contractor,
        batch_id=batch_id,
        visitor_status=visitor_status,
        event_from=event_from,
        event_to=event_to,
    )
    return people.people_table(db, centre_id=centre_id, filters=filters, limit=limit, offset=offset)


@router.get(
    "/sevadar-search",
    response_model=list[CandidateRead],
    dependencies=[Depends(require_permission("attendance_import.read"))],
)
def find_sevadars(
    *,
    db: SessionDep,
    access: CurrentAccess,
    q: str = Query(min_length=2, max_length=100),
) -> list[CandidateRead]:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.read", centre_id)
    _assert_operator(access, centre_id, SEARCH_CODES, SEARCH_REFUSED)
    return people.search_sevadars(
        db, centre_id=centre_id, q=q, photo_centres=_photo_centres(access, centre_id)
    )


@router.post(
    "/people/match",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.match"))],
)
def match_whole_person(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, body: PersonMatchCommand
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.match", centre_id)
    result = people.match_person(
        db,
        centre_id=centre_id,
        person_key=body.person_key,
        target_id=body.target_id,
        rows=_refs(body.rows),
        actor_id=current_user.id,
    )
    db.commit()
    return result


@router.post(
    "/bulk/accept-clear/preview",
    response_model=list[AcceptClearItem],
    dependencies=[Depends(require_permission("attendance_import.bulk"))],
)
def preview_accept_clear(*, db: SessionDep, access: CurrentAccess) -> list[AcceptClearItem]:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.bulk", centre_id)
    return bulk.preview_accept_clear(db, centre_id=centre_id)


@router.post(
    "/bulk/accept-clear/apply",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.bulk"))],
)
def apply_accept_clear(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    body: AcceptClearApplyCommand,
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.bulk", centre_id)
    result = bulk.apply_accept_clear(
        db, centre_id=centre_id, items=body.items, actor_id=current_user.id
    )
    db.commit()
    return result


@router.post(
    "/bulk/assign",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.bulk"))],
)
def bulk_assign(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, body: BulkAssignCommand
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.bulk", centre_id)
    result = actions.match_records(
        db,
        centre_id=centre_id,
        target_id=body.target_id,
        rows=_refs(body.rows),
        actor_id=current_user.id,
        kind="BULK_ASSIGN",
        reason=body.reason,
    )
    db.commit()
    return result


@router.post(
    "/bulk/delete",
    response_model=ActionResult,
    dependencies=[
        Depends(require_permission("attendance_import.bulk")),
        Depends(require_permission("attendance_import.delete")),
    ],
)
def bulk_delete(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, body: BulkDeleteCommand
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.bulk", centre_id)
    assert_centre_permission(access, "attendance_import.delete", centre_id)
    result = actions.delete_records(
        db,
        centre_id=centre_id,
        rows=_refs(body.rows),
        actor_id=current_user.id,
        reason_code=body.reason_code,
        reason_text=body.reason_text,
        kind="BULK_DELETE",
    )
    db.commit()
    return result


@router.post(
    "/bulk/tag",
    response_model=ActionResult,
    dependencies=[Depends(require_permission("attendance_import.bulk"))],
)
def bulk_tag(
    *, db: SessionDep, access: CurrentAccess, current_user: CurrentUser, body: BulkTagCommand
) -> ActionResult:
    centre_id = import_centre_id(db)
    assert_centre_permission(access, "attendance_import.bulk", centre_id)
    result = actions.set_tag(
        db,
        centre_id=centre_id,
        record_ids=body.record_ids,
        likely_contractor=body.likely_contractor,
        actor_id=current_user.id,
        kind="BULK_TAG",
    )
    db.commit()
    return result
