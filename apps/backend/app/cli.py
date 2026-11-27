"""SIMS operational CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from datetime import UTC
from pathlib import Path
from typing import Any

from sqlalchemy import event, inspect, text
from sqlalchemy.engine import make_url
from sqlmodel import Session, create_engine, select

from app.core.config import Settings
from app.core.sqlite import (
    configure_sqlite_connection,
    engine_connect_args,
    is_sqlite_url,
)
from app.core.time import utc_now
from app.fixtures import seed_demo_data, seed_reference_data
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.identifier_alias import (
    ExternalIdentifierAlias,
    IdentifierNamespace,
    IdentifierType,
)
from app.models.tour_eoi import TourEoiSyncStatus, TourEoiSyncTrigger
from app.services import tour_eoi_sync
from app.services.attendance_reconciliation import purge_expired_intake_data
from app.services.correct_attendance import (
    CorrectAttendanceError,
    correct_attendance_rows,
)
from app.services.identifiers import (
    ENTITY_PREFIXES,
    SIMSV1_STATE_PREFIXES,
    ensure_human_references,
    parse_human_reference,
)
from app.services.tour_eoi_schedule import next_due_at
from app.services.tour_eoi_settings import effective_settings

UNSAFE_DB_NAMES = {"db.sqlite3", "legacy_db.sqlite3", "sims.db"}
DEVELOPMENT_DB_NAMES = {"sims-dev.db"}
LOCAL_RETIREMENT_DB_NAMES = {"sims-dev.db", "sims-e2e.db"}
RETIRED_SKILL_TABLES = ("sevadar_skill", "skill")


class CliError(RuntimeError):
    pass


def current_db_url() -> str:
    return os.getenv("DB_URL") or os.getenv("DATABASE_URL") or Settings().DB_URL


def sqlite_path(db_url: str) -> Path:
    url = make_url(db_url)
    if not is_sqlite_url(db_url) or not url.database or url.database == ":memory:":
        raise CliError("DB_URL must point to a file-backed SQLite database")
    return Path(url.database).expanduser().resolve()


def assert_disposable_sqlite(db_url: str) -> Path:
    path = sqlite_path(db_url)
    if path.name in UNSAFE_DB_NAMES:
        raise CliError(f"refusing unsafe database name: {path.name}")
    if path.exists() and path.is_dir():
        raise CliError(f"database path is a directory: {path}")
    return path


def _temporary_roots() -> list[Path]:
    roots = [Path(tempfile.gettempdir()).resolve()]
    runner_temp = os.getenv("RUNNER_TEMP")
    if runner_temp:
        roots.append(Path(runner_temp).expanduser().resolve())
    return roots


def assert_test_database(db_url: str) -> Path:
    path = assert_disposable_sqlite(db_url)
    if path.name in DEVELOPMENT_DB_NAMES:
        raise CliError(f"refusing development database: {path.name}")
    if path.name == "production.db":
        raise CliError(f"test database path is not approved: {path}")
    project_test_path = (Path.cwd() / ".local/test-sims.db").resolve()
    if path != project_test_path and not any(
        path.is_relative_to(temp_root) for temp_root in _temporary_roots()
    ):
        raise CliError(f"test database path is not approved: {path}")
    return path


def create_cli_engine(db_url: str):
    eng = create_engine(db_url, connect_args=engine_connect_args(db_url))
    if is_sqlite_url(db_url):
        event.listen(eng, "connect", configure_sqlite_connection)
    return eng


def verify_test_database() -> int:
    path = assert_test_database(current_db_url())
    print(f"PASS: disposable SQLite database path verified: {path}")
    return 0


def reset_database() -> int:
    db_url = current_db_url()
    path = assert_disposable_sqlite(db_url)
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(f"{path}{suffix}")
        if candidate.exists():
            candidate.unlink()
    print(f"PASS: reset SQLite database path: {path}")
    return 0


def dispose_retired_skills() -> int:
    """Remove retired skill rows from approved local development SQLite only."""
    app_env = os.getenv("APP_ENV")
    if app_env is None:
        app_env = Settings().APP_ENV
    if app_env.strip().lower() != "development":
        raise CliError("retired skill disposal requires APP_ENV=development")

    db_url = current_db_url()
    path = assert_disposable_sqlite(db_url)
    approved_root = (Path.cwd() / ".local").resolve()
    if path.name not in LOCAL_RETIREMENT_DB_NAMES or path.parent != approved_root:
        raise CliError("retired skill disposal requires an approved local SQLite database")

    engine = create_cli_engine(db_url)
    counts: dict[str, int] = {}
    try:
        with engine.begin() as connection:
            tables = set(inspect(connection).get_table_names())
            for table_name in RETIRED_SKILL_TABLES:
                if table_name not in tables:
                    counts[table_name] = 0
                    continue
                counts[table_name] = int(
                    connection.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
                )
                connection.execute(text(f"DELETE FROM {table_name}"))
    finally:
        engine.dispose()

    details = ", ".join(f"{table}={counts[table]}" for table in RETIRED_SKILL_TABLES)
    print(f"PASS: disposed retired skill rows: {details}")
    return 0


def seed_reference() -> int:
    db_url = current_db_url()
    assert_test_database(db_url)
    eng = create_cli_engine(db_url)
    with Session(eng) as session:
        counts = seed_reference_data(session)
    print(f"PASS: seeded reference data: {counts}")
    return 0


def seed_demo() -> int:
    if os.getenv("APP_ENV") == "production":
        raise CliError("refusing to seed demo data in production")
    if Settings().APP_ENV == "production":
        raise CliError("refusing to seed demo data in production")
    db_url = current_db_url()
    raw_path = Path(make_url(db_url).database or "").expanduser()
    if raw_path.is_symlink() or raw_path.parent.is_symlink():
        raise CliError("demo seed refuses symlinked database paths")
    raw_path = Path(make_url(db_url).database or "").expanduser()
    if raw_path.is_symlink() or raw_path.parent.is_symlink():
        raise CliError("demo seed refuses symlinked database paths")
    path = assert_disposable_sqlite(db_url)
    approved_root = (Path.cwd() / ".local").resolve()
    if path.name not in {"sims-dev.db", "test-sims.db", "sims-qa.db", "sims-e2e.db"} or not (
        path.parent == approved_root
        or any(path.parent.is_relative_to(temp_root) for temp_root in _temporary_roots())
    ):
        raise CliError("demo seed requires approved disposable SQLite database")
    eng = create_cli_engine(db_url)
    with Session(eng) as session:
        counts = seed_demo_data(session)
    print(f"PASS: seeded demo data: {counts}")
    return 0


def purge_attendance_intake() -> int:
    if Settings().APP_ENV != "production":
        raise CliError("temporary card purge requires APP_ENV=production")
    if not (os.getenv("DB_URL") or os.getenv("DATABASE_URL")):
        raise CliError("temporary card purge requires explicit DB_URL or DATABASE_URL")
    engine = create_cli_engine(current_db_url())
    try:
        with Session(engine) as session:
            purged = purge_expired_intake_data(session)
    finally:
        engine.dispose()
    print(f"PASS: purged expired temporary card records: {purged}")
    return 0


def _database_centre_code(value: str) -> str:
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError("database centre code is required")
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", code):
        raise argparse.ArgumentTypeError("database centre code must be 1-10 letters or numbers")
    return code


def _backfill_centre_preflight(
    db: Session, requested_code: str
) -> tuple[Centre, list[ExternalIdentifierAlias], list[IdentifierNamespace]]:
    centres = db.exec(select(Centre).where(Centre.code == requested_code)).all()
    if len(centres) != 1:
        if not centres:
            raise CliError(f"database centre code {requested_code!r} is absent")
        raise CliError(f"database centre code {requested_code!r} is ambiguous")
    centre = centres[0]
    state = getattr(centre.state, "value", str(centre.state)) if centre.state else ""
    if state not in SIMSV1_STATE_PREFIXES:
        raise CliError(f"database centre {centre.code!r} has invalid state {state or 'NULL'!r}")

    configured = db.exec(select(DatabaseCentre)).all()
    if len(configured) > 1:
        raise CliError("database_centre contains multiple rows")
    if configured and configured[0].centre_id != centre.id:
        raise CliError("database centre is already configured to a different centre")

    aliases = list(
        db.exec(
            select(ExternalIdentifierAlias).where(
                ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
                ExternalIdentifierAlias.valid_to.is_(None),
            )
        ).all()
    )
    active_by_entity: set[tuple[str, str]] = set()
    active_references: set[tuple[str, str]] = set()
    for alias in aliases:
        key = (alias.entity_type, alias.entity_uuid)
        if key in active_by_entity:
            raise CliError(
                f"multiple active HUMAN_REF aliases for {alias.entity_type} {alias.entity_uuid}"
            )
        active_by_entity.add(key)
        entity_prefix = ENTITY_PREFIXES.get(alias.entity_type)
        if entity_prefix is None:
            raise CliError(f"unsupported HUMAN_REF entity type: {alias.entity_type}")
        expected_namespace = f"{entity_prefix}-{centre.code.upper()}"
        if alias.site_scope != centre.id or alias.namespace != expected_namespace:
            raise CliError(f"wrong HUMAN_REF namespace for {alias.entity_type} {alias.entity_uuid}")
        reference_key = (alias.namespace, alias.external_id)
        if reference_key in active_references:
            raise CliError(f"duplicate active HUMAN_REF {alias.external_id}")
        active_references.add(reference_key)
        try:
            parse_human_reference(
                alias.external_id,
                expected_entity_prefix=entity_prefix,
                expected_centre_code=str(centre.code).upper(),
            )
        except ValueError as exc:
            raise CliError(
                f"invalid HUMAN_REF value for {alias.entity_type} {alias.entity_uuid}"
            ) from exc

    namespaces = list(db.exec(select(IdentifierNamespace)).all())
    for namespace in namespaces:
        entity_prefix = ENTITY_PREFIXES.get(namespace.entity_type)
        if entity_prefix is None:
            raise CliError(f"unsupported identifier namespace type: {namespace.entity_type}")
        expected_prefix = f"{entity_prefix}-{centre.code.upper()}"
        if namespace.centre_id != centre.id or namespace.prefix != expected_prefix:
            raise CliError(f"invalid identifier namespace row: {namespace.id}")
    return centre, aliases, namespaces


def _record_backfill_audit(db: Session, record, centre_id: str) -> None:
    entity_centre = db.execute(
        text(
            "SELECT centre_id FROM sangat WHERE id = :entity_id "
            "UNION ALL SELECT centre_id FROM family WHERE id = :entity_id "
            "UNION ALL SELECT m.centre_id FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id WHERE s.id = :entity_id"
        ),
        {"entity_id": record.entity_uuid},
    ).scalar_one_or_none()
    db.add(
        AuditLog(
            id=new_uuid(),
            created_by="system",
            updated_by="system",
            entity_type=record.entity_type,
            entity_id=record.entity_uuid,
            centre_id=entity_centre or centre_id,
            action="identifier.human_ref.backfill",
            event_class="SYSTEM_IMPORT",
            source="SYSTEM",
            field="human_reference",
            new_value=json.dumps(record.external_id),
            reason=f"Allocated {record.namespace} sequence {record.sequence}.",
            redaction_policy="default-v1",
        )
    )


def _seed_sevadar_sequence(db: Session) -> None:
    maximum = db.execute(text("SELECT MAX(simsv1_sevadar_id) FROM sevadar")).scalar_one()
    if maximum is None:
        return
    namespace = db.exec(
        select(IdentifierNamespace).where(IdentifierNamespace.entity_type == "sevadar")
    ).one()
    expected = int(maximum) + 1
    if namespace.next_sequence < expected:
        namespace.next_sequence = expected
        db.add(namespace)
        db.flush()


def _backfill_report(db: Session, records, *, mode: str, centre: Centre) -> dict[str, Any]:
    sevadar_ids = {
        str(row[0]): row[1]
        for row in db.execute(text("SELECT id, simsv1_sevadar_id FROM sevadar")).all()
    }
    rows = [
        {
            "entity_type": record.entity_type,
            "entity_uuid": record.entity_uuid,
            "simsv1_sevadar_id": (
                sevadar_ids.get(record.entity_uuid) if record.entity_type == "sevadar" else None
            ),
            "human_reference": record.external_id,
            "classification": "already correct" if not record.created else "needs human reference",
        }
        for record in records
    ]
    totals: dict[str, dict[str, int]] = {}
    for record in records:
        counts = totals.setdefault(record.entity_type, {"total": 0, "created": 0, "existing": 0})
        counts["total"] += 1
        counts["created" if record.created else "existing"] += 1
    namespaces = {
        namespace.entity_type: namespace.next_sequence
        for namespace in db.exec(select(IdentifierNamespace)).all()
    }
    return {
        "mode": mode,
        "database_centre": {
            "id": centre.id,
            "code": centre.code,
            "state": getattr(centre.state, "value", str(centre.state)),
        },
        "totals": totals,
        "next_sequence": namespaces,
        "rows": rows,
    }


def _run_identifier_backfill(db: Session, *, requested_code: str, apply: bool) -> dict[str, Any]:
    centre, _, _ = _backfill_centre_preflight(db, requested_code)
    try:
        if not db.exec(select(DatabaseCentre)).all():
            db.add(DatabaseCentre(centre_id=centre.id))
            db.flush()
        records = ensure_human_references(
            db,
            writer_id="identifier-backfill",
            created_by="system",
            lease_seconds=600,
        )
        for record in records:
            if record.created:
                _record_backfill_audit(db, record, centre.id)
        _seed_sevadar_sequence(db)
        report = _backfill_report(db, records, mode="apply" if apply else "preview", centre=centre)
        if apply:
            db.commit()
        else:
            db.rollback()
        return report
    except Exception:
        db.rollback()
        raise


def backfill_identifiers(*, requested_code: str, apply: bool) -> int:
    engine = create_cli_engine(current_db_url())
    try:
        with Session(engine) as db:
            report = _run_identifier_backfill(
                db,
                requested_code=_database_centre_code(requested_code),
                apply=apply,
            )
    except CliError:
        raise
    except Exception as exc:
        raise CliError(str(exc)) from exc
    finally:
        engine.dispose()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _run_correct_attendance(db: Session) -> int:
    try:
        return correct_attendance_rows(db)
    except CorrectAttendanceError as exc:
        db.rollback()
        raise CliError(str(exc)) from exc


def correct_attendance_command() -> int:
    engine = create_cli_engine(current_db_url())
    try:
        with Session(engine) as db:
            corrected = _run_correct_attendance(db)
    except CliError:
        raise
    except Exception as exc:
        raise CliError(str(exc)) from exc
    finally:
        engine.dispose()

    if corrected:
        print(f"{corrected} rows corrected")
    else:
        print("0 rows needed correction")
    return 0


def _run_tour_eoi_sync(db: Session, *, force: bool) -> str:
    """Run the tour EOI sync when it is enabled, configured and due (or forced).

    Returns the one-line outcome. A FAILED run is recorded like any other run
    and is not a command failure (Decision 038: the timer just tries again).
    """
    config = effective_settings(db)
    if not config.tour_eoi_configured:
        return "tour-eoi sync: skipped (integration is not configured)"
    if not force:
        if not config.tour_eoi_sync_enabled:
            return "tour-eoi sync: skipped (scheduled sync is disabled)"
        now = utc_now()
        history = tour_eoi_sync.sync_history(db)
        due_at = next_due_at(
            now,
            history.last_success_at,
            history.last_attempt_at,
            history.consecutive_failures,
            config.tour_eoi_interval_minutes,
        )
        if now < due_at:
            due = due_at.astimezone(UTC).replace(microsecond=0, tzinfo=None).isoformat()
            return f"tour-eoi sync: skipped (not due until {due}Z)"
    # No signed-in user to audit: a forced run is recorded as SCHEDULED too.
    run = tour_eoi_sync.run_sync(db, trigger=TourEoiSyncTrigger.SCHEDULED.value, config=config)
    if run is None:
        return "tour-eoi sync: skipped (a sync is already running)"
    if run.status == TourEoiSyncStatus.SUCCEEDED.value:
        summary = (
            f"tour-eoi sync: SUCCEEDED fetched={run.fetched} created={run.created} "
            f"updated={run.updated} removed={run.removed}"
        )
        return f"{summary} ({run.warning})" if run.warning else summary
    return f"tour-eoi sync: FAILED {run.error}"


def tour_eoi_sync_command(*, force: bool) -> int:
    engine = create_cli_engine(current_db_url())
    try:
        with Session(engine) as db:
            outcome = _run_tour_eoi_sync(db, force=force)
    except CliError:
        raise
    except Exception as exc:
        raise CliError(f"tour-eoi sync errored ({type(exc).__name__})") from exc
    finally:
        engine.dispose()
    print(outcome)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("verify-test-database")
    subparsers.add_parser(
        "correct-attendance",
        help="correct attendance centres and timezone-derived timestamps",
    )
    backfill_parser = subparsers.add_parser(
        "backfill-identifiers", help="allocate database-centre human references"
    )
    backfill_parser.add_argument("--database-centre", type=_database_centre_code, required=True)
    backfill_parser.add_argument(
        "--apply", action="store_true", help="write changes; preview is default"
    )
    tour_eoi_parser = subparsers.add_parser(
        "tour-eoi-sync",
        help="mirror tour EOIs from the tour-eoi service when the scheduled sync is due",
    )
    tour_eoi_parser.add_argument(
        "--force", action="store_true", help="sync now even if disabled or not yet due"
    )

    db_parser = subparsers.add_parser("db")
    db_subparsers = db_parser.add_subparsers(dest="db_command", required=True)
    reset_parser = db_subparsers.add_parser("reset")
    reset_parser.add_argument("--profile", choices=("development", "qa"), required=True)
    db_subparsers.add_parser("dispose-retired-skills")
    purge_parser = db_subparsers.add_parser("purge-attendance-intake")
    purge_parser.add_argument("--confirm", action="store_true", required=True)

    seed_parser = subparsers.add_parser("seed")
    seed_subparsers = seed_parser.add_subparsers(dest="seed_command", required=True)
    seed_subparsers.add_parser("reference")
    seed_subparsers.add_parser("demo")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "verify-test-database":
            return verify_test_database()
        if args.command == "correct-attendance":
            return correct_attendance_command()
        if args.command == "tour-eoi-sync":
            return tour_eoi_sync_command(force=args.force)
        if args.command == "backfill-identifiers":
            return backfill_identifiers(
                requested_code=args.database_centre,
                apply=args.apply,
            )
        if args.command == "db" and args.db_command == "reset":
            return reset_database()
        if args.command == "db" and args.db_command == "dispose-retired-skills":
            return dispose_retired_skills()
        if args.command == "db" and args.db_command == "purge-attendance-intake":
            return purge_attendance_intake()
        if args.command == "seed" and args.seed_command == "reference":
            return seed_reference()
        if args.command == "seed" and args.seed_command == "demo":
            return seed_demo()
    except CliError as exc:
        print(f"FAIL: {exc}")
        return 1
    raise CliError("unhandled command")


if __name__ == "__main__":
    raise SystemExit(main())
