"""Seva-area taxonomy helpers (Decision 030).

Assignable targets are depth-2 leaves. Creating a depth-1 area ensures a
same-named default leaf when the area has no active children.
"""

from __future__ import annotations

import re

from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app.models.seva_area import SevaArea


def generate_seva_area_code(
    db: Session,
    name: str,
    prefix: str | None,
    parent_centre_id: str | None = None,
) -> str:
    """Stable unique internal code under a parent catalogue scope."""
    prefix_text = f"{prefix}." if prefix else ""
    prefix_text = prefix_text[:29]
    base_budget = max(1, 30 - len(prefix_text))
    base = re.sub(r"[^A-Z0-9]", "", name.upper())[:base_budget]
    base = base or "NODE"[:base_budget]
    candidate = f"{prefix_text}{base}"
    n = 1
    stmt = select(SevaArea).where(SevaArea.code == candidate)
    if parent_centre_id is not None:
        stmt = stmt.where(SevaArea.parent_centre_id == parent_centre_id)
    while db.exec(stmt).first():
        n += 1
        suffix = f"~{n}"
        prefix_limit = max(0, 30 - len(suffix) - 1)
        collision_prefix = prefix_text[:prefix_limit]
        base_limit = max(1, 30 - len(collision_prefix) - len(suffix))
        candidate = f"{collision_prefix}{base[:base_limit]}{suffix}"
        stmt = select(SevaArea).where(SevaArea.code == candidate)
        if parent_centre_id is not None:
            stmt = stmt.where(SevaArea.parent_centre_id == parent_centre_id)
    return candidate


def active_child(db: Session, parent_id: str) -> SevaArea | None:
    return db.exec(
        select(SevaArea).where(
            SevaArea.parent_id == parent_id,
            SevaArea.is_active == True,  # noqa: E712
        )
    ).first()


def ensure_default_leaf_for_area(
    db: Session,
    area: SevaArea,
    *,
    actor_id: str | None = None,
) -> SevaArea | None:
    """Ensure a depth-1 area has an active same-named depth-2 leaf.

    Returns the leaf (existing or newly created), or None if *area* is not depth 1.
    """
    if area.depth != 1:
        return None
    existing = active_child(db, area.id)
    if existing is not None:
        return existing
    default_code = f"{area.code}.DEFAULT"
    existing_default = db.exec(
        select(SevaArea).where(
            SevaArea.parent_centre_id == area.parent_centre_id,
            SevaArea.parent_id == area.id,
            SevaArea.code == default_code,
        )
    ).first()
    if existing_default is not None:
        existing_default.is_active = True
        existing_default.updated_by = actor_id
        db.add(existing_default)
        return existing_default
    leaf = SevaArea(
        parent_centre_id=area.parent_centre_id,
        parent_id=area.id,
        event_type_id=area.event_type_id,
        name=area.name,
        code=f"{area.code}.DEFAULT",
        depth=2,
        sort_order=area.sort_order,
        is_active=area.is_active,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(leaf)
    db.flush()
    return leaf


def backfill_default_leaves(db: Session, *, actor_id: str | None = None) -> dict[str, int]:
    """Create default leaves for terminal depth-1 areas and remap FKs to those leaves."""
    if "parent_centre_id" not in {
        column["name"] for column in inspect(db.connection()).get_columns("seva_area")
    }:
        return {"leaves_created": 0, "fk_rows_remapped": 0}
    areas = db.exec(select(SevaArea).where(SevaArea.depth == 1)).all()
    created = 0
    remapped = 0
    for area in areas:
        children = db.exec(select(SevaArea).where(SevaArea.parent_id == area.id)).all()
        if area.is_active and active_child(db, area.id) is not None:
            continue
        if not area.is_active and children:
            continue
        leaf = ensure_default_leaf_for_area(db, area, actor_id=actor_id)
        if leaf is None:
            continue
        created += 1
        remapped += _remap_area_fks(db, from_id=area.id, to_id=leaf.id)
    db.commit()
    return {"leaves_created": created, "fk_rows_remapped": remapped}


def _remap_area_fks(db: Session, *, from_id: str, to_id: str) -> int:
    total = 0
    params = {"from_id": from_id, "to_id": to_id}
    for sql in (
        "UPDATE seva SET seva_area_id = :to_id WHERE seva_area_id = :from_id",
        "UPDATE seva_demand SET seva_area_id = :to_id WHERE seva_area_id = :from_id",
        "UPDATE waitlist_seva_restriction SET seva_area_id = :to_id WHERE seva_area_id = :from_id",
        "UPDATE sevadar_attendance SET seva_area_id = :to_id WHERE seva_area_id = :from_id",
        "UPDATE rotation_proposal SET current_seva_area_id = :to_id "
        "WHERE current_seva_area_id = :from_id",
        "UPDATE rotation_proposal SET proposed_seva_area_id = :to_id "
        "WHERE proposed_seva_area_id = :from_id",
        "UPDATE rotation_lead_feedback SET seva_area_id = :to_id WHERE seva_area_id = :from_id",
    ):
        result = db.execute(text(sql), params)
        total += int(result.rowcount or 0)
    return total
