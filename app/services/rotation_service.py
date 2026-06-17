"""Rotation service — business logic for RotationCycle and RotationProposal.

Kept out of route handlers to remain testable and reusable.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import app.models  # noqa: F401 — ensures all table classes are registered with SQLAlchemy

from sqlalchemy import text
from sqlmodel import Session, select, func

from app.models.member import Member, GenderEnum
from app.models.rotation import (
    CycleStatus,
    ProposalAction,
    ProposalStatus,
    RotationCycle,
    RotationLeadFeedback,
    RotationProposal,
)
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import SevaArea
from app.models.sevadar import Sevadar
from app.models.user import User


# ---------------------------------------------------------------------------
# Cycle helpers
# ---------------------------------------------------------------------------


def get_cycle_or_404(db: Session, cycle_id: str) -> RotationCycle:
    cycle = db.get(RotationCycle, cycle_id)
    from fastapi import HTTPException, status

    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rotation cycle not found")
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
    # Collect member_ids already in this cycle
    existing_member_ids = set(
        db.exec(
            select(RotationProposal.member_id).where(
                RotationProposal.rotation_cycle_id == cycle.id
            )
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
    # We need sevadar -> member -> centre join
    # centre comes from the event's centre
    from app.models.seva_area import Event  # noqa: avoid circular at module level

    stmt = (
        select(
            Seva.sevadar_id,
            Seva.seva_area_id,
            Seva.start_date,
            Member.id.label("member_id"),
        )
        .join(Sevadar, Sevadar.id == Seva.sevadar_id)
        .join(Member, Member.id == Sevadar.member_id)
        .join(Event, Event.id == Seva.event_id)
        .where(
            Seva.status == SevaStatus.ACTIVE,
            Seva.seva_area_id.in_(list(all_leaf_ids)),
            Event.centre_id == cycle.centre_id,
            Member.centre_id == cycle.centre_id,
        )
    )

    rows = db.exec(stmt).all()

    # Deduplicate: one proposal per member; pick most recent seva
    member_seva: dict[str, tuple[str, date | None]] = {}
    for row in rows:
        member_id = row.member_id
        if member_id not in member_seva:
            member_seva[member_id] = (row.seva_area_id, row.start_date)
        else:
            existing_date = member_seva[member_id][1]
            new_date = row.start_date
            # prefer the later start_date
            if new_date is not None and (existing_date is None or new_date > existing_date):
                member_seva[member_id] = (row.seva_area_id, new_date)

    created_count = 0
    for member_id, (area_id, start_date) in member_seva.items():
        if member_id in existing_member_ids:
            continue
        proposal = RotationProposal(
            rotation_cycle_id=cycle.id,
            member_id=member_id,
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


def _fetch_member_basic(db: Session, member_id: str) -> tuple[str | None, str | None, str | None]:
    """Return (first_name, last_name, gender) without ORM to avoid legacy title enum issues."""
    row = db.execute(
        text("SELECT first_name, last_name, gender FROM member WHERE id = :mid"),
        {"mid": member_id},
    ).first()
    if row is None:
        return None, None, None
    return row[0], row[1], row[2]


# A gap longer than this between seva assignment periods counts as a break.
# Rotations are annual, so 366 days tolerates renewal-timing gaps (an assignment that
# ends mid-year before the next cycle) and only breaks continuity on a genuinely
# SKIPPED cycle (~a full year with no active seva = rotated out / on leave).
SEVA_BREAK_DAYS = 366


# Real assignment data begins ~2018; older rows are sparse/placeholder.
SEVA_DATA_FLOOR = date(2018, 12, 31)

# Historical seva tenure for long-serving sevadars, derived from the yearly paper
# registers (2016+) which predate the DB's assignment data. Maps mobile (last 9 digits)
# -> the year their current continuous stint began. Used to extend a sevadar's tenure
# back past the DB data floor so long-servers show their true ~10-year service instead
# of bottoming out at "since 2018". Falls back gracefully if the file is absent.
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


def _register_since(db: Session, member_id: str) -> date | None:
    """Historical continuous-since (Jan 1 of the register year) for this member's
    mobile, if they're a known long-server in the register backfill."""
    if not _REGISTER_TENURE:
        return None
    row = db.execute(text("SELECT mobile FROM member WHERE id = :mid"), {"mid": member_id}).first()
    year = _REGISTER_TENURE.get(_mobile9(row[0] if row else None))
    return date(int(year), 1, 1) if year else None


