"""Tour EOI sync — mirror configured locations' tour-eoi submissions into SIMS.

One run = fetch the complete remote snapshot (no DB writes until it has been
fully validated), upsert it into ``tour_eoi_submission`` by ``remote_id``
(answers included) and the form's questions into ``tour_eoi_question``,
match each row to a SIMS sevadar by SIMS v1 sevadar id + initials, hard-delete
rows that vanished upstream (behind a guard against suspiciously small
snapshots), and record a ``tour_eoi_sync_run`` row. Everything lands in a
single commit; on any failure the work is rolled back and a FAILED run is
recorded instead, leaving the last mirror in place.

Runs are serialised across processes: the API and the ``tour-eoi-sync``
command (run by the systemd timer in its own process) share one run lock, a
thread lock plus an exclusive lock on a file beside the SQLite database. A
second caller gets ``None`` immediately rather than queueing (the API maps that
to 409, the command skips).
"""

from __future__ import annotations

import logging
import re
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import func, or_
from sqlalchemy import select as sa_select
from sqlalchemy.engine import make_url
from sqlmodel import Session, col, select

from app.core import file_lock
from app.core.config import REMOVAL_GUARD_FRACTION, RUN_DEADLINE_SECONDS, settings
from app.core.sqlite import is_sqlite_url
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.models.tour_eoi import (
    TourEoiMatchStatus,
    TourEoiQuestion,
    TourEoiSubmission,
    TourEoiSyncRun,
    TourEoiSyncStatus,
    TourEoiSyncTrigger,
)
from app.services import audit_service
from app.services.tour_allocation import seal_new_matches
from app.services.tour_allocation_candidates import matching_home_centre_ids, source_uses_host
from app.services.tour_eoi_client import (
    TIMEOUT_ERROR,
    Fetch,
    RemoteQuestion,
    RemoteSubmission,
    TourEoiError,
    fetch_snapshot,
    scrub,
)

logger = logging.getLogger(__name__)

# Serialises runs within this process; the lock file (see lock_path) across processes.
_LOCK = threading.Lock()
LOCK_FILE_NAME = ".tour-eoi-sync.lock"

_REFERENCE_RE = re.compile(r"[0-9]{1,9}")
# tour_eoi_submission.external_reference_id column width.
_REFERENCE_MAX_CHARS = 64
_NAME_SPLIT_RE = re.compile(r"[\s\-]+")
# A mirror with fewer rows than this is exempt from the removal-fraction guard.
_SMALL_MIRROR = 10
# How often (in rows) the upsert loop re-checks the run deadline.
_DEADLINE_CHECK_EVERY = 200
# Bounds on mirrored answer/question text: tour-eoi accepts long-text answers up
# to 5,000 characters and prompts up to 500, so nothing it sends is cut.
_ANSWER_TEXT_MAX = 5000
_ANSWER_LIST_MAX = 100
_PROMPT_MAX = 500
_QUESTION_TYPE_MAX = 24
_ERROR_MAX = 500


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def _word_initial(word: str) -> str:
    return next((c for c in word if c.isalpha()), "")


def _words(value: str | None) -> list[str]:
    return [w for w in _NAME_SPLIT_RE.split(value or "") if _word_initial(w)]


def _name_initials(first: str | None, middle: str | None, last: str | None) -> set[str]:
    """Initials a person could plausibly be known by.

    First + last initial (using either the first or last word of a multi-word
    surname) or the full sequence across first and last names, with or without
    the middle names.
    """
    first_words, last_words = _words(first), _words(last)
    candidates = {
        "".join(_word_initial(w) for w in first_words + _words(middle) + last_words),
        "".join(_word_initial(w) for w in first_words + last_words),
    }
    if first_words and last_words:
        head = _word_initial(first_words[0])
        candidates.add(head + _word_initial(last_words[0]))
        candidates.add(head + _word_initial(last_words[-1]))
    return {c.casefold() for c in candidates if c}


def _normalise_initials(value: str) -> str:
    return "".join(c for c in value if c.isalnum()).casefold()


def legacy_id_for(reference: str) -> int | None:
    """The SIMS v1 sevadar id a reference names, or None if it is not a plain number."""
    return int(reference) if _REFERENCE_RE.fullmatch(reference) else None


class SevadarCandidate(NamedTuple):
    """A sevadar carrying a given SIMS v1 id, with just the name parts needed to
    compare initials."""

    sevadar_id: str
    legacy_sevadar_id: int
    first_name: str | None
    middle_name: str | None
    last_name: str | None


