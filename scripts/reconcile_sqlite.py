"""Create bounded, deterministic reconciliation evidence for one SQLite database."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_MAX_ROWS = 100_000
SQLITE_HEADER = b"SQLite format 3\x00"
VIRTUAL_TABLE_RE = re.compile(r"^\s*CREATE\s+VIRTUAL\s+TABLE\b", re.IGNORECASE)


class ReconciliationError(RuntimeError):
    """Raised when reliable SQLite evidence cannot be produced."""


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    primary_key_position: int


@dataclass(frozen=True)
class TableInfo:
    name: str
    columns: tuple[ColumnInfo, ...]
    sql: str

    @property
    def primary_key_columns(self) -> tuple[str, ...]:
        columns = [column for column in self.columns if column.primary_key_position]
        return tuple(
            column.name
            for column in sorted(
                columns, key=lambda column: column.primary_key_position
            )
        )


@dataclass(frozen=True)
class ForeignKeyInfo:
    table: str
    foreign_key_id: int
    columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]


def _quote_identifier(identifier: str) -> str:
    """Quote one SQLite identifier without allowing SQL syntax injection."""
    if not isinstance(identifier, str) or "\x00" in identifier:
        raise ReconciliationError("database contains an invalid SQLite identifier")
    return '"' + identifier.replace('"', '""') + '"'


def _sqlite_identifier_key(identifier: str) -> str:
    return "".join(
        chr(ord(character) + 32) if "A" <= character <= "Z" else character
        for character in identifier
    )


def _resolve_identifier(
    requested: str, candidates: Sequence[str], description: str
) -> str:
    if not isinstance(requested, str):
        raise ReconciliationError(f"{description} is not a valid SQLite identifier")
    key = _sqlite_identifier_key(requested)
    matches = [
        candidate
        for candidate in candidates
        if _sqlite_identifier_key(candidate) == key
    ]
    if len(matches) != 1:
        raise ReconciliationError(
            f"{description} {requested!r} does not resolve uniquely"
        )
    return matches[0]


def _positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _validated_database_path(database: Path) -> Path:
    candidate = database.expanduser()
    if candidate.name.lower() == "db.sqlite3":
        raise ReconciliationError("refusing development database named db.sqlite3")
    try:
        path = candidate.resolve(strict=True)
    except OSError as exc:
        raise ReconciliationError(
            f"database is missing or unreadable: {database}"
        ) from exc

    if path.name.lower() == "db.sqlite3":
        raise ReconciliationError("refusing development database named db.sqlite3")
    if not path.is_file():
        raise ReconciliationError(f"database is not a regular file: {database}")
    if not os.access(path, os.R_OK):
        raise ReconciliationError(f"database is not readable: {database}")

    try:
        with path.open("rb") as handle:
            header = handle.read(len(SQLITE_HEADER))
    except OSError as exc:
        raise ReconciliationError(f"database is not readable: {database}") from exc
    if header != SQLITE_HEADER:
        raise ReconciliationError(f"database is not a SQLite database: {database}")
    return path


def _connect_read_only(path: Path) -> sqlite3.Connection:
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5.0)
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        return connection
    except sqlite3.Error as exc:
        if connection is not None:
            connection.close()
        raise ReconciliationError(
            f"could not open SQLite database read-only: {path}"
        ) from exc


def _load_table_info(connection: sqlite3.Connection) -> dict[str, TableInfo]:
    rows = connection.execute(
        'SELECT "name", "sql" FROM "sqlite_master" '
        'WHERE "type" = \'table\' ORDER BY "name" COLLATE BINARY'
    ).fetchall()
    tables: dict[str, TableInfo] = {}
    for name, sql in rows:
        if not isinstance(name, str) or name.lower().startswith("sqlite_"):
            continue
        if not isinstance(sql, str):
            raise ReconciliationError(f"table {name!r} has no usable schema SQL")
        if VIRTUAL_TABLE_RE.match(sql):
            raise ReconciliationError(f"virtual table {name!r} is unsupported")

        columns = _load_columns(connection, name)
        if any(
            _sqlite_identifier_key(existing) == _sqlite_identifier_key(name)
            for existing in tables
        ):
            raise ReconciliationError(f"duplicate SQLite table name {name!r}")
        tables[name] = TableInfo(name=name, columns=columns, sql=sql)

    if not tables:
        return {}
    return dict(sorted(tables.items()))


def _load_columns(connection: sqlite3.Connection, table: str) -> tuple[ColumnInfo, ...]:
    rows = connection.execute(
        f"PRAGMA table_xinfo({_quote_identifier(table)})"
    ).fetchall()
    columns: list[ColumnInfo] = []
    names: set[str] = set()
    for row in rows:
        if len(row) < 7:
            raise ReconciliationError(
                f"table {table!r} has unsupported column metadata"
            )
        _, name, _, _, _, primary_key_position, hidden = row[:7]
        if not isinstance(name, str) or _sqlite_identifier_key(name) in names:
            raise ReconciliationError(f"table {table!r} has invalid column metadata")
        if hidden not in (0, 2, 3):
            raise ReconciliationError(f"table {table!r} has unsupported hidden columns")
        if not isinstance(primary_key_position, int) or primary_key_position < 0:
            raise ReconciliationError(
                f"table {table!r} has invalid primary-key metadata"
            )
        names.add(_sqlite_identifier_key(name))
        columns.append(ColumnInfo(name=name, primary_key_position=primary_key_position))

    if not columns:
        raise ReconciliationError(f"table {table!r} has no usable columns")
    primary_key_positions = sorted(
        column.primary_key_position for column in columns if column.primary_key_position
    )
    if primary_key_positions != list(range(1, len(primary_key_positions) + 1)):
        raise ReconciliationError(
            f"table {table!r} has invalid composite primary-key metadata"
        )
    return tuple(columns)


def _serialise_value(value: Any) -> bytes:
    try:
        if value is None:
            tag, payload = b"N", b""
        elif isinstance(value, int) and not isinstance(value, bool):
            tag, payload = b"I", str(value).encode("ascii")
        elif isinstance(value, float):
            tag, payload = b"F", struct.pack(">d", value)
        elif isinstance(value, str):
            tag, payload = b"T", value.encode("utf-8")
        elif isinstance(value, (bytes, bytearray, memoryview)):
            tag, payload = b"B", bytes(value)
        else:
            raise ReconciliationError(
                f"unsupported SQLite value type: {type(value).__name__}"
            )
        return tag + str(len(payload)).encode("ascii") + b":" + payload
    except ReconciliationError:
        raise
    except (UnicodeError, ValueError, TypeError, OverflowError, struct.error) as exc:
        raise ReconciliationError("could not serialise SQLite value") from exc


def _serialise_row(row: Sequence[Any]) -> bytes:
    serialised = bytearray(b"row:")
    for value in row:
        serialised.extend(_serialise_value(value))
    serialised.extend(b"\n")
    return bytes(serialised)


def _serialise_sort_key(row: Sequence[Any], table: TableInfo) -> bytes:
    column_indexes = {column.name: index for index, column in enumerate(table.columns)}
    ordering_columns = list(table.primary_key_columns) + [
        column.name for column in table.columns
    ]
    serialised = bytearray()
    for column in ordering_columns:
        serialised.extend(_serialise_value(row[column_indexes[column]]))
    return bytes(serialised)


def _table_report(
    connection: sqlite3.Connection,
    sort_connection: sqlite3.Connection,
    table: TableInfo,
    max_rows: int,
) -> dict[str, int | str]:
    quoted_table = _quote_identifier(table.name)
    row_count = connection.execute(f"SELECT COUNT(*) FROM {quoted_table}").fetchone()[0]
    if not isinstance(row_count, int):
        raise ReconciliationError(f"table {table.name!r} returned invalid row count")
    if row_count > max_rows:
        raise ReconciliationError(
            f"table {table.name!r} exceeds row cap {max_rows}: {row_count} rows"
        )

    column_names = [column.name for column in table.columns]
    selected_columns = ", ".join(_quote_identifier(name) for name in column_names)
    query = f"SELECT {selected_columns} FROM {quoted_table}"
    sort_connection.execute('DELETE FROM "reconciliation_rows"')
    for row in connection.execute(query):
        sort_connection.execute(
            'INSERT INTO "reconciliation_rows" ("sort_key", "row_data") VALUES (?, ?)',
            (_serialise_sort_key(row, table), _serialise_row(row)),
        )
    sort_connection.commit()

    checksum = hashlib.sha256()
    for (row_data,) in sort_connection.execute(
        'SELECT "row_data" FROM "reconciliation_rows" ORDER BY "sort_key" ASC, "row_data" ASC'
    ):
        if not isinstance(row_data, bytes):
            raise ReconciliationError(f"table {table.name!r} returned invalid row data")
        checksum.update(row_data)
    sort_connection.execute('DELETE FROM "reconciliation_rows"')
    sort_connection.commit()
    return {"row_count": row_count, "sha256": checksum.hexdigest()}


def _foreign_keys_for_table(
    connection: sqlite3.Connection,
    table: TableInfo,
    tables: dict[str, TableInfo],
) -> list[ForeignKeyInfo]:
    rows = connection.execute(
        f"PRAGMA foreign_key_list({_quote_identifier(table.name)})"
    ).fetchall()
    grouped: dict[int, list[tuple[int, str, str | None, str]]] = {}
    for row in rows:
        if len(row) < 5:
            raise ReconciliationError(
                f"table {table.name!r} has invalid foreign-key metadata"
            )
        foreign_key_id, sequence, parent_table, child_column, parent_column = row[:5]
        if (
            not all(isinstance(value, int) for value in (foreign_key_id, sequence))
            or not isinstance(parent_table, str)
            or not isinstance(child_column, str)
        ):
            raise ReconciliationError(
                f"table {table.name!r} has invalid foreign-key metadata"
            )
        if parent_column is not None and not isinstance(parent_column, str):
            raise ReconciliationError(
                f"table {table.name!r} has invalid foreign-key metadata"
            )
        grouped.setdefault(foreign_key_id, []).append(
            (sequence, child_column, parent_column, parent_table)
        )

    foreign_keys: list[ForeignKeyInfo] = []
    table_columns = [column.name for column in table.columns]
    for foreign_key_id, entries in sorted(grouped.items()):
        entries.sort(key=lambda entry: entry[0])
        if [entry[0] for entry in entries] != list(range(len(entries))):
            raise ReconciliationError(
                f"table {table.name!r} has invalid foreign-key sequence"
            )
        parent_table = _resolve_identifier(entries[0][3], tuple(tables), "parent table")
        if any(
            _resolve_identifier(entry[3], tuple(tables), "parent table") != parent_table
            for entry in entries
        ):
            raise ReconciliationError(
                f"table {table.name!r} has mixed foreign-key targets"
            )
        child_columns = tuple(
            _resolve_identifier(entry[1], table_columns, "child foreign-key column")
            for entry in entries
        )

        declared_parent_columns = tuple(entry[2] for entry in entries)
        if all(column is None for column in declared_parent_columns):
            parent_columns = tables[parent_table].primary_key_columns
            if len(parent_columns) != len(entries):
                raise ReconciliationError(
                    f"foreign key {table.name!r} has no usable parent primary key"
                )
        elif any(column is None for column in declared_parent_columns):
            raise ReconciliationError(
                f"foreign key {table.name!r} has partial parent columns"
            )
        else:
            parent_column_names = [
                column.name for column in tables[parent_table].columns
            ]
            parent_columns = tuple(
                _resolve_identifier(
                    column, parent_column_names, "parent foreign-key column"
                )
                for column in declared_parent_columns
                if column is not None
            )

        foreign_keys.append(
            ForeignKeyInfo(
                table=table.name,
                foreign_key_id=foreign_key_id,
                columns=child_columns,
                parent_table=parent_table,
                parent_columns=parent_columns,
            )
        )
    return foreign_keys


def _validate_foreign_key_keys(
    connection: sqlite3.Connection,
    table: TableInfo,
    foreign_keys: Sequence[ForeignKeyInfo],
) -> None:
    if not foreign_keys:
        return
    try:
        connection.execute(
            f"PRAGMA foreign_key_check({_quote_identifier(table.name)})"
        ).fetchone()
    except sqlite3.Error as exc:
        raise ReconciliationError(
            f"table {table.name!r} does not reference valid parent keys"
        ) from exc


def _orphan_count(connection: sqlite3.Connection, foreign_key: ForeignKeyInfo) -> int:
    child_alias = _quote_identifier("child_rows")
    parent_alias = _quote_identifier("parent_rows")
    child_table = _quote_identifier(foreign_key.table)
    parent_table = _quote_identifier(foreign_key.parent_table)
    non_null = " AND ".join(
        f"{child_alias}.{_quote_identifier(column)} IS NOT NULL"
        for column in foreign_key.columns
    )
    matches = " AND ".join(
        f"{parent_alias}.{_quote_identifier(parent_column)} = "
        f"{child_alias}.{_quote_identifier(child_column)}"
        for child_column, parent_column in zip(
            foreign_key.columns, foreign_key.parent_columns, strict=True
        )
    )
    query = (
        f"SELECT COUNT(*) FROM {child_table} AS {child_alias} "
        f"WHERE {non_null} AND NOT EXISTS ("
        f"SELECT 1 FROM {parent_table} AS {parent_alias} WHERE {matches})"
    )
    count = connection.execute(query).fetchone()[0]
    if not isinstance(count, int):
        raise ReconciliationError(
            f"foreign key {foreign_key.table!r} returned invalid orphan count"
        )
    return count


def _migration_revisions(
    connection: sqlite3.Connection, tables: dict[str, TableInfo]
) -> list[str]:
    version_table = next(
        (
            name
            for name in tables
            if _sqlite_identifier_key(name) == _sqlite_identifier_key("alembic_version")
        ),
        None,
    )
    if version_table is None:
        return []
    version_column = _resolve_identifier(
        "version_num",
        [column.name for column in tables[version_table].columns],
        "alembic_version column",
    )
    cursor = connection.execute(
        f"SELECT {_quote_identifier(version_column)} FROM {_quote_identifier(version_table)}"
    )
    revisions: list[str] = []
    for (revision,) in cursor:
        if not isinstance(revision, str):
            raise ReconciliationError("alembic_version contains a non-text revision")
        revisions.append(revision)
    return sorted(revisions)


def _build_report(path: Path, max_rows: int) -> dict[str, Any]:
    connection = _connect_read_only(path)
    try:
        try:
            tables = _load_table_info(connection)
            with tempfile.TemporaryDirectory(
                prefix="reconcile-sqlite-"
            ) as temporary_directory:
                sort_connection = sqlite3.connect(
                    str(Path(temporary_directory) / "rows.sqlite")
                )
                try:
                    sort_connection.execute(
                        'CREATE TABLE "reconciliation_rows" '
                        '("sort_key" BLOB NOT NULL, "row_data" BLOB NOT NULL)'
                    )
                    table_reports = {
                        name: _table_report(
                            connection, sort_connection, table, max_rows
                        )
                        for name, table in tables.items()
                    }
                finally:
                    sort_connection.close()

            foreign_keys: list[ForeignKeyInfo] = []
            for table in tables.values():
                table_foreign_keys = _foreign_keys_for_table(connection, table, tables)
                _validate_foreign_key_keys(connection, table, table_foreign_keys)
                foreign_keys.extend(table_foreign_keys)
            orphan_reports = [
                {
                    "table": foreign_key.table,
                    "foreign_key_id": foreign_key.foreign_key_id,
                    "columns": list(foreign_key.columns),
                    "parent_table": foreign_key.parent_table,
                    "parent_columns": list(foreign_key.parent_columns),
                    "orphan_count": _orphan_count(connection, foreign_key),
                }
                for foreign_key in foreign_keys
            ]
            orphan_reports.sort(
                key=lambda report: (report["table"], report["foreign_key_id"])
            )
            return {
                "schema_version": 1,
                "profile": "sqlite",
                "max_rows": max_rows,
                "alembic_revisions": _migration_revisions(connection, tables),
                "tables": table_reports,
                "foreign_key_orphans": orphan_reports,
            }
        except (sqlite3.Error, UnicodeError) as exc:
            raise ReconciliationError(f"SQLite evidence query failed: {exc}") from exc
    finally:
        try:
            connection.rollback()
        finally:
            connection.close()


def build_report(database: Path, max_rows: int = DEFAULT_MAX_ROWS) -> dict[str, Any]:
    """Build one deterministic report without modifying the database."""
    if max_rows < 1:
        raise ReconciliationError("max_rows must be a positive integer")
    return _build_report(_validated_database_path(database), max_rows)


def _reject_output_collision(database: Path, output: Path) -> None:
    try:
        if os.path.samefile(database, output):
            raise ReconciliationError("output path must not refer to the database")
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ReconciliationError("could not inspect output path") from exc


def _write_atomic(output: Path, payload: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    file_descriptor: int | None = None
    try:
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{output.name}.", suffix=".tmp", dir=output.parent
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as handle:
            file_descriptor = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, output)
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create bounded deterministic reconciliation evidence for SQLite."
    )
    parser.add_argument(
        "--database", required=True, type=Path, help="SQLite database path"
    )
    parser.add_argument(
        "--output", type=Path, help="JSON output path; default is stdout"
    )
    parser.add_argument(
        "--max-rows",
        type=_positive_integer,
        default=DEFAULT_MAX_ROWS,
        help=f"maximum rows per table (default: {DEFAULT_MAX_ROWS})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        database_path = _validated_database_path(args.database)
        output_path = None
        if args.output is not None:
            output_path = args.output.expanduser().resolve(strict=False)
            _reject_output_collision(database_path, output_path)
        report = _build_report(database_path, args.max_rows)
        try:
            payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ReconciliationError("could not serialise JSON report") from exc
        if output_path is None:
            print(payload, end="")
        else:
            _write_atomic(output_path, payload)
    except (OSError, ReconciliationError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
