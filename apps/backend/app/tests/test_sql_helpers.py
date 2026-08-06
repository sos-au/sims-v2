"""Database-dialect SQL helper tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.sql import cast_text_expr, concat_expr, full_name_expr, iso_weekday_expr

pytestmark = pytest.mark.unit


def _db(dialect: str) -> SimpleNamespace:
    return SimpleNamespace(get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name=dialect)))


def test_sqlite_helpers_use_sqlite_expressions() -> None:
    db = _db("sqlite")

    assert cast_text_expr("person.id", db) == "CAST(person.id AS TEXT)"
    assert "strftime('%w'" in iso_weekday_expr("attendance.day", db)
    assert " || " in full_name_expr("person.first_name", "person.last_name", db)
    assert " || " in concat_expr(("person.first_name", "person.last_name"), db)


def test_mysql_helpers_use_mysql_expressions() -> None:
    db = _db("mysql")

    assert cast_text_expr("person.id", db) == "CAST(person.id AS CHAR)"
    assert iso_weekday_expr("attendance.day", db) == "(WEEKDAY(attendance.day) + 1)"
    assert "CONCAT(" in full_name_expr("person.first_name", "person.last_name", db)
    assert concat_expr(("person.first_name", "person.last_name"), db) == (
        "CONCAT(person.first_name, person.last_name)"
    )