def compute_continuous_seva(
    db: Session, sevadar_id: str, stated_since: date | None = None
) -> dict[str, Any]:
    """How long the sevadar has served *continuously since their last break*.

    Derived from **attendance presence per year**. The seva *assignment* table is NOT
    used: it's riddled with stale open-ended rows (~700 assignments left ACTIVE with no
    end date) that bridge straight over real breaks. Attendance is the ground truth for
    actually doing seva.

    A break is **two or more consecutive years with zero attendance** (a single missing
    year — e.g. a COVID year — is tolerated). The current run is the latest unbroken
    streak; ``stated_since`` (DB column or historical-register backfill) extends it back
    for long-servers whose run reaches the start of our attendance data (~2019-2020),
    so they show their true tenure (e.g. Sahil Batra: since 2016) instead of 2019.
    """
    if isinstance(stated_since, datetime):
        stated_since = stated_since.date()
    today = date.today()

    rows = db.execute(
        text(
            "SELECT DISTINCT YEAR(start_time) AS y FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND deleted_at IS NULL AND start_time IS NOT NULL "
            "ORDER BY y"
        ),
        {"sid": sevadar_id},
    ).all()
    years = [int(r[0]) for r in rows if r[0]]

    if not years:
        if stated_since:
            months = max(0, (today.year - stated_since.year) * 12 + (today.month - stated_since.month))
            return {"seva_since": stated_since.isoformat(), "seva_on_break": False,
                    "seva_continuous_months": months}
        return {"seva_since": None, "seva_on_break": False, "seva_continuous_months": None}

    # walk back through the attended years; a gap of >1 missing year ends the current run
    start_year = years[-1]
    for i in range(len(years) - 1, 0, -1):
        if years[i] - years[i - 1] <= 2:      # <=1 missing year between -> same run
            start_year = years[i - 1]
        else:
            break
    last_year = years[-1]
    on_break = last_year < today.year - 1     # no attendance this year or last

    # month-precise start = earliest attended day in the run's first year
    drow = db.execute(
        text(
            "SELECT MIN(DATE(start_time)) FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND deleted_at IS NULL AND YEAR(start_time) = :y"
        ),
        {"sid": sevadar_id, "y": start_year},
    ).first()
    run_start = drow[0] if drow and drow[0] else date(start_year, 1, 1)
    if isinstance(run_start, datetime):
        run_start = run_start.date()

    # extend long-servers back to their historical start when the run reaches the
    # beginning of our attendance data (~2019-2020) with no observed break before it
    if stated_since and not on_break and start_year <= 2020 and stated_since < run_start:
        run_start = stated_since

    as_of = today if not on_break else date(last_year, 12, 31)
    months = max(0, (as_of.year - run_start.year) * 12 + (as_of.month - run_start.month))
    return {
        "seva_since": run_start.isoformat(),
        "seva_on_break": on_break,
        "seva_continuous_months": months,
    }


