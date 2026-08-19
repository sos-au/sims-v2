"""SIMS operational CLI."""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlalchemy.engine import make_url
from sqlmodel import Session, create_engine

from app.core.config import Settings
from app.core.sqlite import (
    configure_sqlite_connection,
    engine_connect_args,
    is_sqlite_url,
)
from app.fixtures import seed_demo_data, seed_reference_data
from app.services.attendance_reconciliation import purge_expired_intake_data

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
        raise CliError("attendance intake purge requires APP_ENV=production")
    if not (os.getenv("DB_URL") or os.getenv("DATABASE_URL")):
        raise CliError("attendance intake purge requires explicit DB_URL or DATABASE_URL")
    engine = create_cli_engine(current_db_url())
    try:
        with Session(engine) as session:
            purged = purge_expired_intake_data(session)
    finally:
        engine.dispose()
    print(f"PASS: purged attendance intake records: {purged}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("verify-test-database")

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
