"""Person groups for the guided import review (spec sections 9, 10.3, 10.5 and 10.8).

A person is the set of queue rows that share one person_key. Nothing is stored
per group: counts come from one grouped query, and the candidates of a person
are the stored SUGGESTED candidates of its rows, merged per sevadar by best
score. Bulk accept lives in attendance_import_bulk.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Select, case, func
from sqlalchemy import select as sa_select
from sqlmodel import Session, col

from app.core.time import UTCDateTime
from app.models.attendance_reconciliation import (
    MAX_PERSON_CANDIDATES,
    MAX_PERSON_ROWS,
    ActionResult,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceSubjectKind,
    CandidateRead,
    CandidateState,
    ImportSummary,
    IntakeRecordState,
    PeoplePage,
    PersonGroupRead,
    RowRefRead,
    SkippedRow,
)
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import attendance_import_actions as actions
from app.services import attendance_import_matcher as matcher
from app.services.attendance_import_actions import RowRef
from app.services.attendance_import_matcher import (
    ID_CHUNK,
    QUEUE_STATES,
    RankedCandidate,
    SevadarProfile,
    is_bulk_acceptable,
    is_clear,
    load_centre_sevadars,
)
from app.services.attendance_import_normalise import normalise_phone, normalise_text
from app.services.attendance_import_rows import load_records

PERSON_CAP = 20_000
View = Literal["review", "contractor"]
Record = AttendanceIntakeRecord
PERSON_KEY = func.coalesce(func.nullif(col(Record.person_key), ""), col(Record.id))
EMPTY_WARNINGS = "[]"
MIN_PARTIAL_DIGITS = 4


@dataclass
class PersonStat:
    person_key: str
    row_count: int
    tagged_count: int
    warning_count: int
    first_event_time: datetime | None
    last_event_time: datetime | None
    candidates: list[RankedCandidate] = field(default_factory=list)
    clear: bool = False
    bulk_acceptable: bool = False

    @property
    def in_review(self) -> bool:
        return self.tagged_count < self.row_count


@dataclass
class LoadedStats:
    people: dict[str, PersonStat]
    truncated: bool


def person_key_of(record: AttendanceIntakeRecord) -> str:
    return record.person_key or record.id


def _chunks(keys: Sequence[str]) -> Iterator[Sequence[str]]:
    for start in range(0, len(keys), ID_CHUNK):
        yield keys[start : start + ID_CHUNK]


def _queue_rows(centre_id: str) -> tuple[Any, ...]:
    return (Record.centre_id == centre_id, col(Record.state).in_(QUEUE_STATES))


def _count_query(centre_id: str) -> Select[Any]:
    tagged = case((col(Record.likely_contractor).is_(True), 1), else_=0)
    return (
        sa_select(
            PERSON_KEY,
            func.count(),
            func.sum(tagged),
            func.min(col(Record.event_time), type_=UTCDateTime),
            func.max(col(Record.event_time), type_=UTCDateTime),
        )
        .where(*_queue_rows(centre_id))
        .group_by(PERSON_KEY)
    )


def _warned_rows(db: Session, centre_id: str, keys: set[str]) -> dict[str, int]:
    """Rows with at least one warning per person; the stored JSON is decoded, not compared."""
    rows = db.execute(
        sa_select(PERSON_KEY, col(Record.validation_warnings_json)).where(
            *_queue_rows(centre_id),
            func.replace(col(Record.validation_warnings_json), " ", "") != EMPTY_WARNINGS,
        )
    )
    warned: dict[str, int] = {}
    for key, raw in rows:
        if key in keys and json.loads(raw or EMPTY_WARNINGS):
            warned[key] = warned.get(key, 0) + 1
    return warned


def _count_stats(
    db: Session, centre_id: str, keys: Sequence[str] | None
) -> tuple[dict[str, PersonStat], bool]:
    base = _count_query(centre_id)
    truncated = False
    if keys is None:
        found = db.execute(base.order_by(PERSON_KEY).limit(PERSON_CAP + 1)).all()
        truncated = len(found) > PERSON_CAP
        found = found[:PERSON_CAP]
    else:
        found = [
            row
            for chunk in _chunks(keys)
            for row in db.execute(base.where(PERSON_KEY.in_(chunk))).all()
        ]
    stats = {
        key: PersonStat(key, int(count), int(tagged or 0), 0, first, last)
        for key, count, tagged, first, last in found
    }
    for key, count in _warned_rows(db, centre_id, set(stats)).items():
        stats[key].warning_count = count
    return stats, truncated


def _candidate_order(profiles: dict[str, tuple[str, int]]) -> Any:
    def order(item: RankedCandidate) -> tuple[float, str, str, int]:
        name, index = profiles.get(item.target_id, ("", 0))
        return (-item.score, name.casefold(), name, index)

    return order


def _best_candidates(
    db: Session, centre_id: str, keys: Sequence[str] | None, wanted: set[str] | None
) -> dict[str, dict[str, RankedCandidate]]:
    statement = (
        sa_select(
            PERSON_KEY,
            col(AttendanceMatchCandidate.target_id),
            col(AttendanceMatchCandidate.score),
            col(AttendanceMatchCandidate.signals_json),
            col(AttendanceMatchCandidate.value_set),
        )
        .join(Record, col(Record.id) == col(AttendanceMatchCandidate.intake_record_id))
        .where(
            *_queue_rows(centre_id),
            AttendanceMatchCandidate.state == CandidateState.SUGGESTED,
            AttendanceMatchCandidate.target_kind == AttendanceSubjectKind.PERMANENT,
        )
        .order_by(col(AttendanceMatchCandidate.score).desc(), col(AttendanceMatchCandidate.id))
    )
    batches = (
        [statement] if keys is None else [statement.where(PERSON_KEY.in_(c)) for c in _chunks(keys)]
    )
    best: dict[str, dict[str, RankedCandidate]] = {}
    for query in batches:
        for key, target_id, score, signals_json, value_set in db.execute(query):
            if wanted is not None and key not in wanted:
                continue
            per_target = best.setdefault(key, {})
            current = per_target.get(target_id)
            if current is None or score > current.score:
                per_target[target_id] = RankedCandidate(
                    target_id, score, tuple(json.loads(signals_json)), value_set or ""
                )
    return best


def _attach_candidates(
    db: Session, centre_id: str, stats: dict[str, PersonStat], keys: Sequence[str] | None
) -> None:
    profiles = load_centre_sevadars(db, centre_id)
    names = {p.id: (p.display_name, index) for index, p in enumerate(profiles)}
    order = _candidate_order(names)
    best = _best_candidates(db, centre_id, keys, None if keys is not None else set(stats))
    for key, per_target in best.items():
        stat = stats.get(key)
        if stat is None:
            continue
        known = [c for c in per_target.values() if c.target_id in names]
        stat.candidates = sorted(known, key=order)[:MAX_PERSON_CANDIDATES]
        warnings = ["warning"] if stat.warning_count else []
        stat.clear = is_clear(stat.candidates, warnings)
        stat.bulk_acceptable = is_bulk_acceptable(stat.candidates, warnings)


def load_stats(
    db: Session,
    *,
    centre_id: str,
    keys: Sequence[str] | None = None,
    with_candidates: bool = True,
) -> LoadedStats:
    """Counts, merged candidates and clearness of the queue persons (all, or the given keys)."""
    stats, truncated = _count_stats(db, centre_id, keys)
    if with_candidates and stats:
        _attach_candidates(db, centre_id, stats, None if keys is None else list(stats))
    return LoadedStats(stats, truncated)


def order_key(stat: PersonStat) -> tuple[int, float, int, str]:
    """Clear people first, then other suggestions by score, then none; bigger people first."""
    if stat.clear:
        return (0, 0.0, -stat.row_count, stat.person_key)
    if stat.candidates:
        return (1, -stat.candidates[0].score, -stat.row_count, stat.person_key)
    return (2, 0.0, -stat.row_count, stat.person_key)


def ordered_people(stats: dict[str, PersonStat], *, review: bool) -> list[PersonStat]:
    wanted = [stat for stat in stats.values() if stat.in_review == review]
    return sorted(wanted, key=order_key)


# --- page details -----------------------------------------------------------------------------


@dataclass
class _Detail:
    typed: dict[str, str | None] = field(default_factory=dict)
    corrected: dict[str, str] = field(default_factory=dict)
    statuses: set[str] = field(default_factory=set)
    companies: set[str] = field(default_factory=set)
    rows: list[RowRefRead] = field(default_factory=list)


def _clean(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


def _add_row(detail: _Detail, row: Any) -> None:
    if len(detail.rows) < MAX_PERSON_ROWS:
        detail.rows.append(RowRefRead(record_id=row.id, row_version=row.row_version))
    for name, value in (
        ("first_name", row.raw_first_name),
        ("last_name", row.raw_last_name),
        ("mobile", row.raw_mobile),
        ("email", row.raw_email),
    ):
        if detail.typed.get(name) is None:
            detail.typed[name] = _clean(value)
    if not detail.corrected:
        corrected = {
            "first_name": _clean(row.corrected_first_name),
            "last_name": _clean(row.corrected_last_name),
            "mobile": _clean(row.corrected_mobile),
            "email": _clean(row.corrected_email),
        }
        detail.corrected = {name: value for name, value in corrected.items() if value}
    if status := _clean(row.raw_visitor_status):
        detail.statuses.add(status)
    if company := _clean(row.raw_company_name):
        detail.companies.add(company)


def person_details(
    db: Session, centre_id: str, keys: Sequence[str], *, untagged_only: bool = False
) -> dict[str, _Detail]:
    extra = [col(Record.likely_contractor).is_(False)] if untagged_only else []
    details: dict[str, _Detail] = {key: _Detail() for key in keys}
    for chunk in _chunks(list(keys)):
        rows = db.execute(
            sa_select(
                col(Record.id),
                col(Record.row_version),
                col(Record.raw_first_name),
                col(Record.raw_last_name),
                col(Record.raw_mobile),
                col(Record.raw_email),
                col(Record.corrected_first_name),
                col(Record.corrected_last_name),
                col(Record.corrected_mobile),
                col(Record.corrected_email),
                col(Record.raw_visitor_status),
                col(Record.raw_company_name),
                PERSON_KEY.label("key"),
            )
            .where(*_queue_rows(centre_id), *extra, PERSON_KEY.in_(chunk))
            .order_by(col(Record.event_time), col(Record.id))
        ).all()
        for row in rows:
            _add_row(details[row.key], row)
    return details


def sevadar_reads(
    db: Session, ids: set[str], signals: dict[str, list[str]] | None = None
) -> dict[str, CandidateRead]:
    found: dict[str, CandidateRead] = {}
    wanted = list(ids)
    for chunk in _chunks(wanted):
        rows = db.execute(
            sa_select(
                col(Sevadar.id),
                col(Sangat.first_name),
                col(Sangat.last_name),
                col(Sangat.mobile),
                col(Sevadar.email),
                col(Sevadar.status),
            )
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .where(col(Sevadar.id).in_(chunk))
        ).all()
        for sevadar_id, first, last, mobile, email, status in rows:
            found[sevadar_id] = CandidateRead(
                target_id=sevadar_id,
                display_name=" ".join(f"{first or ''} {last or ''}".split()),
                status=SevadarStatus(status).value,
                mobile=mobile,
                email=email,
                signals=[],
            )
    return found


def _candidate_reads(
    reads: dict[str, CandidateRead], candidates: Sequence[RankedCandidate]
) -> list[CandidateRead]:
    return [
        reads[candidate.target_id].model_copy(update={"signals": list(candidate.signals)})
        for candidate in candidates
        if candidate.target_id in reads
    ]


def _group_read(
    stat: PersonStat, detail: _Detail, reads: dict[str, CandidateRead]
) -> PersonGroupRead:
    return PersonGroupRead(
        person_key=stat.person_key,
        first_name=detail.typed.get("first_name"),
        last_name=detail.typed.get("last_name"),
        mobile=detail.typed.get("mobile"),
        email=detail.typed.get("email"),
        corrected=detail.corrected,
        visitor_statuses=sorted(detail.statuses),
        company_names=sorted(detail.companies),
        row_count=stat.row_count,
        tagged_count=stat.tagged_count,
        warning_count=stat.warning_count,
        first_event_time=stat.first_event_time,
        last_event_time=stat.last_event_time,
        rows=detail.rows,
        candidates=_candidate_reads(reads, stat.candidates),
        clear=stat.clear,
        bulk_acceptable=stat.bulk_acceptable,
    )


def person_page(db: Session, centre_id: str, page: Sequence[PersonStat]) -> list[PersonGroupRead]:
    keys = [stat.person_key for stat in page]
    details = person_details(db, centre_id, keys)
    target_ids = {c.target_id for stat in page for c in stat.candidates}
    reads = sevadar_reads(db, target_ids)
    return [_group_read(stat, details[stat.person_key], reads) for stat in page]


def list_people(
    db: Session, *, centre_id: str, view: View, limit: int = 20, offset: int = 0
) -> PeoplePage:
    loaded = load_stats(db, centre_id=centre_id)
    ordered = ordered_people(loaded.people, review=view == "review")
    page = ordered[offset : offset + limit]
    return PeoplePage(
        items=person_page(db, centre_id, page), total=len(ordered), truncated=loaded.truncated
    )


# --- summary ----------------------------------------------------------------------------------


def _state_counts(db: Session, centre_id: str) -> dict[IntakeRecordState, int]:
    rows = db.execute(
        sa_select(col(Record.state), func.count())
        .where(Record.centre_id == centre_id)
        .group_by(col(Record.state))
    ).all()
    return {state: int(count) for state, count in rows}


def import_summary(db: Session, *, centre_id: str) -> ImportSummary:
    # Merged candidates are only needed for the bulk count, which is off until calibrated.
    bulk_on = matcher.BULK_ACCEPT_MIN_SCORE is not None and matcher.BULK_ACCEPT_MARGIN is not None
    loaded = load_stats(db, centre_id=centre_id, with_candidates=bulk_on)
    stats = loaded.people
    review = [stat for stat in stats.values() if stat.in_review]
    contractor = [stat for stat in stats.values() if not stat.in_review]
    bulk = [stat for stat in review if stat.bulk_acceptable]
    states = _state_counts(db, centre_id)
    return ImportSummary(
        review_people=len(review),
        review_rows=sum(stat.row_count for stat in review),
        contractor_people=len(contractor),
        contractor_rows=sum(stat.row_count for stat in contractor),
        matched_rows=states.get(IntakeRecordState.PUBLISHED, 0),
        already_recorded_rows=states.get(IntakeRecordState.ALREADY_RECORDED, 0),
        deleted_rows=states.get(IntakeRecordState.REJECTED, 0),
        invalid_rows=states.get(IntakeRecordState.INVALID, 0),
        bulk_people=len(bulk),
        bulk_rows=sum(stat.row_count for stat in bulk),
        truncated=loaded.truncated,
    )


# --- search -----------------------------------------------------------------------------------


def _profile_matches(profile: SevadarProfile, tokens: list[str], digits: str) -> bool:
    if digits and profile.mobile9:
        if len(digits) >= len(profile.mobile9):
            return digits[-9:] == profile.mobile9
        if len(digits) >= MIN_PARTIAL_DIGITS and digits in profile.mobile9:
            return True
    return bool(tokens) and all(token in profile.full for token in tokens)


def search_sevadars(db: Session, *, centre_id: str, q: str, limit: int = 20) -> list[CandidateRead]:
    """Sevadars of the centre of any status, found by name words or by mobile."""
    tokens = normalise_text(q).split()
    digits = normalise_phone(q) or "".join(char for char in q if char.isdigit())
    if not tokens and not digits:
        return []
    matches = [
        profile
        for profile in load_centre_sevadars(db, centre_id)
        if _profile_matches(profile, tokens, digits)
    ]
    matches.sort(key=lambda p: (p.display_name.casefold(), p.display_name, p.id))
    found = matches[:limit]
    reads = sevadar_reads(db, {profile.id for profile in found})
    return [reads[profile.id] for profile in found if profile.id in reads]


# --- match a person ---------------------------------------------------------------------------


def split_person_rows(
    db: Session,
    *,
    centre_id: str,
    person_key: str,
    rows: Sequence[RowRef],
    untagged_only: bool = False,
) -> tuple[list[RowRef], list[SkippedRow]]:
    """Separate rows of this person from rows of someone else, which are skipped.

    With untagged_only, a row that is tagged as likely contractor is skipped too."""
    records = load_records(db, centre_id, [ref.record_id for ref in rows])
    own: list[RowRef] = []
    refused: list[SkippedRow] = []
    for ref in rows:
        record = records.get(ref.record_id)
        # A missing row stays in the list so the match reports it as changed.
        if record is not None and person_key_of(record) != person_key:
            refused.append(SkippedRow(record_id=ref.record_id, reason="not_in_person"))
        elif record is not None and untagged_only and record.likely_contractor:
            refused.append(SkippedRow(record_id=ref.record_id, reason="not_clear"))
        else:
            own.append(ref)
    return own, refused


def match_person(
    db: Session,
    *,
    centre_id: str,
    person_key: str,
    target_id: str,
    rows: Sequence[RowRef],
    actor_id: str,
) -> ActionResult:
    own, refused = split_person_rows(db, centre_id=centre_id, person_key=person_key, rows=rows)
    result = actions.match_records(
        db,
        centre_id=centre_id,
        target_id=target_id,
        rows=own,
        actor_id=actor_id,
        kind="MATCH_PERSON",
    )
    result.skipped = [*refused, *result.skipped]
    return result
