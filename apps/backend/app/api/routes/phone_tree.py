"""Spreadsheet-based phone-tree campaign API."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, or_, text
from sqlmodel import Field, SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_permission,
    require_permission,
    require_privileged_permission,
)
from app.core.config import settings
from app.core.time import utc_now
from app.models.phone_tree import (
    PhoneTreeAssignment,
    PhoneTreeCaller,
    PhoneTreeCampaign,
    PhoneTreeCampaignCreate,
    PhoneTreeCampaignStatus,
    PhoneTreeTeam,
    PhoneTreeUpload,
)
from app.models.sangat import Sangat
from app.services import audit_service
from app.services.phone_tree import (
    build_campaign_zip,
    decrypt_password,
    distribute_participants,
    encrypt_password,
    generate_workbook_password,
    parse_returned_workbook,
    safe_filename,
    select_participants,
    source_filters_json,
)

router = APIRouter(prefix="/phone-tree", tags=["phone-tree"])


class PhoneTreeCampaignListItem(SQLModel):
    id: str
    centre_id: str
    name: str
    status: str
    participant_count: int
    completed_count: int
    caller_count: int
    created_at: str
    generated_at: str | None = None


class PhoneTreeCallerRead(SQLModel):
    id: str
    name: str
    file_name: str
    position: int
    assigned_count: int
    completed_count: int


class PhoneTreeTeamRead(SQLModel):
    id: str
    name: str
    team_leader_name: str
    position: int
    assigned_count: int
    completed_count: int
    callers: list[PhoneTreeCallerRead] = Field(default_factory=list)


class PhoneTreeAssignmentRead(SQLModel):
    id: str
    list_order: int
    first_name: str | None = None
    last_name: str | None = None
    mobile: str | None = None
    suburb: str | None = None
    team_name: str
    team_leader_name: str
    caller_name: str
    caller_file_name: str
    phone_call_status: str | None = None
    management_response_required: bool | None = None
    language_callback_required: bool | None = None
    additional_comments: str | None = None


class PhoneTreeCampaignDetail(SQLModel):
    id: str
    centre_id: str
    name: str
    status: str
    source_filters: dict[str, Any]
    participant_count: int
    completed_count: int
    outstanding_count: int
    management_response_count: int
    language_callback_count: int
    outcome_counts: dict[str, int]
    created_at: str
    generated_at: str | None = None
    teams: list[PhoneTreeTeamRead] = Field(default_factory=list)


class PhoneTreeAssignmentList(SQLModel):
    total: int
    items: list[PhoneTreeAssignmentRead] = Field(default_factory=list)


class UploadFileResult(SQLModel):
    filename: str
    imported_rows: int = 0
    rejected_rows: int = 0
    error: str | None = None


class UploadResult(SQLModel):
    files: list[UploadFileResult]
    imported_rows: int
    rejected_rows: int


def _campaign_or_404(db: SessionDep, campaign_id: str) -> PhoneTreeCampaign:
    campaign = db.get(PhoneTreeCampaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phone tree not found")
    return campaign


def _campaign_rows(
    db: SessionDep, campaign_id: str
) -> tuple[
    list[PhoneTreeTeam],
    list[tuple[PhoneTreeCaller, PhoneTreeTeam]],
    list[PhoneTreeAssignment],
]:
    teams = list(
        db.exec(
            select(PhoneTreeTeam)
            .where(PhoneTreeTeam.campaign_id == campaign_id)
            .order_by(PhoneTreeTeam.position, PhoneTreeTeam.id)
        ).all()
    )
    team_by_id = {team.id: team for team in teams}
    callers_only = list(
        db.exec(
            select(PhoneTreeCaller)
            .where(PhoneTreeCaller.team_id.in_(list(team_by_id) or ["__none__"]))
            .order_by(PhoneTreeCaller.position, PhoneTreeCaller.id)
        ).all()
    )
    callers = [(caller, team_by_id[caller.team_id]) for caller in callers_only]
    assignments = list(
        db.exec(
            select(PhoneTreeAssignment)
            .where(PhoneTreeAssignment.campaign_id == campaign_id)
            .order_by(
                PhoneTreeAssignment.team_id,
                PhoneTreeAssignment.caller_id,
                PhoneTreeAssignment.list_order,
            )
        ).all()
    )
    return teams, callers, assignments


def _detail(db: SessionDep, campaign: PhoneTreeCampaign) -> PhoneTreeCampaignDetail:
    teams, callers, assignments = _campaign_rows(db, campaign.id)
    assigned_by_caller = Counter(item.caller_id for item in assignments)
    complete_by_caller = Counter(
        item.caller_id for item in assignments if item.phone_call_status is not None
    )
    assigned_by_team = Counter(item.team_id for item in assignments)
    complete_by_team = Counter(item.team_id for item in assignments if item.phone_call_status)
    callers_by_team: dict[str, list[PhoneTreeCallerRead]] = {}
    for caller, _team in callers:
        callers_by_team.setdefault(caller.team_id, []).append(
            PhoneTreeCallerRead(
                id=caller.id,
                name=caller.name,
                file_name=caller.file_name,
                position=caller.position,
                assigned_count=assigned_by_caller[caller.id],
                completed_count=complete_by_caller[caller.id],
            )
        )
    completed = sum(1 for item in assignments if item.phone_call_status)
    return PhoneTreeCampaignDetail(
        id=campaign.id,
        centre_id=campaign.centre_id,
        name=campaign.name,
        status=campaign.status.value,
        source_filters=json.loads(campaign.source_filters_json or "{}"),
        participant_count=len(assignments),
        completed_count=completed,
        outstanding_count=len(assignments) - completed,
        management_response_count=sum(
            1 for item in assignments if item.management_response_required is True
        ),
        language_callback_count=sum(
            1 for item in assignments if item.language_callback_required is True
        ),
        outcome_counts=dict(
            sorted(
                Counter(
                    item.phone_call_status for item in assignments if item.phone_call_status
                ).items()
            )
        ),
        created_at=campaign.created_at.isoformat(),
        generated_at=campaign.generated_at.isoformat() if campaign.generated_at else None,
        teams=[
            PhoneTreeTeamRead(
                id=team.id,
                name=team.name,
                team_leader_name=team.team_leader_name,
                position=team.position,
                assigned_count=assigned_by_team[team.id],
                completed_count=complete_by_team[team.id],
                callers=callers_by_team.get(team.id, []),
            )
            for team in teams
        ],
    )


@router.get(
    "/campaigns",
    response_model=list[PhoneTreeCampaignListItem],
    dependencies=[Depends(require_permission("phone_tree.read"))],
)
def list_campaigns(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
) -> list[PhoneTreeCampaignListItem]:
    scoped = allowed_centre_ids_for_permission(access, "phone_tree.read", centre_id)
    stmt = select(PhoneTreeCampaign).order_by(PhoneTreeCampaign.created_at.desc())
    if scoped is not None:
        stmt = stmt.where(PhoneTreeCampaign.centre_id.in_(scoped))
    campaigns = list(db.exec(stmt).all())
    items: list[PhoneTreeCampaignListItem] = []
    for campaign in campaigns:
        teams, callers, assignments = _campaign_rows(db, campaign.id)
        _ = teams
        items.append(
            PhoneTreeCampaignListItem(
                id=campaign.id,
                centre_id=campaign.centre_id,
                name=campaign.name,
                status=campaign.status.value,
                participant_count=len(assignments),
                completed_count=sum(1 for item in assignments if item.phone_call_status),
                caller_count=len(callers),
                created_at=campaign.created_at.isoformat(),
                generated_at=campaign.generated_at.isoformat() if campaign.generated_at else None,
            )
        )
    return items


@router.post(
    "/campaigns",
    response_model=PhoneTreeCampaignDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("phone_tree.write"))],
)
def create_campaign(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: PhoneTreeCampaignCreate,
) -> PhoneTreeCampaignDetail:
    assert_centre_permission(access, "phone_tree.write", body.centre_id)
    if not body.teams:
        raise HTTPException(status_code=422, detail="At least one team is required")
    if any(not team.callers for team in body.teams):
        raise HTTPException(status_code=422, detail="Every team needs at least one caller")
    filters = body.source_filters.model_dump(exclude_none=True)
    selected_ids = list(dict.fromkeys(body.sangat_ids))
    if len(selected_ids) > 10000:
        raise HTTPException(
            status_code=422,
            detail="A phone tree can contain at most 10,000 people",
        )
    if selected_ids:
        available_count = int(
            db.exec(
                select(func.count())
                .select_from(Sangat)
                .where(
                    Sangat.id.in_(selected_ids),
                    Sangat.centre_id == body.centre_id,
                )
            ).one()
        )
        if available_count != len(selected_ids):
            raise HTTPException(
                status_code=422,
                detail="One or more selected Sangat people are unavailable in this centre",
            )
    participants = select_participants(
        db,
        centre_id=body.centre_id,
        filters=filters,
        selected_ids=selected_ids or None,
    )
    if not participants:
        raise HTTPException(status_code=422, detail="No Sangat people match these filters")
    campaign = PhoneTreeCampaign(
        centre_id=body.centre_id,
        name=body.name.strip(),
        source_filters_json=source_filters_json(filters),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(campaign)
    db.flush()

    caller_pairs: list[tuple[PhoneTreeCaller, PhoneTreeTeam]] = []
    used_file_names: set[str] = set()
    for team_index, team_input in enumerate(body.teams, start=1):
        team = PhoneTreeTeam(
            campaign_id=campaign.id,
            name=team_input.name.strip(),
            team_leader_name=team_input.team_leader_name.strip(),
            position=team_index,
            created_by=current_user.id,
            updated_by=current_user.id,
        )
        db.add(team)
        db.flush()
        for caller_index, caller_input in enumerate(team_input.callers, start=1):
            base = (
                f"T{team_index:02d}C{caller_index:02d}_"
                f"{safe_filename(team_input.team_leader_name)}_{safe_filename(caller_input.name)}"
            )
            file_name = f"{base}.xlsx"
            suffix = 2
            while file_name.casefold() in used_file_names:
                file_name = f"{base}_{suffix}.xlsx"
                suffix += 1
            used_file_names.add(file_name.casefold())
            caller = PhoneTreeCaller(
                team_id=team.id,
                name=caller_input.name.strip(),
                position=caller_index,
                file_name=file_name,
                password_ciphertext=encrypt_password(generate_workbook_password()),
                created_by=current_user.id,
                updated_by=current_user.id,
            )
            db.add(caller)
            db.flush()
            caller_pairs.append((caller, team))

    assignments = distribute_participants(
        participants,
        caller_pairs,
        campaign_id=campaign.id,
        actor_id=current_user.id,
    )
    db.add_all(assignments)
    audit_service.record_registered(
        db,
        action="phone_tree.campaign.create",
        entity_type="phone_tree_campaign",
        entity_id=campaign.id,
        actor_id=current_user.id,
        centre_id=campaign.centre_id,
        field="participant_count",
        old_value=None,
        new_value=len(assignments),
    )
    db.commit()
    db.refresh(campaign)
    return _detail(db, campaign)


@router.get(
    "/campaigns/{campaign_id}",
    response_model=PhoneTreeCampaignDetail,
    dependencies=[Depends(require_permission("phone_tree.read"))],
)
def get_campaign(
    *, db: SessionDep, access: CurrentAccess, campaign_id: str
) -> PhoneTreeCampaignDetail:
    campaign = _campaign_or_404(db, campaign_id)
    assert_centre_permission(access, "phone_tree.read", campaign.centre_id)
    return _detail(db, campaign)


@router.get(
    "/campaigns/{campaign_id}/assignments",
    response_model=PhoneTreeAssignmentList,
    dependencies=[Depends(require_permission("phone_tree.read"))],
)
def list_campaign_assignments(
    *,
    db: SessionDep,
    access: CurrentAccess,
    campaign_id: str,
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PhoneTreeAssignmentList:
    """Return one page of a campaign's frozen participant allocations."""
    campaign = _campaign_or_404(db, campaign_id)
    assert_centre_permission(access, "phone_tree.read", campaign.centre_id)

    criteria = [PhoneTreeAssignment.campaign_id == campaign_id]
    term = (search or "").strip().casefold()
    if term:
        pattern = f"%{term}%"
        criteria.append(
            or_(
                func.lower(func.coalesce(PhoneTreeAssignment.first_name, "")).like(pattern),
                func.lower(func.coalesce(PhoneTreeAssignment.last_name, "")).like(pattern),
                func.lower(func.coalesce(PhoneTreeAssignment.mobile, "")).like(pattern),
                func.lower(func.coalesce(PhoneTreeAssignment.suburb, "")).like(pattern),
                func.lower(PhoneTreeTeam.name).like(pattern),
                func.lower(PhoneTreeTeam.team_leader_name).like(pattern),
                func.lower(PhoneTreeCaller.name).like(pattern),
            )
        )

    base = (
        select(PhoneTreeAssignment, PhoneTreeTeam, PhoneTreeCaller)
        .join(PhoneTreeTeam, PhoneTreeTeam.id == PhoneTreeAssignment.team_id)
        .join(PhoneTreeCaller, PhoneTreeCaller.id == PhoneTreeAssignment.caller_id)
        .where(*criteria)
    )
    count_stmt = (
        select(func.count())
        .select_from(PhoneTreeAssignment)
        .join(PhoneTreeTeam, PhoneTreeTeam.id == PhoneTreeAssignment.team_id)
        .join(PhoneTreeCaller, PhoneTreeCaller.id == PhoneTreeAssignment.caller_id)
        .where(*criteria)
    )
    total = int(db.exec(count_stmt).one())
    rows = db.exec(
        base.order_by(
            PhoneTreeTeam.position,
            PhoneTreeCaller.position,
            PhoneTreeAssignment.list_order,
        )
        .offset(offset)
        .limit(limit)
    ).all()
    return PhoneTreeAssignmentList(
        total=total,
        items=[
            PhoneTreeAssignmentRead(
                id=assignment.id,
                list_order=assignment.list_order,
                first_name=assignment.first_name,
                last_name=assignment.last_name,
                mobile=assignment.mobile,
                suburb=assignment.suburb,
                team_name=team.name,
                team_leader_name=team.team_leader_name,
                caller_name=caller.name,
                caller_file_name=caller.file_name,
                phone_call_status=assignment.phone_call_status,
                management_response_required=assignment.management_response_required,
                language_callback_required=assignment.language_callback_required,
                additional_comments=assignment.additional_comments,
            )
            for assignment, team, caller in rows
        ],
    )


