"""Rotation service — business logic for RotationCycle and RotationProposal.

Kept out of route handlers to remain testable and reusable.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, select

import app.models  # noqa: F401 — ensures all table classes are registered with SQLAlchemy
from app.core.time import centre_today
from app.models.rotation import (
    ProposalAction,
    ProposalStatus,
    RotationCycle,
    RotationLeadFeedback,
    RotationProposal,
)
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import audit_service
from app.services.display_time import database_today
from app.services.files import photo_url as _photo_url

# ---------------------------------------------------------------------------
# Cycle helpers
# ---------------------------------------------------------------------------


def _sunday_days(start: date, end: date) -> list[date]:
    """Return bounded Sunday dates in an inclusive date range."""
    first = start + timedelta(days=(6 - start.weekday()) % 7)
    if first > end:
        return []
    count = (end - first).days // 7 + 1
    return [first + timedelta(days=7 * offset) for offset in range(count)]


def get_cycle_or_404(db: Session, cycle_id: str) -> RotationCycle:
    cycle = db.get(RotationCycle, cycle_id)
    from fastapi import HTTPException, status

    if cycle is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Rotation cycle not found"
        )
    return cycle


def build_cycle_summary(db: Session, cycle: RotationCycle) -> dict[str, Any]:
    """Return a summary dict with proposal counts keyed by action and confirmation status."""
    proposals = db.exec(
        select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle.id)
    ).all()

    total = len(proposals)
    confirmed = sum(1 for p in proposals if p.status == ProposalStatus.CONFIRMED)
    by_action: dict[str, int] = {}
    for p in proposals:
        by_action[p.action.value] = by_action.get(p.action.value, 0) + 1

    return {
        "total_proposals": total,
        "confirmed_proposals": confirmed,
        "by_action": by_action,
    }


# ---------------------------------------------------------------------------
# Generate proposals
# ---------------------------------------------------------------------------


def generate_proposals_for_cycle(db: Session, cycle: RotationCycle, created_by: str) -> int:
    """Create KEEP proposals for every active sevadar in cycle's centre+category
    who does not already have a proposal in this cycle.

    Returns the number of newly created proposals.
    """
    # Collect sangat_ids already in this cycle
    existing_sangat_ids = set(
        db.exec(
            select(RotationProposal.sangat_id).where(RotationProposal.rotation_cycle_id == cycle.id)
        ).all()
    )

    # Walk the seva_area tree: find all depth-2 leaves under the category
    # category_area_id is a depth-0 node
    category_id = cycle.category_area_id

    # depth-1 areas under this category
    area_ids = list(
        db.exec(
            select(SevaArea.id).where(
                SevaArea.parent_id == category_id,
                SevaArea.depth == 1,
            )
        ).all()
    )

    # depth-2 leaves under those areas
    leaf_ids = list(
        db.exec(
            select(SevaArea.id).where(
                SevaArea.parent_id.in_(area_ids),
                SevaArea.depth == 2,
            )
        ).all()
    )

    # Also include depth-1 areas directly used as leaves (in case tree is 2 levels)
    all_leaf_ids = set(leaf_ids) | set(area_ids)

    if not all_leaf_ids:
        return 0

    # Find active sevas in this centre for those leaf areas
    # We need sevadar -> sangat -> centre join
    # centre comes from the event's centre
    from app.models.seva_area import Event  # noqa: F401

    stmt = (
        select(
            Seva.sevadar_id,
            Seva.seva_area_id,
            Seva.start_date,
            Sangat.id.label("sangat_id"),
        )
        .join(Sevadar, Sevadar.id == Seva.sevadar_id)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .join(Event, Event.id == Seva.event_id)
        .where(
            Seva.status == SevaStatus.ACTIVE,
            Seva.seva_area_id.in_(list(all_leaf_ids)),
            Event.centre_id == cycle.centre_id,
            Sangat.centre_id == cycle.centre_id,
            Sangat.status == SangatStatus.ACTIVE,
            Sevadar.status == SevadarStatus.ACTIVE,
        )
    )

    rows = db.exec(stmt).all()

    # Deduplicate: one proposal per sangat person; pick most recent seva
    sangat_seva: dict[str, tuple[str, date | None]] = {}
    for row in rows:
        sangat_id = row.sangat_id
        if sangat_id not in sangat_seva:
            sangat_seva[sangat_id] = (row.seva_area_id, row.start_date)
        else:
            existing_date = sangat_seva[sangat_id][1]
            new_date = row.start_date
            # prefer the later start_date
            if new_date is not None and (existing_date is None or new_date > existing_date):
                sangat_seva[sangat_id] = (row.seva_area_id, new_date)

    created_count = 0
    for sangat_id, (area_id, start_date) in sangat_seva.items():
        if sangat_id in existing_sangat_ids:
            continue
        proposal = RotationProposal(
            rotation_cycle_id=cycle.id,
            sangat_id=sangat_id,
            current_seva_area_id=area_id,
            current_seva_start_date=start_date,
            proposed_seva_area_id=area_id,
            action=ProposalAction.KEEP,
            status=ProposalStatus.DRAFT,
            created_by=created_by,
            updated_by=created_by,
        )
        db.add(proposal)
        created_count += 1

    if created_count:
        audit_service.record_registered(
            db,
            action="rotation.proposals_generate",
            entity_type="rotation_cycle",
            entity_id=cycle.id,
            actor_id=created_by,
            centre_id=cycle.centre_id,
            field="proposals_created",
            old_value=None,
            new_value=created_count,
        )
    db.commit()
    return created_count


# ---------------------------------------------------------------------------
# Area name resolution helpers
# ---------------------------------------------------------------------------


def resolve_area_names(db: Session, area_id: str | None) -> dict[str, str | None]:
    """Return {category, area, sub_area} names for a leaf seva_area id."""
    if area_id is None:
        return {"category": None, "area": None, "sub_area": None}

    leaf = db.get(SevaArea, area_id)
    if leaf is None:
        return {"category": None, "area": None, "sub_area": None}

    if leaf.depth == 2:
        area = db.get(SevaArea, leaf.parent_id)
        if area is None:
            return {"category": None, "area": None, "sub_area": leaf.name}
        category = db.get(SevaArea, area.parent_id)
        return {
            "category": category.name if category else None,
            "area": area.name,
            "sub_area": leaf.name,
        }
    elif leaf.depth == 1:
        parent = db.get(SevaArea, leaf.parent_id)
        return {
            "category": parent.name if parent else None,
            "area": leaf.name,
            "sub_area": None,
        }
    else:
        return {"category": leaf.name, "area": None, "sub_area": None}


# ---------------------------------------------------------------------------
# Proposal board item builder
# ---------------------------------------------------------------------------


def _fetch_sangat_basic(
    db: Session, sangat_id: str
) -> tuple[str | None, str | None, str | None, str | None]:
    """Return basic sangat display fields without loading legacy title enums."""
    row = db.execute(
        text(
            "SELECT m.first_name, m.last_name, m.gender, sv.photo_file_id, "
            "sv.id IS NOT NULL "
            "FROM sangat m LEFT JOIN sevadar sv ON sv.sangat_id = m.id "
            "WHERE m.id = :sid"
        ),
        {"sid": sangat_id},
    ).first()
    if row is None:
        return None, None, None, None
    return row[0], row[1], row[2], _photo_url(row[3] if row[4] else None, "thumbnail")


# Seva continuity from the curated yearly registers (2016-2025) — the verified,
# break-aware record of who actively served each year (matches the consolidated
# spreadsheet). Maps mobile (last 9 digits) -> the year their CURRENT continuous stint
# began (after their last break). This is the primary source for continuous-seva; falls
# back gracefully if the file is absent.
_TENURE_PATH = Path(__file__).resolve().parent.parent / "data" / "seva_register_tenure.json"
try:
    _REGISTER_TENURE: dict[str, int] = json.loads(_TENURE_PATH.read_text())
except Exception:
    _REGISTER_TENURE = {}


def _mobile9(s: str | None) -> str:
    d = re.sub(r"\D", "", s or "")
    if d.startswith("61") and len(d) >= 11:
        d = d[2:]
    d = d.lstrip("0")
    return d[-9:] if len(d) >= 9 else ""


def _register_since(db: Session, sangat_id: str) -> date | None:
    """Register-derived continuous-since (Jan 1 of the year their current stint began)
    for this sangat person's mobile, if present in the historical-register data."""
    if not _REGISTER_TENURE:
        return None
    row = db.execute(text("SELECT mobile FROM sangat WHERE id = :sid"), {"sid": sangat_id}).first()
    year = _REGISTER_TENURE.get(_mobile9(row[0] if row else None))
    return date(int(year), 1, 1) if year else None


