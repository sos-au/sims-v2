"""Sevadar suggestions for imported attendance rows (spec sections 6.6 and 7).

Every sevadar of the centre is searched, whatever their status. A row is scored
once with its typed values and once with its corrected values; a candidate keeps
the signals of the better set only, so a corrected name never combines with a
typed mobile that belongs to someone else.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from typing import Literal

from sqlalchemy import delete, update
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.core.time import utc_now
from app.models.attendance_reconciliation import (
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceSubjectKind,
    CandidateState,
    IntakeRecordState,
    MatchingRunResult,
)
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.attendance_import_normalise import (
    normalise_email,
    normalise_phone,
    normalise_text,
    normalised_name,
)

MATCH_ALGORITHM_VERSION = "import-match-v3"
# Below the weight of each name signal (first 0.12, last 0.08, full 0.25): a
# runner-up that lacks a whole name signal falls outside the margin, while two
# copies of one person, or two people with near-identical names, stay inside it.
CLEAR_MARGIN = 0.05
LIKENESS_NAME_MIN = 0.85
# Set from a calibration on labelled history; owner approved. A change needs a
# new calibration and approval (7.5).
BULK_ACCEPT_MIN_SCORE: float | None = 0.96
BULK_ACCEPT_MARGIN: float | None = 0.10

MAX_CANDIDATES = 10
# The same bar as LIKENESS_NAME_MIN, so "Similar name" on screen has one
# meaning. Below it a mobile or email candidate is still kept, but without a
# full-name signal or the full-name part of its score, so name order decides
# ties between such candidates.
NAME_FLOOR = 0.85
# Short names give jumpy ratios ("raj"/"ravi" is 0.57); below this a first or
# last name is not shown as similar and adds nothing to the score.
PART_SIMILAR_MIN = 0.75
# One matching mobile or email outweighs any name-only candidate (names add at
# most 0.45), so a name alone always ranks below a phone or email candidate.
CONTACT_WEIGHT = 0.50
BOTH_CONTACTS_BONUS = 0.05
FULL_NAME_WEIGHT = 0.25
# Family members share a mobile and a last name; the first name tells them apart.
FIRST_NAME_WEIGHT = 0.12
LAST_NAME_WEIGHT = 0.08

QUEUE_STATES = (
    IntakeRecordState.RECEIVED,
    IntakeRecordState.UNMATCHED,
    IntakeRecordState.SUGGESTIONS_READY,
)
CONTRACTOR_STATUSES = frozenset({"contractor", "droppingdelivery"})
AUTO_TAG = "AUTO"
OPERATOR_TAG = "OPERATOR"
ID_CHUNK = 500


@dataclass(frozen=True)
class SevadarProfile:
    id: str
    first: str
    last: str
    full: str
    mobile9: str
    email: str
    status: str
    display_name: str


@dataclass(frozen=True)
class ValueSet:
    name: Literal["raw", "corrected"]
    first: str
    last: str
    full: str
    mobile9: str
    email: str


@dataclass(frozen=True)
class RankedCandidate:
    target_id: str
    score: float
    signals: tuple[str, ...]
    value_set: str


def load_centre_sevadars(db: Session, centre_id: str) -> list[SevadarProfile]:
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
        .where(Sangat.centre_id == centre_id)
        .order_by(col(Sangat.last_name), col(Sangat.first_name), col(Sevadar.id))
    ).all()
    return [
        SevadarProfile(
            id=sevadar_id,
            first=normalise_text(first),
            last=normalise_text(last),
            full=normalised_name(first, last),
            mobile9=normalise_phone(mobile),
            email=normalise_email(email),
            status=SevadarStatus(status).value,
            display_name=" ".join(f"{first or ''} {last or ''}".split()),
        )
        for sevadar_id, first, last, mobile, email, status in rows
    ]


def _given(value: str | None) -> bool:
    return bool(value and value.strip())


def _value_set(
    name: Literal["raw", "corrected"],
    first: str | None,
    last: str | None,
    mobile: str | None,
    email: str | None,
) -> ValueSet:
    return ValueSet(
        name=name,
        first=normalise_text(first),
        last=normalise_text(last),
        full=normalised_name(first, last),
        mobile9=normalise_phone(mobile),
        email=normalise_email(email),
    )


def value_sets(record: AttendanceIntakeRecord) -> list[ValueSet]:
    raw = _value_set(
        "raw", record.raw_first_name, record.raw_last_name, record.raw_mobile, record.raw_email
    )
    corrections = (
        record.corrected_first_name,
        record.corrected_last_name,
        record.corrected_mobile,
        record.corrected_email,
    )
    if not any(_given(value) for value in corrections):
        return [raw]
    first, last, mobile, email = (
        corrected if _given(corrected) else typed
        for corrected, typed in zip(
            corrections,
            (record.raw_first_name, record.raw_last_name, record.raw_mobile, record.raw_email),
            strict=True,
        )
    )
    return [raw, _value_set("corrected", first, last, mobile, email)]


def _similarity(matcher: SequenceMatcher[str], value: str, floor: float) -> float:
    """Ratio of the typed value (seq2) to value, to two places; 0.0 below floor."""
    typed = matcher.b
    if not typed or not value:
        return 0.0
    if typed == value:
        return 1.0
    matcher.set_seq1(value)
    if round(matcher.real_quick_ratio(), 2) < floor or round(matcher.quick_ratio(), 2) < floor:
        return 0.0
    ratio = round(matcher.ratio(), 2)
    return ratio if ratio >= floor else 0.0


def _name_signal(label: str, typed: str, value: str, similarity: float) -> str | None:
    if not similarity:
        return None
    if typed == value:
        return f"{label}_exact"
    return f"{label}_similar:{similarity:.2f}"


@dataclass(frozen=True)
class _Ranked:
    candidate: RankedCandidate
    display_name: str
    index: int


def _order(item: _Ranked) -> tuple[float, str, str, int]:
    # The load position only splits full ties (same score and same name).
    name = item.display_name
    return (-item.candidate.score, name.casefold(), name, item.index)


class _SetScorer:
    """Scores one value set against many sevadars.

    The typed values stay as each SequenceMatcher's cached second sequence, and
    first and last name results are kept per distinct sevadar name.
    """

    def __init__(self, values: ValueSet) -> None:
        self.values = values
        self._full = SequenceMatcher(None, "", values.full, autojunk=False)
        self._first = SequenceMatcher(None, "", values.first, autojunk=False)
        self._last = SequenceMatcher(None, "", values.last, autojunk=False)
        self._first_seen: dict[str, float] = {}
        self._last_seen: dict[str, float] = {}

    def has_contact(self, person: SevadarProfile) -> bool:
        values = self.values
        mobile = bool(values.mobile9) and values.mobile9 == person.mobile9
        return mobile or (bool(values.email) and values.email == person.email)

    def _parts(self, person: SevadarProfile) -> tuple[float, float]:
        first = self._first_seen.get(person.first)
        if first is None:
            first = self._first_seen[person.first] = _similarity(
                self._first, person.first, PART_SIMILAR_MIN
            )
        last = self._last_seen.get(person.last)
        if last is None:
            last = self._last_seen[person.last] = _similarity(
                self._last, person.last, PART_SIMILAR_MIN
            )
        return first, last

    def parts_score(self, person: SevadarProfile) -> float:
        first, last = self._parts(person)
        return FIRST_NAME_WEIGHT * first + LAST_NAME_WEIGHT * last

    def score(
        self, person: SevadarProfile, index: int, full_floor: float = NAME_FLOOR
    ) -> _Ranked | None:
        values = self.values
        mobile = bool(values.mobile9) and values.mobile9 == person.mobile9
        email = bool(values.email) and values.email == person.email
        full = _similarity(self._full, person.full, full_floor)
        if not (mobile or email or full):
            return None
        first, last = self._parts(person)
        signals = (
            "mobile_exact" if mobile else None,
            "email_exact" if email else None,
            _name_signal("first_name", values.first, person.first, first),
            _name_signal("last_name", values.last, person.last, last),
            f"full_name_similar:{full:.2f}" if full else None,
        )
        score = (
            (CONTACT_WEIGHT if mobile or email else 0.0)
            + (BOTH_CONTACTS_BONUS if mobile and email else 0.0)
            + FULL_NAME_WEIGHT * full
            + FIRST_NAME_WEIGHT * first
            + LAST_NAME_WEIGHT * last
        )
        candidate = RankedCandidate(
            target_id=person.id,
            score=round(score, 4),
            signals=tuple(signal for signal in signals if signal),
            value_set=values.name,
        )
        return _Ranked(candidate, person.display_name, index)


def _keep(top: list[_Ranked], item: _Ranked | None) -> None:
    if item is None:
        return
    top.append(item)
    top.sort(key=_order)
    del top[MAX_CANDIDATES:]


def _rank_set(values: ValueSet, people: Sequence[SevadarProfile]) -> list[_Ranked]:
    """Top candidates of one value set; the same list as scoring every sevadar.

    Sevadars with a matching mobile or email are always scored. The others are
    visited from the highest possible score down (their first and last name share
    plus a perfect full name). Once ten candidates are held, the slow full-name
    ratio is skipped for a sevadar who cannot reach the tenth score, and the
    visit stops when even a perfect full name could not.
    """
    scorer = _SetScorer(values)
    top: list[_Ranked] = []
    name_only: list[tuple[float, int]] = []
    for index, person in enumerate(people):
        if scorer.has_contact(person):
            _keep(top, scorer.score(person, index))
        elif values.full and person.full:
            name_only.append((scorer.parts_score(person), index))
    name_only.sort(key=lambda item: -item[0])
    for parts, index in name_only:
        floor = NAME_FLOOR
        if len(top) >= MAX_CANDIDATES:
            tenth = top[-1].candidate.score
            if round(parts + FULL_NAME_WEIGHT, 4) < tenth:
                break
            # Scores sit on a 0.0001 grid, so 0.01 below the exact need keeps
            # every sevadar who could tie the tenth (a tie is settled by name).
            floor = max(NAME_FLOOR, (tenth - parts) / FULL_NAME_WEIGHT - 0.01)
        _keep(top, scorer.score(people[index], index, floor))
    return top


def rank_candidates(
    sets: Sequence[ValueSet], people: Sequence[SevadarProfile]
) -> list[RankedCandidate]:
    best: dict[str, _Ranked] = {}
    for values in sets:
        for item in _rank_set(values, people):
            current = best.get(item.candidate.target_id)
            if current is None or item.candidate.score > current.candidate.score:
                best[item.candidate.target_id] = item
    ranked = sorted(best.values(), key=_order)[:MAX_CANDIDATES]
    return [item.candidate for item in ranked]


def _signal_value(signals: Sequence[str], label: str) -> float:
    prefix = f"{label}:"
    for signal in signals:
        if signal.startswith(prefix):
            return float(signal[len(prefix) :])
    return 0.0


def _margin(candidates: Sequence[RankedCandidate]) -> float:
    second = candidates[1].score if len(candidates) > 1 else 0.0
    return round(candidates[0].score - second, 4)


def is_clear(candidates: Sequence[RankedCandidate], warnings: Sequence[str]) -> bool:
    if warnings or not candidates:
        return False
    signals = candidates[0].signals
    first_and_mobile = "first_name_exact" in signals and "mobile_exact" in signals
    email_and_name = (
        "email_exact" in signals
        and _signal_value(signals, "full_name_similar") >= LIKENESS_NAME_MIN
    )
    return (first_and_mobile or email_and_name) and _margin(candidates) > CLEAR_MARGIN


def is_bulk_acceptable(candidates: Sequence[RankedCandidate], warnings: Sequence[str]) -> bool:
    if BULK_ACCEPT_MIN_SCORE is None or BULK_ACCEPT_MARGIN is None:
        return False
    if not is_clear(candidates, warnings):
        return False
    return (
        candidates[0].score >= BULK_ACCEPT_MIN_SCORE and _margin(candidates) >= BULK_ACCEPT_MARGIN
    )


def has_likeness(candidates: Sequence[RankedCandidate]) -> bool:
    return any(
        "mobile_exact" in candidate.signals
        or "email_exact" in candidate.signals
        or _signal_value(candidate.signals, "full_name_similar") >= LIKENESS_NAME_MIN
        for candidate in candidates
    )


def is_contractor_status(value: str | None) -> bool:
    compact = "".join((value or "").casefold().split()).replace("-", "")
    return compact in CONTRACTOR_STATUSES


@dataclass
class _Run:
    people: list[SevadarProfile]
    actor_id: str
    now: datetime = field(default_factory=utc_now)
    # Rows of one typed person share their value sets, so each person is scored once.
    ranked: dict[tuple[ValueSet, ...], list[RankedCandidate]] = field(default_factory=dict)
    rescored: int = 0
    newly_suggested: set[str] = field(default_factory=set)

    def ranked_for(self, record: AttendanceIntakeRecord) -> list[RankedCandidate]:
        sets = tuple(value_sets(record))
        found = self.ranked.get(sets)
        if found is None:
            found = self.ranked[sets] = rank_candidates(sets, self.people)
        return found


@dataclass(frozen=True)
class _Stored:
    target_id: str
    score: float
    signals_json: str
    value_set: str | None
    algorithm_version: str
    state: CandidateState


def _signals_json(signals: Sequence[str]) -> str:
    return json.dumps(list(signals), separators=(",", ":"))


def _queue_record_ids(
    db: Session, *, centre_id: str, record_ids: Sequence[str] | None
) -> list[str]:
    statement = select(AttendanceIntakeRecord.id).where(
        AttendanceIntakeRecord.centre_id == centre_id,
        col(AttendanceIntakeRecord.state).in_(QUEUE_STATES),
    )
    if record_ids is None:
        return list(db.exec(statement.order_by(col(AttendanceIntakeRecord.id))).all())
    wanted = list(dict.fromkeys(record_ids))
    found: list[str] = []
    for start in range(0, len(wanted), ID_CHUNK):
        chunk = wanted[start : start + ID_CHUNK]
        found.extend(db.exec(statement.where(col(AttendanceIntakeRecord.id).in_(chunk))).all())
    return found


def _stored_candidates(db: Session, record_ids: Sequence[str]) -> dict[str, list[_Stored]]:
    rows = db.execute(
        sa_select(
            col(AttendanceMatchCandidate.intake_record_id),
            col(AttendanceMatchCandidate.target_id),
            col(AttendanceMatchCandidate.score),
            col(AttendanceMatchCandidate.signals_json),
            col(AttendanceMatchCandidate.value_set),
            col(AttendanceMatchCandidate.algorithm_version),
            col(AttendanceMatchCandidate.state),
        ).where(col(AttendanceMatchCandidate.intake_record_id).in_(record_ids))
    ).all()
    stored: dict[str, list[_Stored]] = {}
    for record_id, *values in rows:
        stored.setdefault(record_id, []).append(_Stored(*values))
    return stored


def _next_tag(
    record: AttendanceIntakeRecord, ranked: Sequence[RankedCandidate]
) -> tuple[bool, str | None]:
    if record.likely_contractor_source == OPERATOR_TAG:
        return record.likely_contractor, OPERATOR_TAG
    if is_contractor_status(record.raw_visitor_status) and not has_likeness(ranked):
        return True, AUTO_TAG
    return False, None


def _update_record(
    db: Session,
    run: _Run,
    record: AttendanceIntakeRecord,
    *,
    state: IntakeRecordState,
    tag: tuple[bool, str | None],
    bump: bool,
) -> bool:
    """Write the row only if nothing else changed it since it was read."""
    statement = (
        update(AttendanceIntakeRecord)
        .where(
            col(AttendanceIntakeRecord.id) == record.id,
            col(AttendanceIntakeRecord.row_version) == record.row_version,
            col(AttendanceIntakeRecord.state).in_(QUEUE_STATES),
            col(AttendanceIntakeRecord.likely_contractor) == record.likely_contractor,
            col(AttendanceIntakeRecord.likely_contractor_source).is_not_distinct_from(
                record.likely_contractor_source
            ),
        )
        .values(
            state=state,
            likely_contractor=tag[0],
            likely_contractor_source=tag[1],
            row_version=record.row_version + 1 if bump else record.row_version,
            updated_by=run.actor_id,
            updated_at=run.now,
        )
        .execution_options(synchronize_session=False)
    )
    changed = db.execute(statement).rowcount == 1
    db.expire(record)
    return changed


def _replace_suggestions(
    db: Session, run: _Run, record_id: str, fresh: Sequence[RankedCandidate]
) -> None:
    db.execute(
        delete(AttendanceMatchCandidate)
        .where(
            col(AttendanceMatchCandidate.intake_record_id) == record_id,
            col(AttendanceMatchCandidate.state) == CandidateState.SUGGESTED,
        )
        .execution_options(synchronize_session=False)
    )
    db.add_all(
        AttendanceMatchCandidate(
            intake_record_id=record_id,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id=candidate.target_id,
            score=candidate.score,
            signals_json=_signals_json(candidate.signals),
            algorithm_version=MATCH_ALGORITHM_VERSION,
            value_set=candidate.value_set,
            state=CandidateState.SUGGESTED,
            generated_at=run.now,
            created_by=run.actor_id,
            updated_by=run.actor_id,
        )
        for candidate in fresh
    )


def _apply(
    db: Session, run: _Run, record: AttendanceIntakeRecord, stored: Sequence[_Stored]
) -> None:
    ranked = run.ranked_for(record)
    suggested = {
        (row.target_id, row.score, row.signals_json, row.value_set, row.algorithm_version)
        for row in stored
        if row.state == CandidateState.SUGGESTED
    }
    # An accepted or rejected candidate stays as evidence and keeps its target.
    evidence = {row.target_id for row in stored if row.state != CandidateState.SUGGESTED}
    fresh = [candidate for candidate in ranked if candidate.target_id not in evidence]
    wanted = {
        (c.target_id, c.score, _signals_json(c.signals), c.value_set, MATCH_ALGORITHM_VERSION)
        for c in fresh
    }
    tag = _next_tag(record, ranked)
    state = IntakeRecordState.SUGGESTIONS_READY if ranked else IntakeRecordState.UNMATCHED
    bump = wanted != suggested or tag != (record.likely_contractor, record.likely_contractor_source)
    person = record.person_key or record.id
    record_id = record.id
    if (bump or state != record.state) and not _update_record(
        db, run, record, state=state, tag=tag, bump=bump
    ):
        return
    run.rescored += 1
    if wanted != suggested:
        _replace_suggestions(db, run, record_id, fresh)
    if ranked and not suggested:
        run.newly_suggested.add(person)


def run_matching(
    db: Session, *, centre_id: str, record_ids: Sequence[str] | None, actor_id: str
) -> MatchingRunResult:
    """Re-score queue rows against the centre's current sevadars. Does not commit.

    Replaces SUGGESTED candidates, recomputes AUTO contractor tags and raises the
    row version when either changes. Attaches nothing.
    """
    ids = _queue_record_ids(db, centre_id=centre_id, record_ids=record_ids)
    if not ids:
        return MatchingRunResult(rescored=0, people_newly_suggested=0)
    run = _Run(people=load_centre_sevadars(db, centre_id), actor_id=actor_id)
    for start in range(0, len(ids), ID_CHUNK):
        chunk = ids[start : start + ID_CHUNK]
        records = db.exec(
            select(AttendanceIntakeRecord).where(
                col(AttendanceIntakeRecord.id).in_(chunk),
                col(AttendanceIntakeRecord.state).in_(QUEUE_STATES),
            )
        ).all()
        stored = _stored_candidates(db, chunk)
        for record in records:
            _apply(db, run, record, stored.get(record.id, []))
        db.flush()
    return MatchingRunResult(rescored=run.rescored, people_newly_suggested=len(run.newly_suggested))