@router.delete(
    "/campaigns/{campaign_id}",
    dependencies=[Depends(require_permission("phone_tree.write"))],
)
def delete_campaign(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    campaign_id: str,
) -> dict[str, bool]:
    """Permanently delete a phone tree and its frozen allocation/results."""
    campaign = _campaign_or_404(db, campaign_id)
    assert_centre_permission(access, "phone_tree.write", campaign.centre_id)
    centre_id = campaign.centre_id
    campaign_name = campaign.name

    # FK-safe order: uploads/assignments -> callers -> teams -> campaign.
    db.execute(
        text("DELETE FROM phone_tree_upload WHERE campaign_id = :campaign_id"),
        {"campaign_id": campaign_id},
    )
    db.execute(
        text("DELETE FROM phone_tree_assignment WHERE campaign_id = :campaign_id"),
        {"campaign_id": campaign_id},
    )
    db.execute(
        text(
            "DELETE FROM phone_tree_caller WHERE team_id IN ("
            "SELECT id FROM phone_tree_team WHERE campaign_id = :campaign_id)"
        ),
        {"campaign_id": campaign_id},
    )
    db.execute(
        text("DELETE FROM phone_tree_team WHERE campaign_id = :campaign_id"),
        {"campaign_id": campaign_id},
    )
    db.delete(campaign)
    audit_service.record_registered(
        db,
        action="phone_tree.campaign.delete",
        entity_type="phone_tree_campaign",
        entity_id=campaign_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="name",
        old_value=campaign_name,
        new_value=None,
    )
    db.commit()
    return {"deleted": True}