def compute_continuous_seva(today: date, stated_since: date | None = None) -> dict[str, Any]:
    """How long the sevadar has served *continuously since their last break*.

    Taken straight from the curated yearly registers (the consolidated sheet):
    ``stated_since`` = the year their current continuous stint began (already break-aware).
    No attendance or assignment data is involved. Returns nulls when the sevadar isn't in
    the registers.
    """
    if isinstance(stated_since, datetime):
        stated_since = stated_since.date()
    if not stated_since:
        return {"seva_since": None, "seva_on_break": False, "seva_continuous_months": None}
    years = max(0, today.year - stated_since.year)
    return {
        "seva_since": date(stated_since.year, 1, 1).isoformat(),
        "seva_on_break": False,
        "seva_continuous_months": years * 12,
    }


def build_proposal_board_item(db: Session, proposal: RotationProposal) -> dict[str, Any]:
    """Build the enriched dict for a single proposal (used in the board view)."""
    first_name, last_name, gender_raw, photo_url = _fetch_sangat_basic(db, proposal.sangat_id)

    # Sevadar for continuous start date
    sevadar = db.exec(select(Sevadar).where(Sevadar.sangat_id == proposal.sangat_id)).first()

    since_date = (
        sevadar.seva_continuous_start_date
        if sevadar and sevadar.seva_continuous_start_date
        else proposal.current_seva_start_date
    )
    since_year = since_date.year if since_date else None
    database_day = database_today(db)

    # Continuous-seva-since-last-break (rotation board only), straight from the curated
    # registers: the DB column if set, else the historical-register data. No attendance.
    stated_since = None
    if sevadar is not None:
        stated_since = sevadar.seva_continuous_start_date or _register_since(db, proposal.sangat_id)
    continuous = compute_continuous_seva(database_day, stated_since)

    current_area_names = resolve_area_names(db, proposal.current_seva_area_id)
    proposed_area_names = resolve_area_names(db, proposal.proposed_seva_area_id)

    # Current role + last-12-months attendance (distinct days) from the seva data.
    current_role = None
    attendance_12m = 0
    if sevadar is not None:
        # Role for THIS rotation = the role in the proposal's current area (a
        # sevadar can be a head in one area and a plain sevadar in another).
        if proposal.current_seva_area_id:
            rrow = db.execute(
                text(
                    "SELECT role FROM seva WHERE sevadar_id = :sid AND seva_area_id = :area "
                    "AND status = 'ACTIVE' AND deleted_at IS NULL ORDER BY start_date DESC LIMIT 1"
                ),
                {"sid": sevadar.id, "area": proposal.current_seva_area_id},
            ).first()
            current_role = rrow[0] if rrow else None
        # Attendance instants are UTC; business_day remains centre-local.
        cycle_row = db.execute(
            text("SELECT centre_id FROM rotation_cycle WHERE id = :id"),
            {"id": proposal.rotation_cycle_id},
        ).first()
        today = centre_today(db, cycle_row[0]) if cycle_row else database_day
        since = today - timedelta(days=365)
        sundays = _sunday_days(since, today)
        if sundays:
            placeholders = ",".join(f":sun{i}" for i in range(len(sundays)))
            sunday_params = {f"sun{i}": day for i, day in enumerate(sundays)}
            arow = db.execute(
                text(
                    "SELECT COUNT(DISTINCT business_day) FROM sevadar_attendance "
                    "WHERE sevadar_id = :sid AND deleted_at IS NULL "
                    "AND start_time IS NOT NULL "
                    f"AND business_day IN ({placeholders})"
                ),
                {
                    "sid": sevadar.id,
                    **sunday_params,
                },
            ).first()
            attendance_12m = int(arow[0]) if arow and arow[0] else 0

    # Waitlist context (age / suburb / caller comments) for NEW-from-waitlist cards.
    age = None
    suburb = None
    caller_comments: list[str] = []
    if proposal.from_waitlist:
        mrow = db.execute(
            text("SELECT sd.birth_year FROM sevadar sd WHERE sd.sangat_id = :sid"),
            {"sid": proposal.sangat_id},
        ).first()
        if mrow and mrow[0]:
            age = database_day.year - int(mrow[0])
        srow = db.execute(
            text(
                "SELECT f.suburb FROM family_sangat fm "
                "JOIN family f ON f.id = fm.family_id "
                "WHERE fm.sangat_id = :sid LIMIT 1"
            ),
            {"sid": proposal.sangat_id},
        ).first()
        suburb = srow[0] if srow and srow[0] else None
        crows = db.execute(
            text(
                "SELECT wca.notes FROM waitlist_contact_attempt wca "
                "JOIN waitlist_entry we ON we.id = wca.waitlist_entry_id "
                "WHERE we.sangat_id = :sid AND we.deleted_at IS NULL "
                "AND wca.notes IS NOT NULL "
                "ORDER BY wca.attempted_at DESC"
            ),
            {"sid": proposal.sangat_id},
        ).all()
        caller_comments = [r[0] for r in crows if r[0]]

    # Feedback summary (average of 6 ratings across all lead feedback)
    feedback_rows = db.exec(
        select(RotationLeadFeedback).where(RotationLeadFeedback.rotation_proposal_id == proposal.id)
    ).all()

    feedback_summary: dict[str, Any] | None = None
    if feedback_rows:
        ratings_fields = [
            "rating_attendance",
            "rating_punctuality",
            "rating_follows_instructions",
            "rating_responsible",
            "rating_team_player",
            "rating_takes_initiative",
        ]
        all_ratings = []
        for fb in feedback_rows:
            for field in ratings_fields:
                val = getattr(fb, field)
                if val is not None:
                    all_ratings.append(val)

        avg_rating = round(sum(all_ratings) / len(all_ratings), 2) if all_ratings else None

        wants_to_continue_values = [
            fb.wants_to_continue for fb in feedback_rows if fb.wants_to_continue is not None
        ]
        can_attend_values = [
            fb.can_attend_wednesday for fb in feedback_rows if fb.can_attend_wednesday is not None
        ]
        recommends_values = [
            fb.recommends_action.value for fb in feedback_rows if fb.recommends_action is not None
        ]
        comments = [
            fb.comments.strip() for fb in feedback_rows if fb.comments and fb.comments.strip()
        ]

        feedback_summary = {
            "count": len(feedback_rows),
            "avg_rating": avg_rating,
            "wants_to_continue": wants_to_continue_values[0]
            if len(set(str(v) for v in wants_to_continue_values)) == 1
            else None,
            "can_attend_wednesday": can_attend_values[0]
            if len(set(str(v) for v in can_attend_values)) == 1
            else None,
            "recommends_actions": list(set(recommends_values)),
            "comments": comments,
        }

    return {
        "id": proposal.id,
        "rotation_cycle_id": proposal.rotation_cycle_id,
        "sangat_id": proposal.sangat_id,
        "first_name": first_name,
        "last_name": last_name,
        "gender": gender_raw,
        "photo_url": photo_url,
        "since_year": since_year,
        "current_area": current_area_names,
        "proposed_area": proposed_area_names,
        "current_seva_area_id": proposal.current_seva_area_id,
        "proposed_seva_area_id": proposal.proposed_seva_area_id,
        "role": current_role,
        "proposed_role": proposal.proposed_role.value if proposal.proposed_role else None,
        "sevadar_id": sevadar.id if sevadar is not None else None,
        "attendance_12m": attendance_12m,
        "seva_since": continuous["seva_since"],
        "seva_continuous_months": continuous["seva_continuous_months"],
        "seva_on_break": continuous["seva_on_break"],
        "age": age,
        "suburb": suburb,
        "caller_comments": caller_comments,
        "current_seva_start_date": (
            proposal.current_seva_start_date.isoformat()
            if proposal.current_seva_start_date
            else None
        ),
        "action": proposal.action.value,
        "from_waitlist": proposal.from_waitlist,
        "waitlist_entry_id": proposal.waitlist_entry_id,
        "discontinuation_reason": proposal.discontinuation_reason,
        "status": proposal.status.value,
        "confirmed_at": proposal.confirmed_at.isoformat() if proposal.confirmed_at else None,
        "comments": proposal.comments,
        "feedback": feedback_summary,
    }
