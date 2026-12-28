"""Accept clear matches: preview and apply (spec sections 9 and 10.8).

The preview lists people whose merged suggestion is clear and safe for bulk
accept. Apply recomputes each person and skips any whose top suggestion is no
longer the one previewed. All items go into one BULK_ACCEPT action.
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import HTTPException
from sqlmodel import Session

from app.models.attendance_reconciliation import (
    MAX_ACTION_ROWS,
    MAX_PERSON_ROWS,
    AcceptClearItem,
    ActionResult,
    SkippedRow,
)
from app.services import attendance_import_actions as actions
from app.services import attendance_import_matcher as matcher
from app.services.attendance_import_actions import RowRef
from app.services.attendance_import_people import (
    PersonStat,
    load_stats,
    person_details,
    sevadar_reads,
    split_person_rows,
)

UNAVAILABLE = "Accept clear matches is not available until the safety threshold is set."


def _require_threshold() -> None:
    if matcher.BULK_ACCEPT_MIN_SCORE is None or matcher.BULK_ACCEPT_MARGIN is None:
        raise HTTPException(status_code=409, detail=UNAVAILABLE)


def _within_cap(people: Sequence[PersonStat]) -> list[PersonStat]:
    """Whole people only, so the total stays at or under the row cap."""
    chosen: list[PersonStat] = []
    total = 0
    for stat in people:
        rows = min(stat.row_count - stat.tagged_count, MAX_PERSON_ROWS)
        if total + rows > MAX_ACTION_ROWS:
            break
        chosen.append(stat)
        total += rows
    return chosen


def _largest_first(stat: PersonStat) -> tuple[int, str]:
    """The biggest people go first, so the row cap leaves out the smallest."""
    return (-stat.row_count, stat.person_key)


def preview_accept_clear(db: Session, *, centre_id: str) -> list[AcceptClearItem]:
    _require_threshold()
    stats = load_stats(db, centre_id=centre_id).people
    ready = sorted(
        (stat for stat in stats.values() if stat.in_review and stat.bulk_acceptable),
        key=_largest_first,
    )
    chosen = _within_cap(ready)
    details = person_details(
        db, centre_id, [stat.person_key for stat in chosen], untagged_only=True
    )
    reads = sevadar_reads(db, {stat.candidates[0].target_id for stat in chosen})
    items = []
    for stat in chosen:
        top = stat.candidates[0]
        read = reads.get(top.target_id)
        if read is None:
            continue
        typed = details[stat.person_key].typed
        items.append(
            AcceptClearItem(
                person_key=stat.person_key,
                target_id=top.target_id,
                human_ref=read.human_ref,
                display_name=read.display_name,
                centre_name=read.centre_name,
                first_name=typed.get("first_name"),
                last_name=typed.get("last_name"),
                mobile=typed.get("mobile"),
                signals=list(top.signals),
                rows=details[stat.person_key].rows,
            )
        )
    return items


def _still_clear(stat: PersonStat | None, item: AcceptClearItem) -> bool:
    return (
        stat is not None
        and stat.in_review
        and stat.bulk_acceptable
        and stat.candidates[0].target_id == item.target_id
    )


def apply_accept_clear(
    db: Session, *, centre_id: str, items: Sequence[AcceptClearItem], actor_id: str
) -> ActionResult:
    _require_threshold()
    stats = load_stats(db, centre_id=centre_id, keys=[item.person_key for item in items]).people
    groups: list[tuple[str, list[RowRef]]] = []
    skipped: list[SkippedRow] = []
    for item in items:
        refs = [RowRef(row.record_id, row.row_version) for row in item.rows]
        if not _still_clear(stats.get(item.person_key), item):
            skipped.extend(SkippedRow(record_id=ref.record_id, reason="not_clear") for ref in refs)
            continue
        own, refused = split_person_rows(
            db, centre_id=centre_id, person_key=item.person_key, rows=refs, untagged_only=True
        )
        skipped.extend(refused)
        groups.append((item.target_id, own))
    result = actions.match_groups(
        db, centre_id=centre_id, groups=groups, actor_id=actor_id, kind="BULK_ACCEPT"
    )
    result.skipped = [*skipped, *result.skipped]
    return result
