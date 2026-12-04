"""Retire old published days while preserving independent SIMS assignments."""

from collections import defaultdict
from datetime import date

from sqlmodel import Session, col, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event
from app.models.tour_allocation import TourEventSevaDay
from app.services import audit_service

PUBLICATION_REASON = "Tour allocation publication"


def _owned(seva: Seva, days: list[TourEventSevaDay], audits: list[AuditLog]) -> bool:
    dates = {row.service_date for row in days}
    if (
        not dates
        or not seva.start_date
        or not seva.end_date
        or seva.deleted_at is not None
        or seva.status != SevaStatus.ACTIVE
        or seva.comments
        or min(dates) != seva.start_date
        or max(dates) != seva.end_date
        or len(dates) != (seva.end_date - seva.start_date).days + 1
        or any(
            row.sevadar_id != seva.sevadar_id
            or row.event_id != seva.event_id
            or row.seva_area_id != seva.seva_area_id
            or row.role != seva.role
            for row in days
        )
    ):
        return False
    creates = [audit for audit in audits if audit.action == "seva.create"]
    if len(creates) != 1 or any(
        audit.action != "seva.create" and audit.reason != PUBLICATION_REASON for audit in audits
    ):
        return False
    created = creates[0]
    if created.reason == PUBLICATION_REASON:
        return True
    # The older publisher was the only audited create path with an end date.
    # Manual end-date edits generate seva.update. Require the original one-day
    # publisher shape, matching authorship and ordered transaction evidence.
    return (
        len(days) == 1
        and seva.start_date == seva.end_date
        and created.reason is None
        and seva.created_by is not None
        and created.created_by == seva.created_by == days[0].created_by
        and seva.created_at <= created.created_at <= days[0].created_at
    )


def _ranges(days: list[TourEventSevaDay]) -> list[list[TourEventSevaDay]]:
    runs: list[list[TourEventSevaDay]] = []
    preceding: date | None = None
    for day in sorted(days, key=lambda row: row.service_date):
        if preceding is None or (day.service_date - preceding).days != 1:
            runs.append([])
        runs[-1].append(day)
        preceding = day.service_date
    return runs


def owned_publications(
    db: Session, replaced: list[TourEventSevaDay], *, lock: bool
) -> dict[str, tuple[Seva, list[TourEventSevaDay]]]:
    """Load provably publisher-owned coverage for both preview and confirmation."""
    owned = {}
    seva_ids = sorted({day.seva_id for day in replaced if day.seva_id is not None})
    for offset in range(0, len(seva_ids), 500):
        chunk = seva_ids[offset : offset + 500]
        links: dict[str, list[TourEventSevaDay]] = defaultdict(list)
        audits: dict[str, list[AuditLog]] = defaultdict(list)
        link_query = select(TourEventSevaDay).where(col(TourEventSevaDay.seva_id).in_(chunk))
        seva_query = select(Seva).where(col(Seva.id).in_(chunk))
        audit_query = select(AuditLog).where(
            AuditLog.entity_type == "seva", col(AuditLog.entity_id).in_(chunk)
        )
        if lock:
            link_query = link_query.with_for_update()
            seva_query = seva_query.with_for_update().execution_options(populate_existing=True)
            # A locking read sees manual edits committed after the transaction's
            # initial snapshot under MySQL REPEATABLE READ.
            audit_query = audit_query.with_for_update().execution_options(populate_existing=True)
        sevas = db.exec(seva_query).all()
        for day in db.exec(link_query):
            assert day.seva_id is not None
            links[day.seva_id].append(day)
        for audit in db.exec(audit_query):
            audits[audit.entity_id].append(audit)
        for seva in sevas:
            days = links[seva.id]
            if _owned(seva, days, audits[seva.id]):
                owned[seva.id] = (seva, days)
    return owned


def retire_published_days(
    db: Session,
    event: Event,
    actor_id: str,
    replaced: list[TourEventSevaDay],
    owned: dict[str, tuple[Seva, list[TourEventSevaDay]]],
) -> None:
    """Reconcile only roster-owned coverage. Rows without proof are kept."""
    ids_to_remove = {day.id for day in replaced}
    for seva_id in {day.seva_id for day in replaced if day.seva_id in owned}:
        seva, days = owned[seva_id]
        runs = _ranges([day for day in days if day.id not in ids_to_remove])
        _update_coverage(db, event, actor_id, seva, runs)
    for day in replaced:
        db.delete(day)


def _update_coverage(
    db: Session, event: Event, actor_id: str, seva: Seva, runs: list[list[TourEventSevaDay]]
) -> None:
    before = {
        "start_date": seva.start_date,
        "end_date": seva.end_date,
        "deleted_at": seva.deleted_at,
        "status": seva.status,
    }
    if runs:
        seva.start_date, seva.end_date = runs[0][0].service_date, runs[0][-1].service_date
    else:
        seva.deleted_at = utc_now()
        seva.status = SevaStatus.INACTIVE
    seva.updated_by = actor_id
    for field, old_value in before.items():
        value = getattr(seva, field)
        if old_value != value:
            audit_service.record_registered(
                db,
                action="seva.update",
                entity_type="seva",
                entity_id=seva.id,
                actor_id=actor_id,
                centre_id=event.centre_id,
                field=field,
                old_value=old_value,
                new_value=value,
                reason=PUBLICATION_REASON,
            )
    for run in runs[1:]:
        split = Seva(
            sevadar_id=seva.sevadar_id,
            event_id=seva.event_id,
            seva_area_id=seva.seva_area_id,
            role=seva.role,
            start_date=run[0].service_date,
            end_date=run[-1].service_date,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(split)
        db.flush([split])
        audit_service.record_registered(
            db,
            action="seva.create",
            entity_type="seva",
            entity_id=split.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field="seva_area_id",
            new_value=split.seva_area_id,
            reason=PUBLICATION_REASON,
        )
        for day in run:
            day.seva_id = split.id
            day.updated_by = actor_id
