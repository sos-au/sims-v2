"""Tests for bounded SQLite reconciliation evidence."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPT_ROOT = Path(__file__).resolve().parents[4] / "scripts"
sys.path.insert(0, str(SCRIPT_ROOT))

from reconcile_sqlite import ReconciliationError, build_report, main  # noqa: E402, I001


pytestmark = pytest.mark.unit


def _database(
    path: Path,
    statements: list[str],
    rows: list[tuple[str, tuple]],
    encoding: str | None = None,
) -> None:
    connection = sqlite3.connect(path)
    try:
        with connection:
            if encoding is not None:
                connection.execute(f"PRAGMA encoding = '{encoding}'")
            for statement in statements:
                connection.execute(statement)
            for statement, values in rows:
                connection.execute(statement, values)
    finally:
        connection.close()


def test_report_and_checksum_are_deterministic_for_different_insert_order(tmp_path: Path) -> None:
    statements = [
        "CREATE TABLE records (id INTEGER PRIMARY KEY, label TEXT, amount REAL, payload BLOB)",
    ]
    values = [
        ("INSERT INTO records VALUES (?, ?, ?, ?)", (2, "two", 2.5, b"\x00two")),
        ("INSERT INTO records VALUES (?, ?, ?, ?)", (1, "one", 1.0, b"one")),
        ("INSERT INTO records VALUES (?, ?, ?, ?)", (3, None, -0.0, b"")),
    ]
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    _database(first, statements, values)
    _database(second, statements, list(reversed(values)))

    first_report = build_report(first)
    second_report = build_report(second)

    assert first_report == second_report
    assert first_report["schema_version"] == 1
    assert first_report["profile"] == "sqlite"
    assert "mysql" not in json.dumps(first_report).lower()
    assert first_report["tables"]["records"]["row_count"] == 3
    assert len(first_report["tables"]["records"]["sha256"]) == 64


def test_report_includes_all_alembic_revisions(tmp_path: Path) -> None:
    database = tmp_path / "migrated.db"
    _database(
        database,
        ["CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"],
        [
            ("INSERT INTO alembic_version VALUES (?)", ("head-b",)),
            ("INSERT INTO alembic_version VALUES (?)", ("head-a",)),
        ],
    )

    report = build_report(database)

    assert report["alembic_revisions"] == ["head-a", "head-b"]


def test_report_counts_composite_fk_orphans_and_skips_nullable_rows(tmp_path: Path) -> None:
    database = tmp_path / "foreign-keys.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            "CREATE TABLE parents (parent_id INTEGER, revision INTEGER, "
            "PRIMARY KEY (parent_id, revision))"
        )
        connection.execute(
            "CREATE TABLE children (parent_id INTEGER, revision INTEGER, label TEXT, "
            "FOREIGN KEY (PARENT_ID, REVISION) REFERENCES PARENTS (PARENT_ID, REVISION))"
        )
        connection.execute("INSERT INTO parents VALUES (1, 1)")
        connection.executemany(
            "INSERT INTO children VALUES (?, ?, ?)",
            [(1, 1, "valid"), (2, 1, "orphan"), (2, None, "partial-null"), (None, None, "null")],
        )
        connection.commit()
    finally:
        connection.close()

    report = build_report(database)

    assert report["foreign_key_orphans"] == [
        {
            "columns": ["parent_id", "revision"],
            "foreign_key_id": 0,
            "orphan_count": 1,
            "parent_columns": ["parent_id", "revision"],
            "parent_table": "parents",
            "table": "children",
        }
    ]


def test_checksum_sort_is_independent_of_sqlite_text_encoding(tmp_path: Path) -> None:
    statements = ["CREATE TABLE records (label TEXT, record_id INTEGER, payload BLOB)"]
    values = [
        ("INSERT INTO records VALUES (?, ?, ?)", (chr(0x0080), 1, b"one")),
        ("INSERT INTO records VALUES (?, ?, ?)", (chr(0x0100), 2, b"two")),
        ("INSERT INTO records VALUES (?, ?, ?)", ("plain", 3, b"three")),
    ]
    utf8_database = tmp_path / "utf8.db"
    utf16_database = tmp_path / "utf16.db"
    _database(utf8_database, statements, values, encoding="UTF-8")
    _database(utf16_database, statements, list(reversed(values)), encoding="UTF-16le")

    utf8_report = build_report(utf8_database)
    utf16_report = build_report(utf16_database)

    assert utf8_report["tables"]["records"] == utf16_report["tables"]["records"]


def test_report_quotes_discovered_identifiers(tmp_path: Path) -> None:
    database = tmp_path / "quoted-identifiers.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute('CREATE TABLE "strange""table" ("strange""column" TEXT)')
        connection.execute('INSERT INTO "strange""table" VALUES (?)', ("value",))
        connection.commit()
    finally:
        connection.close()

    report = build_report(database)

    assert report["tables"]['strange"table']["row_count"] == 1


def test_report_rejects_table_over_row_cap(tmp_path: Path) -> None:
    database = tmp_path / "too-many-rows.db"
    _database(
        database,
        ["CREATE TABLE records (id INTEGER PRIMARY KEY)"],
        [("INSERT INTO records VALUES (?)", (1,)), ("INSERT INTO records VALUES (?)", (2,))],
    )

    with pytest.raises(ReconciliationError, match="exceeds row cap"):
        build_report(database, max_rows=1)


def test_report_rejects_invalid_parent_key(tmp_path: Path) -> None:
    database = tmp_path / "invalid-parent-key.db"
    _database(
        database,
        [
            "CREATE TABLE parents (parent_id INTEGER)",
            "CREATE TABLE children (parent_id INTEGER, "
            "FOREIGN KEY (parent_id) REFERENCES parents (parent_id))",
        ],
        [],
    )

    with pytest.raises(ReconciliationError, match="valid parent keys"):
        build_report(database)


def test_report_rejects_parent_unique_index_with_wrong_collation(tmp_path: Path) -> None:
    database = tmp_path / "invalid-parent-collation.db"
    _database(
        database,
        [
            "CREATE TABLE parents (parent_id TEXT COLLATE BINARY)",
            "CREATE UNIQUE INDEX parents_wrong_key ON parents (parent_id COLLATE NOCASE)",
            "CREATE TABLE children (parent_id TEXT, "
            "FOREIGN KEY (parent_id) REFERENCES parents (parent_id))",
        ],
        [],
    )

    with pytest.raises(ReconciliationError, match="valid parent keys"):
        build_report(database)


@pytest.mark.parametrize(
    "database_name", ["missing.db", "not-sqlite.db", "db.sqlite3", "DB.SQLITE3"]
)
def test_report_rejects_missing_invalid_and_development_databases(
    tmp_path: Path, database_name: str
) -> None:
    database = tmp_path / database_name
    if database_name == "not-sqlite.db":
        database.write_text("not SQLite", encoding="utf-8")
    elif database_name == "db.sqlite3":
        sqlite3.connect(database).close()

    with pytest.raises(ReconciliationError):
        build_report(database)


def test_cli_writes_json_output_file_and_supports_stdout(tmp_path: Path, capsys) -> None:
    database = tmp_path / "output-source.db"
    output = tmp_path / "nested" / "report.json"
    _database(database, ["CREATE TABLE records (id INTEGER PRIMARY KEY)"], [])

    assert main(["--database", str(database), "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["profile"] == "sqlite"
    assert capsys.readouterr().out == ""

    assert main(["--database", str(database)]) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "sqlite"


def test_cli_keeps_source_bytes_unchanged(tmp_path: Path) -> None:
    database = tmp_path / "source.db"
    output = tmp_path / "report.json"
    _database(database, ["CREATE TABLE records (id INTEGER PRIMARY KEY)"], [])
    source_hash = hashlib.sha256(database.read_bytes()).digest()

    assert main(["--database", str(database), "--output", str(output)]) == 0

    assert hashlib.sha256(database.read_bytes()).digest() == source_hash


def test_cli_rejects_hard_link_output_path(tmp_path: Path, capsys) -> None:
    database = tmp_path / "source.db"
    output = tmp_path / "hard-link.json"
    _database(database, ["CREATE TABLE records (id INTEGER PRIMARY KEY)"], [])
    output.hardlink_to(database)
    source_hash = hashlib.sha256(database.read_bytes()).digest()

    assert main(["--database", str(database), "--output", str(output)]) == 1
    assert "refer to the database" in capsys.readouterr().err
    assert hashlib.sha256(database.read_bytes()).digest() == source_hash
