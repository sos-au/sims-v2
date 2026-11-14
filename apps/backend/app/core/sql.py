"""Small SQL-dialect helpers for raw-query endpoints."""

from __future__ import annotations

from sqlmodel import Session


def is_sqlite(db: Session) -> bool:
    return db.get_bind().dialect.name == "sqlite"


def full_name_expr(first_col: str, last_col: str, db: Session) -> str:
    if is_sqlite(db):
        return f"TRIM(COALESCE({first_col}, '') || ' ' || COALESCE({last_col}, ''))"
    return f"TRIM(CONCAT(COALESCE({first_col}, ''), ' ', COALESCE({last_col}, '')))"


def cast_text_expr(column: str, db: Session) -> str:
    """Cast a SQL expression to text on supported database dialects."""
    target = "TEXT" if is_sqlite(db) else "CHAR"
    return f"CAST({column} AS {target})"


def concat_expr(columns: list[str] | tuple[str, ...], db: Session) -> str:
    """Concatenate SQL expressions without relying on SQLite's ``||`` operator."""
    if is_sqlite(db):
        return " || ".join(columns)
    return f"CONCAT({', '.join(columns)})"


def iso_weekday_expr(column: str, db: Session) -> str:
    """Return ISO weekday number, Monday=1 through Sunday=7."""
    if is_sqlite(db):
        return f"((CAST(strftime('%w', {column}) AS INTEGER) + 6) % 7) + 1"
    return f"(WEEKDAY({column}) + 1)"


def quarter_expr(column: str, db: Session) -> str:
    """Return calendar quarter number, 1 through 4."""
    if is_sqlite(db):
        return f"((CAST(strftime('%m', {column}) AS INTEGER) + 2) / 3)"
    return f"QUARTER({column})"


def duration_minutes_expr(start_col: str, end_col: str, db: Session) -> str:
    if is_sqlite(db):
        # julianday() is a float, so an exact 195 minutes can come back as 194.99999.
        # Round to whole seconds first; integer division then drops part minutes.
        seconds = f"(julianday({end_col}) - julianday({start_col})) * 86400"
        return f"CAST(ROUND({seconds}) AS INTEGER) / 60"
    return f"TIMESTAMPDIFF(MINUTE, {start_col}, {end_col})"


def month_bucket_expr(date_col: str, db: Session) -> str:
    if is_sqlite(db):
        return f"strftime('%Y-%m', {date_col})"
    return f"CONCAT(YEAR({date_col}), '-', LPAD(MONTH({date_col}), 2, '0'))"
