"""Shared helpers for the tour EOI tests (not a test module itself)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import Session, select

from app.core import file_lock
from app.core.config import settings
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import tour_eoi_client, tour_eoi_sync

API = "/api/v1"
# Obviously fake, well-formed test token ("teoi_" + 43 urlsafe chars).
KEY = "teoi_" + "A" * 43
URL = "https://tour-eoi.example.test"
FIXTURES = Path(__file__).parent / "fixtures"
# SIMS v1's golden response (the feed before answers/questions were added).
FIXTURE = FIXTURES / "tour_eoi_v1_melbourne.json"
# tour-eoi's golden response with form questions and per-item answers
# (sos-au/tour-eoi api/tests/fixtures/integration_v1_melbourne.json).
ANSWERS_FIXTURE = FIXTURES / "tour_eoi_v1_melbourne_answers.json"


def fixture_payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def answers_fixture_payload() -> dict:
    return json.loads(ANSWERS_FIXTURE.read_text(encoding="utf-8"))


def configure(
    monkeypatch: pytest.MonkeyPatch,
    *,
    url: str = URL,
    key: str = KEY,
    enabled: bool = False,
    interval: int = 180,
) -> None:
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", url)
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", key)
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION", "melbourne")
    monkeypatch.setattr(settings, "TOUR_EOI_CENTRE_CODE", "MEL")
    monkeypatch.setattr(settings, "TOUR_EOI_SYNC_ENABLED", enabled)
    monkeypatch.setattr(settings, "TOUR_EOI_INTERVAL_MINUTES", interval)


def item(
    n: int,
    ref: str,
    initials: str,
    *,
    availability: str | None = "yes",
    unavailable_dates: list[str] | None = None,
    access_active: bool = True,
    submitted_at: str = "2026-09-14T03:12:45.123456Z",
    updated_at: str | None = None,
) -> dict:
    return {
        "id": f"00000000-0000-4000-8000-{n:012d}",
        "form_id": "10000000-0000-0000-0000-000000000003",
        "external_reference_id": ref,
        "initials": initials,
        "access_active": access_active,
        "submitted_at": submitted_at,
        "updated_at": updated_at or submitted_at,
        "availability": availability,
        "unavailable_dates": [] if unavailable_dates is None else unavailable_dates,
    }


def payload(items: list[dict], *, total: int | None = None) -> dict:
    return {
        "location": "melbourne",
        "total": len(items) if total is None else total,
        "items": deepcopy(items),
    }


@dataclass
class Seen:
    """One request made through a fake transport."""

    url: str
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 0.0


Responder = Callable[[str, Mapping[str, str], float], tuple[int, Iterable[bytes]]]


def transport_for(
    body: Any = None,
    status_code: int = 200,
    *,
    raw: bytes | None = None,
    seen: list[Seen] | None = None,
) -> Responder:
    """A fake ``fetch`` returning *body* (JSON) or *raw* bytes in two chunks."""
    content = raw if raw is not None else json.dumps(body).encode("utf-8")

    def fetch(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Iterable[bytes]]:
        if seen is not None:
            seen.append(Seen(url=url, headers=dict(headers), timeout=timeout))
        middle = len(content) // 2
        return status_code, iter([content[:middle], content[middle:]])

    return fetch


def raising(exc: BaseException) -> Responder:
    def fetch(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Iterable[bytes]]:
        raise exc

    return fetch


@contextmanager
def run_lock_held_elsewhere() -> Iterator[None]:
    """Hold the tour EOI run-lock file through a separate handle, as the other
    process (the API, or the timer's ``tour-eoi-sync`` command) does mid-run."""
    handle = file_lock.try_lock(tour_eoi_sync.lock_path())
    assert handle is not None, "the run lock is already held"
    try:
        yield
    finally:
        file_lock.release(handle)


# Takes the lock file named by argv[1], says so, and holds it until stdin closes.
_HOLD_LOCK_SCRIPT = """
import sys
from pathlib import Path
from app.core import file_lock
handle = file_lock.try_lock(Path(sys.argv[1]))
print("locked" if handle is not None else "busy", flush=True)
sys.stdin.read()
"""


@contextmanager
def run_lock_held_by_another_process() -> Iterator[None]:
    """Hold the tour EOI run-lock file from a child Python process."""
    with subprocess.Popen(
        [sys.executable, "-c", _HOLD_LOCK_SCRIPT, str(tour_eoi_sync.lock_path())],
        cwd=Path(__file__).resolve().parents[2],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        assert child.stdin is not None and child.stdout is not None
        try:
            assert child.stdout.readline().strip() == "locked"
            yield
        finally:
            child.stdin.close()
            child.wait(timeout=30)


def run_lock_is_free() -> bool:
    """Whether a fresh handle can take the run-lock file right now."""
    handle = file_lock.try_lock(tour_eoi_sync.lock_path())
    if handle is None:
        return False
    file_lock.release(handle)
    return True


def route_fetch_through(monkeypatch: pytest.MonkeyPatch, fake: Responder) -> None:
    """Make syncs that pass no transport (the API route, the CLI) fetch via *fake*."""
    monkeypatch.setattr(tour_eoi_client, "urllib_fetch", fake)


def make_centre(session: Session, code: str = "MEL", name: str = "Melbourne") -> Centre:
    centre = Centre(name=name, code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def make_sevadar(
    session: Session,
    centre: Centre,
    legacy_id: int | None,
    first: str,
    last: str,
    *,
    middle: str | None = None,
    status: SevadarStatus = SevadarStatus.PIPELINE,
    sangat_status: SangatStatus = SangatStatus.ACTIVE,
    birth_year: int | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre.id,
        first_name=first,
        middle_name=middle,
        last_name=last,
        status=sangat_status,
    )
    session.add(sangat)
    session.commit()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        simsv1_sevadar_id=legacy_id,
        status=status,
        birth_year=birth_year,
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def make_user(session: Session, email: str) -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def user_with(session: Session, email: str, *grants: tuple[Role, str | None]) -> User:
    user = make_user(session, email)
    for role, centre_id in grants:
        assign(session, user, role, centre_id=centre_id)
    return user
