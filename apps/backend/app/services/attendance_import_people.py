"""Person groups for the guided import review (spec sections 9, 10.3, 10.5 and 10.8).

A person is the set of queue rows that share one person_key. Nothing is stored
per group: counts come from one grouped query, and the candidates of a person
are the stored SUGGESTED candidates of its rows, merged per sevadar by best
score. Bulk accept lives in attendance_import_bulk.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator, Sequence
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
    AttendanceImportBatch,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceSubjectKind,
    AttendanceSubjectLink,
    CandidateRead,
    CandidateState,
    EarlierMatchRead,
    ImportSummary,
    IntakeRecordState,
    MatchedToRead,
    PeoplePage,
    PeopleTablePage,
    PersonGroupRead,
    PersonSummaryRead,
    RowRefRead,
    SevadarSearchRead,
    SkippedRow,
    TopCandidateRead,
)
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import attendance_import_actions as actions
from app.services import attendance_import_matcher as matcher
from app.services.attendance_import_actions import RowRef
from app.services.attendance_import_matcher import (
    ID_CHUNK,
    MATCH_ALGORITHM_VERSION,
    QUEUE_STATES,
    RankedCandidate,
    SevadarProfile,
    is_bulk_acceptable,
    is_clear,
    load_sevadar_profiles,
)
from app.services.attendance_import_normalise import (
    normalise_phone,
    normalise_text,
    normalised_name,
)
from app.services.attendance_import_rows import load_records
from app.services.auth import EffectiveAccess
from app.services.files import photo_url
from app.services.identifiers import current_human_references
from app.services.sevadar_centre import photo_viewable_sevadar_ids, sevadar_reader_ids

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
) -> tuple[dict[str, dict[str, RankedCandidate]], set[str]]:
    """Best candidate per person and target, and the people with a candidate from an older run."""
    statement = (
        sa_select(
            PERSON_KEY,
            col(AttendanceMatchCandidate.target_id),
            col(AttendanceMatchCandidate.score),
            col(AttendanceMatchCandidate.signals_json),
            col(AttendanceMatchCandidate.value_set),
            col(AttendanceMatchCandidate.algorithm_version),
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
    stale: set[str] = set()
    for query in batches:
        for key, target_id, score, signals_json, value_set, version in db.execute(query):
            if wanted is not None and key not in wanted:
                continue
            if version != MATCH_ALGORITHM_VERSION:
                stale.add(key)
            per_target = best.setdefault(key, {})
            current = per_target.get(target_id)
            if current is None or score > current.score:
                per_target[target_id] = RankedCandidate(
                    target_id, score, tuple(json.loads(signals_json)), value_set or ""
                )
    return best, stale


def _attach_candidates(
    db: Session, centre_id: str, stats: dict[str, PersonStat], keys: Sequence[str] | None
) -> None:
    profiles = load_sevadar_profiles(db)
    names = {p.id: (p.display_name, index) for index, p in enumerate(profiles)}
    order = _candidate_order(names)
    best, stale = _best_candidates(db, centre_id, keys, None if keys is not None else set(stats))
    for key, per_target in best.items():
        stat = stats.get(key)
        if stat is None:
            continue
        known = [c for c in per_target.values() if c.target_id in names]
        stat.candidates = sorted(known, key=order)[:MAX_PERSON_CANDIDATES]
        warnings = ["warning"] if stat.warning_count else []
        # An older run left out sevadars of other centres, so its scores cannot confirm a match.
        current = key not in stale
        stat.clear = current and is_clear(stat.candidates, warnings)
        stat.bulk_acceptable = current and is_bulk_acceptable(stat.candidates, warnings)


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


CONTACT_SIGNALS = frozenset({"mobile_exact", "email_exact"})


def _match_group(stat: PersonStat) -> int:
    if stat.clear:
        return 0
    if any(CONTACT_SIGNALS & set(c.signals) for c in stat.candidates):
        return 1
    return 2 if stat.candidates else 3


def order_key(stat: PersonStat) -> tuple[int, float, int, str]:
    """Clear match, then same mobile or email, then name only, then none; newest check-in first."""
    newest = -stat.last_event_time.timestamp() if stat.last_event_time else math.inf
    return (_match_group(stat), newest, -stat.row_count, stat.person_key)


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


def _read_rows(db: Session, chunk: Sequence[str]) -> list[Any]:
    return list(
        db.execute(
            sa_select(
                col(Sevadar.id).label("id"),
                col(Sangat.first_name).label("first"),
                col(Sangat.last_name).label("last"),
                col(Sangat.mobile).label("mobile"),
                col(Sevadar.email).label("email"),
                col(Sevadar.status).label("status"),
                col(Sevadar.photo_file_id).label("photo_id"),
                col(Sangat.centre_id).label("home_id"),
                col(Centre.name).label("home_name"),
            )
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .join(Centre, col(Centre.id) == col(Sangat.centre_id), isouter=True)
            .where(col(Sevadar.id).in_(chunk))
        )
    )


def sevadar_reads(
    db: Session,
    ids: set[str],
    *,
    access: EffectiveAccess | None = None,
) -> dict[str, CandidateRead]:
    """Reads for sevadars of any home centre; links only where the file and profile routes allow."""
    found: dict[str, CandidateRead] = {}
    for chunk in _chunks(list(ids)):
        rows = _read_rows(db, chunk)
        refs = current_human_references(db, entity_type="sevadar", entity_uuids=list(chunk))
        homes = {row.id: row.home_id for row in rows}
        readers = sevadar_reader_ids(access, homes) if access else frozenset()
        photos = {row.id: (row.home_id, row.photo_id) for row in rows if row.photo_id}
        viewable = (
            photo_viewable_sevadar_ids(db, access, photos, readers) if access else frozenset()
        )
        for row in rows:
            found[row.id] = CandidateRead(
                target_id=row.id,
                human_ref=refs.get(row.id),
                display_name=" ".join(f"{row.first or ''} {row.last or ''}".split()),
                status=SevadarStatus(row.status).value,
                mobile=row.mobile,
                email=row.email,
                signals=[],
                photo_url=photo_url(row.photo_id, "thumbnail") if row.id in viewable else None,
                centre_name=row.home_name,
                profile_viewable=row.id in readers,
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


def _earlier_reads(
    reads: dict[str, CandidateRead], matched: Sequence[tuple[str, int]]
) -> list[EarlierMatchRead]:
    return [
        EarlierMatchRead(
            target_id=target,
            human_ref=reads[target].human_ref,
            display_name=reads[target].display_name,
            mobile=reads[target].mobile,
            email=reads[target].email,
            status=reads[target].status,
            photo_url=reads[target].photo_url,
            centre_name=reads[target].centre_name,
            profile_viewable=reads[target].profile_viewable,
            count=count,
        )
        for target, count in matched
        if target in reads
    ]


def _group_read(
    stat: PersonStat,
    detail: _Detail,
    reads: dict[str, CandidateRead],
    earlier: Sequence[tuple[str, int]],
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
        earlier_matches=_earlier_reads(reads, earlier),
        clear=stat.clear,
        bulk_acceptable=stat.bulk_acceptable,
    )


def person_page(
    db: Session, centre_id: str, page: Sequence[PersonStat], access: EffectiveAccess | None
) -> list[PersonGroupRead]:
    keys = [stat.person_key for stat in page]
    details = person_details(db, centre_id, keys)
    earlier = {
        key: _top_matches(counts) for key, counts in _matched_counts(db, centre_id, keys).items()
    }
    target_ids = {c.target_id for stat in page for c in stat.candidates}
    target_ids |= {target for pairs in earlier.values() for target, _ in pairs}
    reads = sevadar_reads(db, target_ids, access=access)
    return [
        _group_read(stat, details[stat.person_key], reads, earlier.get(stat.person_key, []))
        for stat in page
    ]


def _keys_in_period(
    db: Session, centre_id: str, event_from: datetime | None, event_to: datetime | None
) -> set[str]:
    """People with at least one check-in waiting for review in the period."""
    bounds: list[Any] = []
    if event_from is not None:
        bounds.append(col(Record.event_time) >= event_from)
    if event_to is not None:
        bounds.append(col(Record.event_time) <= event_to)
    statement = sa_select(PERSON_KEY).where(*_queue_rows(centre_id), *bounds).distinct()
    return {key for (key,) in db.execute(statement)}


def list_people(
    db: Session,
    *,
    centre_id: str,
    view: View,
    limit: int = 20,
    offset: int = 0,
    person_key: str | None = None,
    event_from: datetime | None = None,
    event_to: datetime | None = None,
    access: EffectiveAccess | None = None,
) -> PeoplePage:
    if person_key is not None:
        # One person opened from the list view, whichever view they belong to.
        found = list(load_stats(db, centre_id=centre_id, keys=[person_key]).people.values())
        return PeoplePage(items=person_page(db, centre_id, found, access), total=len(found))
    loaded = load_stats(db, centre_id=centre_id)
    ordered = ordered_people(loaded.people, review=view == "review")
    if event_from is not None or event_to is not None:
        wanted = _keys_in_period(db, centre_id, event_from, event_to)
        ordered = [stat for stat in ordered if stat.person_key in wanted]
    page = ordered[offset : offset + limit]
    return PeoplePage(
        items=person_page(db, centre_id, page, access),
        total=len(ordered),
        truncated=loaded.truncated,
    )


# --- summary ----------------------------------------------------------------------------------


def _matched_rows(centre_id: str) -> tuple[Any, ...]:
    """Check-ins matched to a sevadar: published, with an active link to a permanent profile."""
    link = AttendanceSubjectLink
    return (
        Record.centre_id == centre_id,
        Record.state == IntakeRecordState.PUBLISHED,
        link.state == "ACTIVE",
        link.subject_kind == AttendanceSubjectKind.PERMANENT,
    )


def _matched_counts(db: Session, centre_id: str, keys: Sequence[str]) -> dict[str, dict[str, int]]:
    link = AttendanceSubjectLink
    counts: dict[str, dict[str, int]] = {}
    for chunk in _chunks(list(keys)):
        rows = db.execute(
            sa_select(PERSON_KEY, col(link.subject_id), func.count())
            .select_from(Record)
            .join(link, col(link.intake_record_id) == col(Record.id))
            .where(*_matched_rows(centre_id), PERSON_KEY.in_(chunk))
            .group_by(PERSON_KEY, col(link.subject_id))
        )
        for key, target, count in rows:
            counts.setdefault(key, {})[target] = int(count)
    return counts


def _state_counts(db: Session, centre_id: str) -> dict[IntakeRecordState, int]:
    rows = db.execute(
        sa_select(col(Record.state), func.count())
        .where(Record.centre_id == centre_id)
        .group_by(col(Record.state))
    ).all()
    return {state: int(count) for state, count in rows}


def _batch_count(db: Session, centre_id: str) -> int:
    statement = sa_select(func.count()).where(AttendanceImportBatch.centre_id == centre_id)
    return int(db.execute(statement).scalar_one())


def _person_count(db: Session, centre_id: str) -> int:
    statement = sa_select(func.count(PERSON_KEY.distinct())).where(Record.centre_id == centre_id)
    return int(db.execute(statement).scalar_one())


def _matched_profile_count(db: Session, centre_id: str) -> int:
    link = AttendanceSubjectLink
    statement = (
        sa_select(func.count(col(link.subject_id).distinct()))
        .join(Record, col(Record.id) == col(link.intake_record_id))
        .where(*_matched_rows(centre_id))
    )
    return int(db.execute(statement).scalar_one())


def import_summary(db: Session, *, centre_id: str) -> ImportSummary:
    # Merged candidates are only needed for the bulk count, which is off until calibrated.
    bulk_on = matcher.BULK_ACCEPT_MIN_SCORE is not None and matcher.BULK_ACCEPT_MARGIN is not None
    loaded = load_stats(db, centre_id=centre_id, with_candidates=bulk_on)
    stats = loaded.people
    review = [stat for stat in stats.values() if stat.in_review]
    contractor = [stat for stat in stats.values() if not stat.in_review]
    bulk = [stat for stat in review if stat.bulk_acceptable]
    centre = db.get(Centre, centre_id)
    states = _state_counts(db, centre_id)
    return ImportSummary(
        centre_name=centre.name if centre is not None else "",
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
        total_rows=sum(states.values()),
        batch_count=_batch_count(db, centre_id),
        people=_person_count(db, centre_id),
        matched_profiles=_matched_profile_count(db, centre_id),
    )


# --- people table -----------------------------------------------------------------------------

TableStatus = Literal["review", "matched", "already", "deleted", "invalid"]
ContractorMode = Literal["hide", "only", "all"]
TableSort = Literal["most", "fewest", "recent", "oldest"]
MAX_MATCHED = 5
STATUS_STATES: dict[str, tuple[IntakeRecordState, ...]] = {
    "review": tuple(QUEUE_STATES),
    "matched": (IntakeRecordState.PUBLISHED,),
    "already": (IntakeRecordState.ALREADY_RECORDED,),
    "deleted": (IntakeRecordState.REJECTED,),
    "invalid": (IntakeRecordState.INVALID,),
}


@dataclass(frozen=True)
class PeopleFilters:
    search: str | None = None
    status: TableStatus | None = None
    likely_contractor: ContractorMode = "hide"
    batch_id: str | None = None
    visitor_status: str | None = None
    event_from: datetime | None = None
    event_to: datetime | None = None
    sort: TableSort = "most"


@dataclass
class _Tally:
    detail: _Detail = field(default_factory=_Detail)
    row_count: int = 0
    first: datetime | None = None
    last: datetime | None = None
    review: int = 0
    contractor: int = 0
    already: int = 0
    deleted: int = 0
    invalid: int = 0
    matched: dict[str, int] = field(default_factory=dict)


def _check_in_filters(centre_id: str, filters: PeopleFilters) -> list[Any]:
    wanted: list[Any] = [Record.centre_id == centre_id]
    if filters.status is not None:
        wanted.append(col(Record.state).in_(STATUS_STATES[filters.status]))
    if filters.batch_id is not None:
        wanted.append(Record.batch_id == filters.batch_id)
    if filters.visitor_status is not None and filters.visitor_status.strip():
        wanted.append(
            func.lower(func.trim(Record.raw_visitor_status))
            == filters.visitor_status.strip().casefold()
        )
    if filters.event_from is not None:
        wanted.append(col(Record.event_time) >= filters.event_from)
    if filters.event_to is not None:
        wanted.append(col(Record.event_time) <= filters.event_to)
    return wanted


def _table_query(centre_id: str, filters: PeopleFilters) -> Select[Any]:
    link = AttendanceSubjectLink
    return (
        sa_select(
            col(Record.id),
            col(Record.row_version),
            col(Record.state),
            col(Record.likely_contractor),
            col(Record.event_time),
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
            col(link.subject_id).label("subject_id"),
            col(link.subject_kind).label("subject_kind"),
            PERSON_KEY.label("key"),
        )
        .select_from(Record)
        .outerjoin(
            link,
            (col(link.intake_record_id) == col(Record.id)) & (col(link.state) == "ACTIVE"),
        )
        .where(*_check_in_filters(centre_id, filters))
        .order_by(col(Record.event_time), col(Record.id))
    )


def _count_state(tally: _Tally, row: Any) -> None:
    state = row.state
    if state in QUEUE_STATES:
        if row.likely_contractor:
            tally.contractor += 1
        else:
            tally.review += 1
    elif state == IntakeRecordState.ALREADY_RECORDED:
        tally.already += 1
    elif state == IntakeRecordState.REJECTED:
        tally.deleted += 1
    elif state == IntakeRecordState.INVALID:
        tally.invalid += 1
    elif state == IntakeRecordState.PUBLISHED and row.subject_id:
        if row.subject_kind == AttendanceSubjectKind.PERMANENT:
            tally.matched[row.subject_id] = tally.matched.get(row.subject_id, 0) + 1


def _tally_rows(db: Session, centre_id: str, filters: PeopleFilters) -> dict[str, _Tally]:
    tallies: dict[str, _Tally] = {}
    for row in db.execute(_table_query(centre_id, filters)):
        tally = tallies.setdefault(row.key, _Tally())
        _add_row(tally.detail, row)
        tally.row_count += 1
        tally.first = tally.first or row.event_time
        tally.last = row.event_time
        _count_state(tally, row)
    return tallies


def _digits_of(term: str) -> str:
    digits = normalise_phone(term) or "".join(char for char in term if char.isdigit())
    # Typed numbers start with 0 but the stored rule compares from the first digit after it.
    if len(digits) > MIN_PARTIAL_DIGITS and digits.startswith("0"):
        return digits[1:]
    return digits


def _value_profile(first: str | None, last: str | None, mobile: str | None) -> SevadarProfile:
    return SevadarProfile(
        id="",
        first=normalise_text(first),
        last=normalise_text(last),
        full=normalised_name(first, last),
        mobile9=normalise_phone(mobile),
        email="",
        status="",
        display_name="",
    )


def _search_matches(detail: _Detail, tokens: list[str], digits: str) -> bool:
    typed = detail.typed
    corrected = detail.corrected
    profiles = (
        _value_profile(typed.get("first_name"), typed.get("last_name"), typed.get("mobile")),
        _value_profile(
            corrected.get("first_name"), corrected.get("last_name"), corrected.get("mobile")
        ),
    )
    return any(_profile_matches(profile, tokens, digits) for profile in profiles)


def _by_search(tallies: dict[str, _Tally], term: str | None) -> dict[str, _Tally]:
    if term is None or not term.strip():
        return tallies
    tokens = normalise_text(term).split()
    digits = _digits_of(term)
    return {
        key: tally
        for key, tally in tallies.items()
        if _search_matches(tally.detail, tokens, digits)
    }


def _by_contractor(
    db: Session, centre_id: str, tallies: dict[str, _Tally], mode: ContractorMode
) -> dict[str, _Tally]:
    if mode == "all":
        return tallies
    stats = load_stats(db, centre_id=centre_id, with_candidates=False).people
    wanted_contractor = mode == "only"
    return {
        key: tally
        for key, tally in tallies.items()
        if (key in stats and not stats[key].in_review) == wanted_contractor
    }


def _lead(tally: _Tally, sort: TableSort) -> float:
    """The first sort value; a person with no check-in time goes last in the date orders."""
    if sort == "most":
        return -tally.row_count
    if sort == "fewest":
        return tally.row_count
    if sort == "recent":
        return -tally.last.timestamp() if tally.last else math.inf
    return tally.first.timestamp() if tally.first else math.inf


def _table_order(sort: TableSort) -> Callable[[tuple[str, _Tally]], tuple[float, str, str, str]]:
    def order(item: tuple[str, _Tally]) -> tuple[float, str, str, str]:
        key, tally = item
        typed = tally.detail.typed
        return (
            _lead(tally, sort),
            (typed.get("last_name") or "").casefold(),
            (typed.get("first_name") or "").casefold(),
            key,
        )

    return order


def _top_matches(matched: dict[str, int]) -> list[tuple[str, int]]:
    ranked = sorted(matched.items(), key=lambda pair: (-pair[1], pair[0]))
    return ranked[:MAX_MATCHED]


def _top_targets(db: Session, centre_id: str, keys: Sequence[str]) -> dict[str, str]:
    """The best suggestion of each listed person with check-ins in the queue."""
    if not keys:
        return {}
    stats = load_stats(db, centre_id=centre_id, keys=keys).people
    return {key: stat.candidates[0].target_id for key, stat in stats.items() if stat.candidates}


def _top_read(target_id: str | None, names: dict[str, CandidateRead]) -> TopCandidateRead | None:
    read = names.get(target_id or "")
    if read is None:
        return None
    return TopCandidateRead(target_id=read.target_id, display_name=read.display_name)


def _summary_read(
    key: str, tally: _Tally, names: dict[str, CandidateRead], top: str | None
) -> PersonSummaryRead:
    detail = tally.detail
    return PersonSummaryRead(
        person_key=key,
        first_name=detail.typed.get("first_name"),
        last_name=detail.typed.get("last_name"),
        mobile=detail.typed.get("mobile"),
        email=detail.typed.get("email"),
        corrected=detail.corrected,
        row_count=tally.row_count,
        first_event_time=tally.first,
        last_event_time=tally.last,
        review_count=tally.review,
        contractor_count=tally.contractor,
        matched=[
            MatchedToRead(
                target_id=target,
                human_ref=names[target].human_ref,
                display_name=names[target].display_name,
                count=count,
            )
            for target, count in _top_matches(tally.matched)
            if target in names
        ],
        already_count=tally.already,
        deleted_count=tally.deleted,
        invalid_count=tally.invalid,
        rows=detail.rows,
        top_candidate=_top_read(top, names),
    )


def people_table(
    db: Session, *, centre_id: str, filters: PeopleFilters, limit: int = 25, offset: int = 0
) -> PeopleTablePage:
    """One row per typed person; a person is listed when a check-in passes every filter."""
    tallies = _tally_rows(db, centre_id, filters)
    tallies = _by_contractor(db, centre_id, tallies, filters.likely_contractor)
    tallies = _by_search(tallies, filters.search)
    ordered = sorted(tallies.items(), key=_table_order(filters.sort))
    truncated = len(ordered) > PERSON_CAP
    ordered = ordered[:PERSON_CAP]
    page = ordered[offset : offset + limit]
    tops = _top_targets(db, centre_id, [key for key, _ in page])
    targets = {target for _, tally in page for target, _ in _top_matches(tally.matched)}
    names = sevadar_reads(db, targets | set(tops.values()))
    return PeopleTablePage(
        items=[_summary_read(key, tally, names, tops.get(key)) for key, tally in page],
        total=len(ordered),
        truncated=truncated,
    )


# --- search -----------------------------------------------------------------------------------


def _profile_matches(profile: SevadarProfile, tokens: list[str], digits: str) -> bool:
    if digits and profile.mobile9:
        if len(digits) >= len(profile.mobile9):
            return digits[-9:] == profile.mobile9
        if len(digits) >= MIN_PARTIAL_DIGITS and digits in profile.mobile9:
            return True
    return bool(tokens) and all(token in profile.full for token in tokens)


def search_sevadars(
    db: Session,
    *,
    q: str,
    limit: int = 20,
    access: EffectiveAccess | None = None,
) -> SevadarSearchRead:
    """Every sevadar held in this database, of any status, found by name words or by mobile."""
    tokens = normalise_text(q).split()
    digits = normalise_phone(q) or "".join(char for char in q if char.isdigit())
    if not tokens and not digits:
        return SevadarSearchRead(items=[])
    matches = [
        profile
        for profile in load_sevadar_profiles(db)
        if _profile_matches(profile, tokens, digits)
    ]
    matches.sort(key=lambda p: (p.display_name.casefold(), p.display_name, p.id))
    found = matches[:limit]
    reads = sevadar_reads(db, {profile.id for profile in found}, access=access)
    return SevadarSearchRead(
        items=[reads[profile.id] for profile in found if profile.id in reads],
        more=len(matches) > limit,
    )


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