def match_submission(
    item: RemoteSubmission, candidates: list[SevadarCandidate]
) -> tuple[str, str | None]:
    """(match_status, sevadar_id) for one remote row given the sevadars that
    carry its SIMS v1 id."""
    if legacy_id_for(item.external_reference_id) is None:
        return TourEoiMatchStatus.INVALID_REFERENCE.value, None
    if not candidates:
        return TourEoiMatchStatus.NOT_FOUND.value, None
    if len(candidates) > 1:
        return TourEoiMatchStatus.AMBIGUOUS.value, None
    (only,) = candidates
    remote = _normalise_initials(item.initials)
    known = _name_initials(only.first_name, only.middle_name, only.last_name)
    if remote and remote in known:
        return TourEoiMatchStatus.MATCHED.value, only.sevadar_id
    return TourEoiMatchStatus.CHECK_INITIALS.value, only.sevadar_id


# ---------------------------------------------------------------------------
# Run history (shared by the status endpoint and the scheduled command)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SyncHistory:
    last_run: TourEoiSyncRun | None
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    consecutive_failures: int


def sync_history(session: Session) -> SyncHistory:
    newest_first = (TourEoiSyncRun.started_at.desc(), TourEoiSyncRun.id.desc())
    last_run = session.exec(select(TourEoiSyncRun).order_by(*newest_first).limit(1)).first()
    last_success = session.exec(
        select(TourEoiSyncRun)
        .where(TourEoiSyncRun.status == TourEoiSyncStatus.SUCCEEDED.value)
        .order_by(*newest_first)
        .limit(1)
    ).first()
    failures_q = (
        select(func.count())
        .select_from(TourEoiSyncRun)
        .where(TourEoiSyncRun.status == TourEoiSyncStatus.FAILED.value)
    )
    if last_success is not None:
        failures_q = failures_q.where(TourEoiSyncRun.started_at > last_success.started_at)
    failures = int(session.exec(failures_q).one())
    return SyncHistory(
        last_run=last_run,
        last_success_at=(
            (last_success.finished_at or last_success.started_at) if last_success else None
        ),
        last_attempt_at=last_run.started_at if last_run else None,
        consecutive_failures=failures,
    )


# ---------------------------------------------------------------------------
# The sync itself
# ---------------------------------------------------------------------------


