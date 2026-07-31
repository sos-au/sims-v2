"""Small SQL-dialect helpers for raw-query endpoints."""

from __future__ import annotations

from sqlmodel import Session


def is_sqlite(db: Session) -> bool:
    return db.get_bind().dialect.name == "sqlite"


def full_name_expr(first_col: str, last_col: str, db: Session) -> str:
    if is_sqlite(db):
        return f"TRIM(COALESCE({first_col}, '') || ' ' || COALESCE({last_col}, ''))"
    return f"TRIM(CONCAT(COALESCE({first_col}, ''), ' ', COALESCE({last_col}, '')))"


def duration_minutes_expr(start_col: str, end_col: str, db: Session) -> str:
    if is_sqlite(db):
        return f"CAST((julianday({end_col}) - julianday({start_col})) * 24 * 60 AS INTEGER)"
    return f"TIMESTAMPDIFF(MINUTE, {start_col}, {end_col})"


def month_bucket_expr(date_col: str, db: Session) -> str:
    if is_sqlite(db):
        return f"strftime('%Y-%m', {date_col})"
    return f"CONCAT(YEAR({date_col}), '-', LPAD(MONTH({date_col}), 2, '0'))"


def distinct_sevadar_day_expr(sevadar_col: str, day_col: str, db: Session) -> str:
    """Build a stable distinct key from sevadar id and indexed day column."""
    if is_sqlite(db):
        return f"{sevadar_col} || '|' || {day_col}"
    return f"CONCAT({sevadar_col}, '|', {day_col})"
