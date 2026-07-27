"""Apply a static SQL seed/clean script against DB_URL.

Used by the thin wrappers in ``scripts/test/``. SQL files live in
``scripts/test/sql/`` and do not depend on ``db.sqlite3.local``.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import text

from app.core.database import create_configured_engine
from app.core.sqlite import is_sqlite_url

SQL_DIR = Path(__file__).resolve().parent / "sql"


def _split_statements(sql: str) -> list[str]:
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'" and in_single:
            if i + 1 < len(sql) and sql[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            in_single = False
            buf.append(ch)
            i += 1
            continue
        if ch == "'" and not in_single:
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == ";" and not in_single:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _strip_line_comments(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        if line.lstrip().startswith("--"):
            continue
        lines.append(line)
    return "\n".join(lines)


def apply_sql_file(filename: str) -> None:
    path = SQL_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"SQL file not found: {path}")

    db_url = os.environ.get("DB_URL")
    if not db_url:
        raise RuntimeError("DB_URL is not set")

    statements = _split_statements(_strip_line_comments(path.read_text(encoding="utf-8")))
    engine = create_configured_engine(db_url)
    sqlite = is_sqlite_url(db_url)

    print(f"Applying {path.name} ({len(statements)} statements)…")

    # SQLite: foreign_keys pragma must be toggled outside an open transaction.
    with engine.connect() as conn:
        if sqlite:
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            conn.commit()
        else:
            conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
            conn.commit()

        trans = conn.begin()
        try:
            for stmt in statements:
                upper = stmt.upper().lstrip()
                if upper.startswith("PRAGMA ") or upper.startswith("SET FOREIGN_KEY"):
                    continue
                if upper in ("BEGIN", "COMMIT", "ROLLBACK", "BEGIN TRANSACTION"):
                    continue
                conn.execute(text(stmt))
            trans.commit()
        except Exception:
            trans.rollback()
            raise
        finally:
            if sqlite:
                conn.execute(text("PRAGMA foreign_keys=ON"))
                conn.commit()
            else:
                conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
                conn.commit()

    print(f"Done: {path.name}")
