"""When the scheduled tour EOI sync is due.

SIMS v2 has no in-process scheduler: a systemd timer runs
``python -m app.cli tour-eoi-sync`` every few minutes and the command decides,
from the run history alone, whether a sync is due (Decision 037). "Due" means
no success within the configured interval and — after failures — no attempt
within an exponential backoff (30, 60, 120 … minutes, capped at the interval).
Because the decision is read from ``tour_eoi_sync_run`` each time, a frequent
timer never causes extra runs.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.core.config import BACKOFF_BASE_MINUTES

# 2**10 * 30 min is already far beyond the 24 h interval cap.
_MAX_BACKOFF_EXPONENT = 10


def _backoff(consecutive_failures: int, interval_min: int) -> timedelta:
    exponent = min(max(consecutive_failures, 1) - 1, _MAX_BACKOFF_EXPONENT)
    return timedelta(minutes=min(BACKOFF_BASE_MINUTES * 2**exponent, interval_min))


def next_due_at(
    now: datetime,
    last_success_at: datetime | None,
    last_attempt_at: datetime | None,
    consecutive_failures: int,
    interval_min: int,
) -> datetime:
    """Earliest instant a scheduled sync may run (``now`` if already due)."""
    due = now
    if last_success_at is not None:
        due = max(due, last_success_at + timedelta(minutes=interval_min))
    if consecutive_failures > 0 and last_attempt_at is not None:
        due = max(due, last_attempt_at + _backoff(consecutive_failures, interval_min))
    return due


def is_due(
    now: datetime,
    last_success_at: datetime | None,
    last_attempt_at: datetime | None,
    consecutive_failures: int,
    interval_min: int,
) -> bool:
    """True when there is no success within the interval and, after failures, no
    attempt within the backoff window."""
    return now >= next_due_at(
        now, last_success_at, last_attempt_at, consecutive_failures, interval_min
    )
