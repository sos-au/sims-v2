"""Engine connection helpers shared by app runtime and Alembic.

The backend is dialect-agnostic and chosen entirely by ``DB_URL``:
``sqlite:///…`` for a self-contained local/desktop deployment, or
``mysql+pymysql://…`` for a hosted/multi-user server. The SQLite-specific
function shims and pragmas below only attach when the URL is SQLite.
"""

import os
import sqlite3
from datetime import UTC, date, datetime

from sqlalchemy.engine import make_url

MINIMUM_SQLITE_VERSION = (3, 50, 4)
WAL_SQLITE_VERSION = (3, 51, 3)


def ensure_supported_sqlite() -> None:
    if sqlite3.sqlite_version_info < MINIMUM_SQLITE_VERSION:
        required = ".".join(str(part) for part in MINIMUM_SQLITE_VERSION)
        raise RuntimeError(
            f"SQLite {required} or newer is required; found {sqlite3.sqlite_version}"
        )


def sqlite_journal_mode() -> str:
    ensure_supported_sqlite()
    return "WAL" if sqlite3.sqlite_version_info >= WAL_SQLITE_VERSION else "DELETE"


def is_sqlite_url(db_url: str) -> bool:
    return make_url(db_url).get_backend_name() == "sqlite"


def engine_connect_args(db_url: str) -> dict[str, object]:
    """Driver connect-args for the given DB URL.

    * SQLite → allow cross-thread connection use (SQLAlchemy hands connections
      between the request threadpool and background jobs).
    * MySQL  → attach a CA bundle for TLS when ``DB_SSL_CA`` is set. Managed
      MySQL (e.g. Azure) requires TLS; a local MySQL needs nothing.
    """
    if is_sqlite_url(db_url):
        return {"check_same_thread": False}
    args: dict[str, object] = {}
    ssl_ca = os.getenv("DB_SSL_CA")
    if ssl_ca:
        args["ssl_ca"] = ssl_ca
    return args


def _sqlite_now() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _sqlite_adapt_date(value: date) -> str:
    return value.isoformat()


def _sqlite_adapt_datetime(value: datetime) -> str:
    return value.isoformat(sep=" ")


sqlite3.register_adapter(date, _sqlite_adapt_date)
sqlite3.register_adapter(datetime, _sqlite_adapt_datetime)


def _sqlite_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _sqlite_year(value: object) -> int | None:
    parsed = _sqlite_datetime(value)
    return parsed.year if parsed else None


def _sqlite_month(value: object) -> int | None:
    parsed = _sqlite_datetime(value)
    return parsed.month if parsed else None


def _sqlite_lpad(value: object, width: int, fill: object) -> str:
    return str(value).rjust(int(width), str(fill)[:1] or " ")


def configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
    ensure_supported_sqlite()
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=10000")
    expected_journal_mode = sqlite_journal_mode().lower()
    journal_mode = cursor.execute(f"PRAGMA journal_mode={expected_journal_mode}").fetchone()
    if journal_mode is None or journal_mode[0].lower() != expected_journal_mode:
        actual_journal_mode = journal_mode[0] if journal_mode else "[missing output]"
        raise RuntimeError(
            f"SQLite journal mode could not be set to {expected_journal_mode}: "
            f"found {actual_journal_mode}"
        )
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA cache_size=-32000")
    cursor.execute("PRAGMA mmap_size=134217728")
    cursor.execute("PRAGMA optimize")
    cursor.close()

    dbapi_connection.create_function("NOW", 0, _sqlite_now)
    dbapi_connection.create_function("CURDATE", 0, lambda: date.today().isoformat())
    dbapi_connection.create_function("YEAR", 1, _sqlite_year)
    dbapi_connection.create_function("MONTH", 1, _sqlite_month)
    dbapi_connection.create_function("LPAD", 3, _sqlite_lpad)
    dbapi_connection.create_function(
        "CONCAT", -1, lambda *parts: "".join("" if p is None else str(p) for p in parts)
    )
