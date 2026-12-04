"""Compare protected workbooks to a fresh permission-scoped roster. Never publish or delete."""

import hashlib
import hmac
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile

from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from app.core.time import utc_now
from app.models.seva_area import Event
from app.models.tour_allocation import TourAllocation
from app.services import audit_service
from app.services.tour_availability_roster import AvailabilityRoster
from app.services.tour_availability_roster import AvailabilityRow as SourceRow
from app.services.tour_availability_workbook import (
    AvailabilityRow,
    AvailabilityWorkbook,
    WorkbookError,
    build_workbook,
    parse_workbook,
)

MAX_AREA_FILES = 250
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


class TourAvailabilityChange(BaseModel):
    allocation_id: str
    display_name: str
    area: str
    added_dates: list[date]
    removed_dates: list[date]
    tour_available_before: bool | None = None
    tour_available_after: bool | None = None
    comment_before: str | None = None
    comment_after: str | None = None


class TourAvailabilityPreview(BaseModel):
    preview_token: str
    changes: list[TourAvailabilityChange]


class TourAvailabilityResult(BaseModel):
    updated: int


def _digest(parts: list) -> str:
    return hashlib.sha256(
        json.dumps(parts, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


@dataclass
class AvailabilityBundle:
    event_id: str
    host: str
    roster: AvailabilityRoster
    grouped: dict[str, list[SourceRow]]


def snapshot(event_id: str, host: str, roster: AvailabilityRoster) -> AvailabilityBundle:
    grouped: dict[str, list[SourceRow]] = defaultdict(list)
    for row in roster.rows:
        grouped[row.area_id].append(row)
    return AvailabilityBundle(event_id, host, roster, grouped)


def _scope(bundle: AvailabilityBundle, area_id: str | None) -> AvailabilityWorkbook:
    if area_id is not None and area_id not in bundle.roster.areas:
        raise HTTPException(
            409, "This seva area is not in this tour. Download a fresh spreadsheet."
        )
    dates = tuple(bundle.roster.dates)
    source = bundle.roster.rows if area_id is None else bundle.grouped.get(area_id, [])
    rows = tuple(
        AvailabilityRow(
            r.allocation_id,
            r.version,
            (str(index), *r.locked[1:]),
            tuple(
                (r.reviewed or {}).get(d.isoformat(), r.days[d]) if d in r.days else None
                for d in dates
            ),
            tuple(d in r.days for d in dates),
            tour_available=r.tour_available,
            comments=r.comments,
        )
        for index, r in enumerate(source, start=1)
    )
    # A freshness checksum, not an authorization credential. Reads and writes
    # recompute the full roster and compare every locked field server-side.
    token = _digest(
        [
            "availability-v3",
            bundle.host,
            bundle.event_id,
            area_id,
            bundle.roster.areas.get(area_id) if area_id is not None else None,
            [d.isoformat() for d in dates],
            [
                [
                    raw.area_id,
                    r.allocation_id,
                    r.version,
                    r.fields,
                    r.availability,
                    r.editable,
                    r.tour_available,
                    r.comments,
                ]
                for raw, r in zip(source, rows, strict=True)
            ],
        ]
    )
    return AvailabilityWorkbook(bundle.event_id, token, dates, rows, area_id=area_id)


def _area_filename(label: str, used: set[str]) -> str:
    # One plain filename per target, including collisions with the master or
    # each other on case-insensitive/macOS and Windows filesystems.
    label = unicodedata.normalize("NFKC", label)
    label = "".join(c if not unicodedata.category(c).startswith("C") else " " for c in label)
    label = re.sub(r'[<>:"/\\|?*]+', " - ", label)
    base = " ".join(label.split()).strip(" .-") or "Seva area"
    if re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", base, re.I):
        base = f"Area - {base}"
    base = base.encode("utf-8")[:130].decode("utf-8", "ignore").rstrip(" .")
    counter = 1
    while True:
        suffix = "" if counter == 1 else f" ({counter})"
        name = f"{base}{suffix}.xlsx"
        if name.casefold() not in used:
            used.add(name.casefold())
            return name
        counter += 1


def download(db: Session, event: Event, bundle: AvailabilityBundle, actor_id: str) -> bytes:
    if len(bundle.roster.areas) > MAX_AREA_FILES:
        raise HTTPException(422, f"A download supports up to {MAX_AREA_FILES} seva areas.")
    try:
        with BytesIO() as output:
            with ZipFile(output, "w", compression=ZIP_STORED) as archive:
                archive.writestr("Master.xlsx", build_workbook(_scope(bundle, None)))
                names = {"master.xlsx"}
                for area_id, label in sorted(
                    bundle.roster.areas.items(), key=lambda item: (item[1].casefold(), item[0])
                ):
                    filename = _area_filename(label, names)
                    member = build_workbook(_scope(bundle, area_id))
                    # XLSX members are already compressed. Reserve room for
                    # the bounded ZIP directory before adding another member.
                    if output.tell() + len(member) + 512 * (len(names) + 1) > MAX_ARCHIVE_BYTES:
                        raise HTTPException(422, "The combined allocation download is too large.")
                    archive.writestr(filename, member)
            payload = output.getvalue()
    except WorkbookError as exc:
        raise HTTPException(422, str(exc)) from None
    audit_service.record_registered(
        db,
        action="tour_allocation.availability_export",
        entity_type="event",
        entity_id=event.id,
        actor_id=actor_id,
        centre_id=event.centre_id,
        field="row_count",
        new_value=len(bundle.roster.rows),
    )
    db.commit()
    return payload


@dataclass
class _Review:
    preview: TourAvailabilityPreview
    updated_rows: list[tuple[AvailabilityRow, TourAvailabilityChange]]
    expected: AvailabilityWorkbook


def review(bundle: AvailabilityBundle, payload: bytes, actor_id: str) -> _Review:
    try:
        uploaded = parse_workbook(payload)
    except WorkbookError as exc:
        raise HTTPException(422, str(exc)) from None
    if uploaded.event_id != bundle.event_id:
        raise HTTPException(422, "This spreadsheet belongs to another event.")
    expected = _scope(bundle, uploaded.area_id)
    if uploaded.snapshot_token != expected.snapshot_token:
        raise HTTPException(
            409, "The plan or EOI information changed. Download a fresh spreadsheet."
        )
    rows = {r.allocation_id: r for r in uploaded.rows}
    if uploaded.dates != expected.dates or rows.keys() != {r.allocation_id for r in expected.rows}:
        raise HTTPException(
            422, "The dates or allocation rows were changed. Download a fresh spreadsheet."
        )
    changes, updates = [], []
    for original in expected.rows:
        current = rows[original.allocation_id]
        if (
            replace(
                current,
                availability=original.availability,
                tour_available=original.tour_available,
                comments=original.comments,
            )
            != original
        ):
            raise HTTPException(
                422,
                "Locked allocation information was changed. Edit only availability or comments.",
            )
        overall_changed = original.tour_available is not current.tour_available
        comment = current.comments if current.comments.strip() else ""
        comment_changed = original.comments != comment
        if overall_changed and current.tour_available is None:
            raise HTTPException(422, "Choose Yes or No when changing tour availability.")
        added: list[date] = []
        removed: list[date] = []
        for day, old, new, editable in zip(
            expected.dates,
            original.availability,
            current.availability,
            original.editable,
            strict=True,
        ):
            if old is new:
                continue
            if not editable or new is None:
                raise HTTPException(
                    422, "Use Yes or No for changed dates. Leave unasked dates untouched."
                )
            (added if new else removed).append(day)
        if added or removed or overall_changed or comment_changed:
            change = TourAvailabilityChange(
                allocation_id=original.allocation_id,
                display_name=" ".join(s for s in original.fields[3:5] if s)
                or f"Applicant {original.fields[0]}",
                area=original.fields[1],
                added_dates=added,
                removed_dates=removed,
                tour_available_before=original.tour_available if overall_changed else None,
                tour_available_after=current.tour_available if overall_changed else None,
                comment_before=original.comments if comment_changed else None,
                comment_after=comment if comment_changed else None,
            )
            changes.append(change)
            updates.append((current, change))
    token = _digest(
        ["confirm-v3", actor_id, expected.snapshot_token, hashlib.sha256(payload).hexdigest()]
    )
    return _Review(TourAvailabilityPreview(preview_token=token, changes=changes), updates, expected)


def confirm(
    db: Session,
    event: Event,
    bundle: AvailabilityBundle,
    payload: bytes,
    actor_id: str,
    token: str,
) -> TourAvailabilityResult:
    # The caller holds the event writer lock. Recheck the reviewed file & current
    # versions inside the same transaction; on a conflict no rows are changed.
    reviewed = review(bundle, payload, actor_id)
    if not hmac.compare_digest(token.encode(), reviewed.preview.preview_token.encode()):
        raise HTTPException(409, "This preview no longer matches. Review the spreadsheet again.")
    for row, change in reviewed.updated_rows:
        plan = db.get(TourAllocation, row.allocation_id)
        if (
            not plan
            or plan.event_id != event.id
            or plan.version != row.version
            or (
                reviewed.expected.area_id is not None
                and plan.target_id != reviewed.expected.area_id
            )
        ):
            raise HTTPException(409, "This allocation changed. Download a fresh spreadsheet.")
        if change.added_dates or change.removed_dates:
            plan.reviewed_availability = {
                d.isoformat(): value
                for d, value, asked in zip(
                    reviewed.expected.dates, row.availability, row.editable, strict=True
                )
                if asked and value is not None
            }
        if change.tour_available_after is not None:
            plan.reviewed_tour_available = change.tour_available_after
        if change.comment_after is not None:
            plan.reviewed_comment = change.comment_after or None
        plan.updated_by, plan.updated_at, plan.version = actor_id, utc_now(), row.version + 1
        db.add(plan)
        audit_service.record_registered(
            db,
            action="tour_allocation.availability_review",
            entity_type="tour_eoi_allocation",
            entity_id=plan.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            subject_version=plan.version,
        )
    return TourAvailabilityResult(updated=len(reviewed.updated_rows))