def _check_deadline(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise TourEoiError(TIMEOUT_ERROR)


@dataclass(frozen=True)
class EoiLocationCentre:
    location: str
    centre: Centre


def eoi_location_centres(session: Session) -> list[EoiLocationCentre]:
    """Configured tour-eoi locations resolved to their SIMS centres.

    The configured order is retained for a stable default selection. A missing
    centre makes the complete configuration invalid so a national sync cannot
    silently omit one location.
    """
    pairs = settings.tour_eoi_location_centres
    if not pairs:
        return []
    codes = [code for _location, code in pairs]
    centres = {
        centre.code: centre for centre in session.exec(select(Centre).where(Centre.code.in_(codes)))
    }
    missing = [code for code in codes if code not in centres]
    if missing:
        raise TourEoiError(centre_not_found_message(missing))
    return [EoiLocationCentre(location=location, centre=centres[code]) for location, code in pairs]


def eoi_centre(session: Session, location: str | None = None) -> Centre | None:
    """The SIMS centre for *location*, or the first configured location."""
    pairs = settings.tour_eoi_location_centres
    code = next((code for slug, code in pairs if location is None or slug == location), None)
    return session.exec(select(Centre).where(Centre.code == code)).first() if code else None


def mirror_source(model: type[TourEoiQuestion] | type[TourEoiSubmission], location: str):
    """Only the original single-site feed can adopt untagged pre-migration rows."""
    exact = col(model.location_slug) == location
    if location != settings.tour_eoi_location:
        return exact
    original = sa_select(col(Centre.id)).where(Centre.code == settings.tour_eoi_centre_code)
    return or_(exact, col(model.location_slug).is_(None) & col(model.centre_id).in_(original))


def centre_not_found_message(codes: Iterable[str] | None = None) -> str:
    missing = list(codes or [settings.tour_eoi_centre_code or "(unset)"])
    label = ", ".join(missing)
    return f"Tour EOI centre{'s' if len(missing) != 1 else ''} {label} not found"


def _sevadars_by_legacy_id(
    session: Session, legacy_ids: Iterable[int], centre_ids: set[str] | None
) -> dict[int, list[SevadarCandidate]]:
    ids = sorted(set(legacy_ids))
    found: dict[int, list[SevadarCandidate]] = {}
    if not ids:
        return found
    # Plain columns, not ORM entities: only the name parts are needed.
    query = (
        sa_select(
            col(Sevadar.id),
            col(Sevadar.simsv1_sevadar_id),
            col(Sangat.first_name),
            col(Sangat.middle_name),
            col(Sangat.last_name),
        )
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .where(Sevadar.simsv1_sevadar_id.in_(ids))
    )
    if centre_ids is not None:
        query = query.where(Sangat.centre_id.in_(centre_ids))
    rows = session.execute(query).all()
    for row in rows:
        candidate = SevadarCandidate(*row)
        found.setdefault(candidate.legacy_sevadar_id, []).append(candidate)
    return found


def _norm(value: Any) -> Any:
    """Comparable form of a mirrored value: datetimes as aware UTC, so an
    unchanged row never compares dirty."""
    if isinstance(value, datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
        return aware.astimezone(UTC)
    return value


def _answer_value(value: Any) -> Any:
    """bool, trimmed str or list[str] — None (dropped) for empty or unexpected values."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip()[:_ANSWER_TEXT_MAX] or None
    if isinstance(value, list):
        texts = [v.strip()[:_ANSWER_TEXT_MAX] for v in value if isinstance(v, str) and v.strip()]
        return texts[:_ANSWER_LIST_MAX] or None
    return None


def _answers(item: RemoteSubmission) -> dict[str, Any] | None:
    if item.answers is None:
        return None
    answers: dict[str, Any] = {}
    for answer in item.answers:
        value = _answer_value(answer.value)
        if value is not None:
            answers[answer.question_id] = value
    return answers


def _apply_questions(
    session: Session,
    centre_id: str,
    location: str,
    questions: list[RemoteQuestion],
    actor_id: str | None,
) -> None:
    """Mirror the form's questions: upsert by remote id, drop ones no longer sent."""
    latest = {question.id: question for question in questions}
    scope = mirror_source(TourEoiQuestion, location)
    existing = {
        row.remote_id: row
        for row in session.exec(
            select(TourEoiQuestion).where(TourEoiQuestion.centre_id == centre_id, scope)
        )
    }
    for remote_id, question in latest.items():
        values = {
            "centre_id": centre_id,
            "location_slug": location,
            "form_id": question.form_id,
            "prompt": question.prompt[:_PROMPT_MAX],
            "question_type": question.question_type[:_QUESTION_TYPE_MAX],
            "options": [option[:_PROMPT_MAX] for option in question.options],
            "position": question.position,
            "active": question.active,
        }
        row = existing.get(remote_id)
        if row is None:
            session.add(
                TourEoiQuestion(
                    remote_id=remote_id, created_by=actor_id, updated_by=actor_id, **values
                )
            )
            continue
        changed = {f: v for f, v in values.items() if getattr(row, f) != v}
        if changed:
            for field, value in changed.items():
                setattr(row, field, value)
            row.updated_at = utc_now()
            row.updated_by = actor_id
            session.add(row)
    for remote_id, row in existing.items():
        if row.centre_id == centre_id and remote_id not in latest:
            session.delete(row)


def _apply_snapshot(
    session: Session,
    centre_id: str,
    location: str,
    snapshot: list[RemoteSubmission],
    deadline: float,
    actor_id: str | None,
) -> tuple[int, int, int, str | None]:
    """Upsert + mirror-delete. Returns (created, updated, removed, warning)."""
    remote_ids = [item.id for item in snapshot]
    scope = mirror_source(TourEoiSubmission, location)
    existing = {
        row.remote_id: row
        for row in session.exec(
            select(TourEoiSubmission)
            .where(TourEoiSubmission.centre_id == centre_id, scope)
            .with_for_update()
        )
    }
    existing_in_centre = sum(1 for row in existing.values() if row.centre_id == centre_id)

    legacy_ids = [
        lid for lid in (legacy_id_for(i.external_reference_id) for i in snapshot) if lid is not None
    ]
    # A host-only installation can store an interstate mirror at the host,
    # but its local IDs are not identities from the visiting centre.
    homes = matching_home_centre_ids(session, location, centre_id)
    sevadars = _sevadars_by_legacy_id(
        session,
        legacy_ids,
        homes if settings.TOUR_EOI_LOCATION_CENTRES.strip() or source_uses_host(location) else None,
    )

    created = updated = 0
    acquired: dict[str, TourEoiSubmission] = {}
    for n, item in enumerate(snapshot, start=1):
        if n % _DEADLINE_CHECK_EVERY == 0:
            _check_deadline(deadline)
        row = existing.get(item.id)
        legacy_id = legacy_id_for(item.external_reference_id)
        guest_version = row.guest_match_version if row else 0
        if item.identity_mode == "guest":
            unchanged = (
                row is not None
                and row.identity_mode == "guest"
                and row.guest_name == item.guest_name
                and row.form_id == item.form_id
                and row.location_slug == location
                and row.snapshot_present
                and _norm(row.remote_updated_at) == _norm(item.updated_at)
            )
            sevadar_id = row.sevadar_id if unchanged and row is not None else None
            match_status = "MATCHED" if sevadar_id else "NOT_FOUND"
            if row and not unchanged:
                guest_version += 1
        else:
            match_status, sevadar_id = match_submission(
                item, sevadars.get(legacy_id, []) if legacy_id is not None else []
            )
        # Mirrored columns (copied or derived); a change in any counts as "updated".
        values = {
            "centre_id": centre_id,
            "form_id": item.form_id,
            "location_slug": location,
            "snapshot_present": True,
            "identity_mode": item.identity_mode,
            "guest_name": item.guest_name,
            "guest_match_version": guest_version,
            "external_reference_id": item.external_reference_id[:_REFERENCE_MAX_CHARS],
            "initials": item.initials,
            "access_active": item.access_active,
            "availability": item.availability,
            "unavailable_dates": (
                list(item.unavailable_dates) if item.unavailable_dates is not None else None
            ),
            "remote_submitted_at": item.submitted_at,
            "remote_updated_at": item.updated_at,
            "legacy_sevadar_id": legacy_id,
            "sevadar_id": sevadar_id,
            "match_status": match_status,
            "answers": _answers(item),
        }
        if row is None:
            session.add(
                TourEoiSubmission(
                    remote_id=item.id, created_by=actor_id, updated_by=actor_id, **values
                )
            )
            created += 1
            continue
        changed = {
            field: value
            for field, value in values.items()
            if _norm(getattr(row, field)) != _norm(value)
        }
        if changed:
            for field, value in changed.items():
                setattr(row, field, value)
            row.updated_at = utc_now()
            row.updated_by = actor_id
            session.add(row)
            if (
                row.identity_mode == "verified"
                and match_status == "MATCHED"
                and sevadar_id
                and ("sevadar_id" in changed or "match_status" in changed)
            ):
                acquired[row.id] = row
            updated += 1

    seal_new_matches(session, acquired)
    # Mirror deletes: rows of this centre that are no longer upstream.
    present = set(remote_ids)
    stale = [
        row
        for row in existing.values()
        if row.centre_id == centre_id and row.remote_id not in present
    ]
    removed, warning = 0, None
    if stale:
        within_guard = (
            existing_in_centre < _SMALL_MIRROR
            or len(stale) <= REMOVAL_GUARD_FRACTION * existing_in_centre
        )
        if snapshot and within_guard:
            for row in stale:
                session.delete(row)
            removed = len(stale)
        else:
            warning = f"Skipped removing {len(stale)} rows: snapshot looked incomplete"
            for row in stale:
                row.snapshot_present = False
                if row.identity_mode == "guest" and row.sevadar_id is not None:
                    row.guest_match_version += 1
                    row.sevadar_id = None
                    row.match_status = "NOT_FOUND"
    return created, updated, removed, warning


def _record_manual_audit(
    session: Session, run: TourEoiSyncRun, centre_id: str | None, actor_id: str | None
) -> None:
    if run.status == TourEoiSyncStatus.SUCCEEDED.value:
        summary = (
            f"SUCCEEDED fetched={run.fetched} created={run.created} "
            f"updated={run.updated} removed={run.removed}"
        )
    else:
        summary = "FAILED"
    audit_service.record_registered(
        session,
        action="tour_eoi.sync_manual",
        entity_type="tour_eoi_sync",
        entity_id=run.id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="result",
        new_value=summary,
    )


def _run_locked(
    session: Session,
    *,
    trigger: str,
    actor_id: str | None,
    fetch: Fetch | None,
) -> TourEoiSyncRun:
    # End the caller's read-only transaction (status / cooldown checks) so the
    # upsert sees rows committed by a run that finished just before we got the
    # lock — under snapshot isolation an older snapshot would miss them.
    session.commit()
    started_at = utc_now()
    deadline = time.monotonic() + RUN_DEADLINE_SECONDS
    manual = trigger == TourEoiSyncTrigger.MANUAL.value
    audit_centre_id: str | None = None
    try:
        targets = eoi_location_centres(session)
        if not targets:
            raise TourEoiError("tour-eoi integration is not configured")
        audit_centre_id = targets[0].centre.id if len(targets) == 1 else None

        # Validate every remote snapshot before writing any of them, so one bad
        # location cannot leave a partially refreshed national mirror.
        snapshots = [
            (
                target,
                fetch_snapshot(
                    location=target.location,
                    fetch=fetch,
                    deadline=deadline,
                ),
            )
            for target in targets
        ]
        _check_deadline(deadline)

        fetched = created = updated = removed = 0
        warnings: list[str] = []
        for target, snapshot in snapshots:
            location_created, location_updated, location_removed, warning = _apply_snapshot(
                session, target.centre.id, target.location, snapshot.items, deadline, actor_id
            )
            if snapshot.questions is not None:
                _apply_questions(
                    session, target.centre.id, target.location, snapshot.questions, actor_id
                )
            fetched += len(snapshot.items)
            created += location_created
            updated += location_updated
            removed += location_removed
            if warning:
                warnings.append(f"{target.location}: {warning}" if len(targets) > 1 else warning)
        _check_deadline(deadline)
        warning = "; ".join(warnings)[:255] or None
        run = TourEoiSyncRun(
            trigger=trigger,
            triggered_by=actor_id,
            status=TourEoiSyncStatus.SUCCEEDED.value,
            started_at=started_at,
            finished_at=utc_now(),
            fetched=fetched,
            created=created,
            updated=updated,
            removed=removed,
            warning=warning,
            created_by=actor_id,
            updated_by=actor_id,
        )
        session.add(run)
        if manual:
            _record_manual_audit(session, run, audit_centre_id, actor_id)
        session.commit()
        logger.info(
            "tour-eoi sync (%s) succeeded: fetched=%d created=%d updated=%d removed=%d%s",
            trigger,
            run.fetched,
            created,
            updated,
            removed,
            " (removals skipped by guard)" if warning else "",
        )
    except Exception as exc:
        session.rollback()
        if isinstance(exc, TourEoiError):
            message = exc.message
        else:
            message = f"internal error ({type(exc).__name__})"
        message = scrub(message)[:_ERROR_MAX]
        logger.warning("tour-eoi sync (%s) failed: %s", trigger, message)
        run = TourEoiSyncRun(
            trigger=trigger,
            triggered_by=actor_id,
            status=TourEoiSyncStatus.FAILED.value,
            started_at=started_at,
            finished_at=utc_now(),
            error=message,
            created_by=actor_id,
            updated_by=actor_id,
        )
        session.add(run)
        if manual:
            _record_manual_audit(session, run, audit_centre_id, actor_id)
        session.commit()
    session.refresh(run)
    return run


def lock_path_for(db_url: str) -> Path:
    """The run-lock file for the database at *db_url*.

    Beside a file-backed SQLite database: its directory is the data volume the
    API and the command (``compose exec`` into the same container) share.
    Otherwise the temp directory, which they share too.
    """
    if is_sqlite_url(db_url):
        database = make_url(db_url).database
        if database and database != ":memory:":
            return Path(database).expanduser().parent / LOCK_FILE_NAME
    return Path(tempfile.gettempdir()) / LOCK_FILE_NAME


def lock_path() -> Path:
    """The run-lock file for the configured database (tests point it elsewhere)."""
    return lock_path_for(settings.DB_URL)


def run_sync(
    session: Session,
    *,
    trigger: str,
    actor_id: str | None = None,
    fetch: Fetch | None = None,
) -> TourEoiSyncRun | None:
    """Run one sync and return its run row, or ``None`` if one is already running
    in this or another process.

    Owns *session*'s transactions (callers must have no pending changes).
    ``fetch`` replaces the HTTP transport (tests only).
    """
    if not _LOCK.acquire(blocking=False):
        return None
    try:
        handle = file_lock.try_lock(lock_path())
        if handle is None:
            return None
        try:
            return _run_locked(session, trigger=trigger, actor_id=actor_id, fetch=fetch)
        finally:
            file_lock.release(handle)
    finally:
        _LOCK.release()


def is_running() -> bool:
    """Whether a sync is running in this or another process.

    Another process's run is detected by briefly taking the lock file through a
    fresh handle; a run starting in that instant reports "already running".
    """
    if _LOCK.locked():
        return True
    handle = file_lock.try_lock(lock_path())
    if handle is None:
        return True
    file_lock.release(handle)
    return False