def build_proposal_board_item(db: Session, proposal: RotationProposal) -> dict[str, Any]:
    """Build the enriched dict for a single proposal (used in the board view)."""
    first_name, last_name, gender_raw = _fetch_member_basic(db, proposal.member_id)

    # Sevadar for continuous start date
    sevadar = db.exec(
        select(Sevadar).where(Sevadar.member_id == proposal.member_id)
    ).first()

    since_date = (
        sevadar.seva_continuous_start_date if sevadar and sevadar.seva_continuous_start_date
        else proposal.current_seva_start_date
    )
    since_year = since_date.year if since_date else None

    # Continuous-seva-since-last-break, from seva assignments (rotation board only),
    # extended back for long-servers by the DB column or the historical-register backfill.
    stated_since = (sevadar.seva_continuous_start_date if sevadar else None) or (
        _register_since(db, proposal.member_id) if sevadar is not None else None
    )
    continuous = (
        compute_continuous_seva(db, sevadar.id, stated_since)
        if sevadar is not None
        else {"seva_since": None, "seva_on_break": False, "seva_continuous_months": None}
    )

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
        arow = db.execute(
            text(
                "SELECT COUNT(DISTINCT DATE(start_time)) FROM sevadar_attendance "
                "WHERE sevadar_id = :sid AND deleted_at IS NULL AND start_time >= :since"
            ),
            {"sid": sevadar.id, "since": date.today() - timedelta(days=365)},
        ).first()
        attendance_12m = int(arow[0]) if arow and arow[0] else 0

    # Waitlist context (age / suburb / caller comments) for NEW-from-waitlist cards.
    age = None
    suburb = None
    caller_comments: list[str] = []
    if proposal.from_waitlist:
        mrow = db.execute(
            text("SELECT birth_year FROM member WHERE id = :mid"), {"mid": proposal.member_id}
        ).first()
        if mrow and mrow[0]:
            age = date.today().year - int(mrow[0])
        srow = db.execute(
            text("SELECT suburb FROM member_address WHERE member_id = :mid AND is_primary = 1 LIMIT 1"),
            {"mid": proposal.member_id},
        ).first()
        suburb = srow[0] if srow and srow[0] else None
        crows = db.execute(
            text(
                "SELECT wca.notes FROM waitlist_contact_attempt wca "
                "JOIN waitlist_entry we ON we.id = wca.waitlist_entry_id "
                "WHERE we.member_id = :mid AND we.deleted_at IS NULL "
                "AND wca.notes IS NOT NULL "
                "ORDER BY wca.attempted_at DESC"
            ),
            {"mid": proposal.member_id},
        ).all()
        caller_comments = [r[0] for r in crows if r[0]]

    # Feedback summary (average of 6 ratings across all lead feedback)
    feedback_rows = db.exec(
        select(RotationLeadFeedback).where(
            RotationLeadFeedback.rotation_proposal_id == proposal.id
        )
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

        wants_to_continue_values = [fb.wants_to_continue for fb in feedback_rows if fb.wants_to_continue is not None]
        can_attend_values = [fb.can_attend_wednesday for fb in feedback_rows if fb.can_attend_wednesday is not None]
        recommends_values = [fb.recommends_action.value for fb in feedback_rows if fb.recommends_action is not None]

        feedback_summary = {
            "count": len(feedback_rows),
            "avg_rating": avg_rating,
            "wants_to_continue": wants_to_continue_values[0] if len(set(str(v) for v in wants_to_continue_values)) == 1 else None,
            "can_attend_wednesday": can_attend_values[0] if len(set(str(v) for v in can_attend_values)) == 1 else None,
            "recommends_actions": list(set(recommends_values)),
        }

    return {
        "id": proposal.id,
        "rotation_cycle_id": proposal.rotation_cycle_id,
        "member_id": proposal.member_id,
        "first_name": first_name,
        "last_name": last_name,
        "gender": gender_raw,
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
            if proposal.current_seva_start_date else None
        ),
        "action": proposal.action.value,
        "from_waitlist": proposal.from_waitlist,
        "discontinuation_reason": proposal.discontinuation_reason,
        "status": proposal.status.value,
        "confirmed_at": proposal.confirmed_at.isoformat() if proposal.confirmed_at else None,
        "comments": proposal.comments,
        "feedback": feedback_summary,
    }