@router.post(
    "/campaigns/{campaign_id}/generate",
    dependencies=[Depends(require_privileged_permission("phone_tree.export"))],
)
def generate_campaign_files(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    campaign_id: str,
) -> Response:
    campaign = _campaign_or_404(db, campaign_id)
    assert_centre_permission(access, "phone_tree.export", campaign.centre_id)
    _teams, callers, assignments = _campaign_rows(db, campaign.id)
    if not callers or not assignments:
        raise HTTPException(status_code=409, detail="This phone tree has no caller assignments")
    content = build_campaign_zip(campaign, callers, assignments)
    campaign.generated_at = utc_now()
    campaign.status = PhoneTreeCampaignStatus.GENERATED
    campaign.updated_by = current_user.id
    audit_service.record_registered(
        db,
        action="phone_tree.files.generate",
        entity_type="phone_tree_campaign",
        entity_id=campaign.id,
        actor_id=current_user.id,
        centre_id=campaign.centre_id,
        field="caller_file_count",
        old_value=None,
        new_value=len(callers),
    )
    db.add(campaign)
    db.commit()
    filename = f"phone_tree_{safe_filename(campaign.name)}.zip"
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _expanded_uploads(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    expanded: list[tuple[str, bytes]] = []
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    for upload in files:
        content = upload.file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise HTTPException(status_code=413, detail=f"{upload.filename} is too large")
        filename = Path(upload.filename or "upload.xlsx").name
        if filename.lower().endswith(".zip"):
            try:
                with ZipFile(BytesIO(content)) as archive:
                    for member in archive.infolist():
                        if member.is_dir() or not member.filename.lower().endswith(".xlsx"):
                            continue
                        if len(expanded) >= 100:
                            raise HTTPException(
                                status_code=422, detail="Upload contains too many files"
                            )
                        member_name = Path(member.filename).name
                        if member_name.casefold() in {
                            "master calling allocation.xlsx",
                            "password master.xlsx",
                        } or member_name.startswith("~$"):
                            continue
                        member_content = archive.read(member)
                        if len(member_content) > max_bytes:
                            raise HTTPException(
                                status_code=413, detail=f"{member_name} is too large"
                            )
                        expanded.append((member_name, member_content))
            except BadZipFile as exc:
                raise HTTPException(
                    status_code=422, detail=f"{filename} is not a valid ZIP"
                ) from exc
        elif filename.lower().endswith(".xlsx"):
            expanded.append((filename, content))
    if not expanded:
        raise HTTPException(
            status_code=422,
            detail="Upload XLSX files or a ZIP containing XLSX files",
        )
    return expanded


@router.post(
    "/campaigns/{campaign_id}/uploads",
    response_model=UploadResult,
    dependencies=[Depends(require_privileged_permission("phone_tree.import"))],
)
def upload_completed_files(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    campaign_id: str,
    files: Annotated[list[UploadFile], File(...)],
) -> UploadResult:
    campaign = _campaign_or_404(db, campaign_id)
    assert_centre_permission(access, "phone_tree.import", campaign.centre_id)
    _teams, caller_pairs, assignments = _campaign_rows(db, campaign.id)
    callers = {caller.id: caller for caller, _team in caller_pairs}
    assignments_by_id = {item.id: item for item in assignments}
    all_passwords = [decrypt_password(caller.password_ciphertext) for caller in callers.values()]
    results: list[UploadFileResult] = []
    imported_total = 0
    rejected_total = 0

    for filename, content in _expanded_uploads(files):
        try:
            named = next(
                (
                    caller
                    for caller in callers.values()
                    if caller.file_name.casefold() == filename.casefold()
                ),
                None,
            )
            if named:
                named_password = decrypt_password(named.password_ciphertext)
                passwords = [named_password] + [
                    password for password in all_passwords if password != named_password
                ]
            else:
                passwords = all_passwords
            parsed = parse_returned_workbook(content, passwords)
            metadata = parsed["metadata"]
            if metadata.get("campaign_id") != campaign.id:
                raise ValueError("Workbook belongs to a different phone tree")
            caller_id = str(metadata.get("caller_id") or "")
            if caller_id not in callers:
                raise ValueError("Workbook caller is not part of this phone tree")
            imported = 0
            rejected = 0
            for row in parsed["rows"]:
                assignment = assignments_by_id.get(row["assignment_id"])
                if assignment is None or assignment.caller_id != caller_id:
                    rejected += 1
                    continue
                assignment.phone_call_status = row["phone_call_status"]
                assignment.management_response_required = row["management_response_required"]
                assignment.language_callback_required = row["language_callback_required"]
                assignment.additional_comments = row["additional_comments"]
                assignment.imported_at = utc_now()
                assignment.imported_filename = filename
                assignment.updated_by = current_user.id
                db.add(assignment)
                imported += 1
            db.add(
                PhoneTreeUpload(
                    campaign_id=campaign.id,
                    filename=filename,
                    content_hash=hashlib.sha256(content).hexdigest(),
                    imported_rows=imported,
                    rejected_rows=rejected,
                    uploaded_at=utc_now(),
                    uploaded_by_user_id=current_user.id,
                    created_by=current_user.id,
                    updated_by=current_user.id,
                )
            )
            imported_total += imported
            rejected_total += rejected
            results.append(
                UploadFileResult(filename=filename, imported_rows=imported, rejected_rows=rejected)
            )
        except Exception as exc:
            rejected_total += 1
            results.append(UploadFileResult(filename=filename, rejected_rows=1, error=str(exc)))

    db.flush()
    completed_count = db.exec(
        select(func.count())
        .select_from(PhoneTreeAssignment)
        .where(PhoneTreeAssignment.campaign_id == campaign.id)
        .where(PhoneTreeAssignment.phone_call_status.is_not(None))
    ).one()
    total_count = db.exec(
        select(func.count())
        .select_from(PhoneTreeAssignment)
        .where(PhoneTreeAssignment.campaign_id == campaign.id)
    ).one()
    if completed_count and completed_count == total_count:
        campaign.status = PhoneTreeCampaignStatus.COMPLETE
    elif completed_count:
        campaign.status = PhoneTreeCampaignStatus.PARTIAL
    elif campaign.generated_at:
        campaign.status = PhoneTreeCampaignStatus.GENERATED
    campaign.updated_by = current_user.id
    db.add(campaign)
    audit_service.record_registered(
        db,
        action="phone_tree.results.upload",
        entity_type="phone_tree_campaign",
        entity_id=campaign.id,
        actor_id=current_user.id,
        centre_id=campaign.centre_id,
        field="imported_rows",
        old_value=None,
        new_value=imported_total,
    )
    db.commit()
    return UploadResult(files=results, imported_rows=imported_total, rejected_rows=rejected_total)
