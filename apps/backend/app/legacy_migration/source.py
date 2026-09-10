"""Read-only access and validation for the legacy SQLite source."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Iterator, Mapping, Sequence

from app.legacy_migration.types import canonical_row_digest, source_identity_digest

SOURCE_TABLES = (
    "configmgmt_sotsuser",
    "configmgmt_sotsgroup",
    "configmgmt_sotsuser_groups",
    "configmgmt_sotsuser_user_permissions",
    "auth_group",
    "auth_group_permissions",
    "auth_permission",
    "django_content_type",
    "configmgmt_centre",
    "configmgmt_address",
    "configmgmt_codes",
    "sangat_person",
    "sangat_family",
    "sangat_family_member",
    "sevamgmt_sevadar",
    "sevamgmt_sevadar_languages",
    "sevamgmt_certificate",
    "sevamgmt_sevadar_certificate",
    "sevamgmt_sevadardoc",
    "sevamgmt_sevadar_document",
    "sevamgmt_event",
    "sevamgmt_seva_area_detail",
    "sevamgmt_seva",
    "sevamgmt_waitlist",
    "sevamgmt_sevadar_idcard",
    "attandancemgmt_attendance",
    "attandancemgmt_sangat_attendance",
    "sevamgmt_sevadar_availability",
    "sevamgmt_skill",
    "sevamgmt_sevadar_skills",
    "configmgmt_dataimport",
    "django_admin_log",
    "django_migrations",
    "django_session",
)

# This is the source contract, not a list inferred from the database being checked.
REQUIRED_SOURCE_COLUMNS = MappingProxyType(
    {
        "configmgmt_sotsuser": (
            "id",
            "password",
            "last_login",
            "is_superuser",
            "username",
            "first_name",
            "last_name",
            "email",
            "is_staff",
            "is_active",
            "date_joined",
            "designation",
            "centre_id",
            "must_change_password",
        ),
        "configmgmt_sotsgroup": ("group_ptr_id",),
        "configmgmt_sotsuser_groups": ("id", "sotsuser_id", "group_id"),
        "configmgmt_sotsuser_user_permissions": ("id", "sotsuser_id", "permission_id"),
        "auth_group": ("id", "name"),
        "auth_group_permissions": ("id", "group_id", "permission_id"),
        "auth_permission": ("id", "content_type_id", "codename", "name"),
        "django_content_type": ("id", "app_label", "model"),
        "configmgmt_centre": (
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "centre_id",
            "centre_name",
            "notes",
            "centre_address_id",
            "type_id",
        ),
        "configmgmt_address": (
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "address_id",
            "street_address",
            "suburb",
            "pin",
            "country_id",
            "state_id",
        ),
        "configmgmt_codes": (
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "field_name",
            "field_value",
            "sequence",
            "effective_date",
            "effective_status",
            "long_description",
            "short_description",
        ),
        "sangat_person": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "first_name",
            "middle_name",
            "last_name",
            "nick_name",
            "mobile",
            "home_phone",
            "address_id",
            "centre_id",
            "gender_id",
            "title_id",
            "comments",
            "status_id",
            "phonetree_form",
            "contact_preference",
        ),
        "sangat_family": (
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "family_id",
            "family_phonetree_form",
            "comments",
            "address_id",
        ),
        "sangat_family_member": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "family_id",
            "sangat_member_id",
        ),
        "sevamgmt_sevadar": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "image",
            "birth_year",
            "email",
            "emergency_contact_name",
            "emergency_contact_phone",
            "initiated",
            "year_initiated",
            "current_occupation",
            "previous_occupation",
            "other_languages",
            "other_skill",
            "general_comments",
            "verified",
            "last_verify_date",
            "contact_relationship_id",
            "person_id",
            "status_id",
            "induction_completed",
            "waitlisted_for_satsang_seva",
            "qr_code",
            "parent_1_name",
            "parent_1_number",
            "parent_2_name",
            "parent_2_number",
            "relevant_experience",
        ),
        "sevamgmt_sevadar_languages": ("id", "sevadar_id", "codes_id"),
        "sevamgmt_certificate": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "name",
            "requires_id",
            "requires_exp_dt",
            "add_to_seva_report",
        ),
        "sevamgmt_sevadar_certificate": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "cert_id",
            "expiry_date",
            "cert_name_id",
            "sevadar_id",
            "document",
        ),
        "sevamgmt_sevadardoc": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "doc_name",
        ),
        "sevamgmt_sevadar_document": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "doc_date",
            "sevadar_id",
            "sevadardoc_name_id",
            "document_path",
        ),
        "sevamgmt_event": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "name",
            "start_date",
            "end_date",
            "centre_id",
            "type_id",
        ),
        "sevamgmt_seva_area_detail": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "seva_sub_area",
            "category_id",
            "event_type_id",
            "seva_area_id",
            "status_id",
        ),
        "sevamgmt_seva": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "start_date",
            "end_date",
            "assigned_team_id",
            "centre_id",
            "event_id",
            "role_id",
            "sevadar_id",
            "status_id",
            "comments",
        ),
        "sevamgmt_waitlist": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "can_reach_on_time",
            "family_dependent",
            "family_arrangement",
            "caller_comments",
            "caller_attempts",
            "original_waitlist_on",
            "revised_waitlist_on",
            "available",
            "revised_waitlist_by_id",
            "sevadar_id",
            "status_id",
            "transport_id",
        ),
        "sevamgmt_sevadar_idcard": (
            "updated_by",
            "created_by",
            "id",
            "distribution_status",
            "card_number",
            "issue_date",
            "expiry_date",
            "handed_to",
            "handover_details",
            "comments",
            "created_dttm",
            "updated_dttm",
            "sevadar_id",
        ),
        "attandancemgmt_attendance": (
            "id",
            "created_by",
            "updated_by",
            "scheduled_time",
            "start_time",
            "end_time",
            "created_dttm",
            "updated_dttm",
            "seva_id",
        ),
        "attandancemgmt_sangat_attendance": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "event_date",
            "cars",
            "adults_main_hall",
            "adults_family_area",
            "children_family_area",
            "children_lwr_story_time",
            "children_life_talk",
            "event_id",
            "sangat_in_buses",
            "comments",
        ),
        "sevamgmt_sevadar_availability": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "centre_id",
            "seva_type_id",
            "sevadar_id",
            "weekday_id",
        ),
        "sevamgmt_skill": (
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "id",
            "name",
            "demand",
            "status",
            "type_id",
        ),
        "sevamgmt_sevadar_skills": ("id", "sevadar_id", "skill_id"),
        "configmgmt_dataimport": (
            "id",
            "created_by",
            "created_dttm",
            "updated_by",
            "updated_dttm",
            "input_file",
            "import_date",
            "total_rows",
            "row_created",
            "row_errors",
            "import_type_id",
            "error_log",
            "info_log",
        ),
        "django_admin_log": (
            "id",
            "action_time",
            "object_id",
            "object_repr",
            "change_message",
            "content_type_id",
            "user_id",
            "action_flag",
        ),
        "django_migrations": ("id", "app", "name", "applied"),
        "django_session": ("session_key", "session_data", "expire_date"),
    }
)


class SourceError(ValueError):
    """Raised when a source cannot be safely used for migration."""


@dataclass(frozen=True, slots=True)
class SourceConfig:
    """Limits and the immutable source contract."""

    max_source_size_bytes: int = 1_073_741_824
    batch_size: int = 256
    hash_chunk_size: int = 1_048_576
    max_family_members: int = 10_000
    required_tables: tuple[str, ...] = SOURCE_TABLES
    required_columns: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: REQUIRED_SOURCE_COLUMNS
    )

    def __post_init__(self) -> None:
        if (
            self.max_source_size_bytes < 1
            or self.batch_size < 1
            or self.hash_chunk_size < 1
            or self.max_family_members < 1
        ):
            raise ValueError(
                "source size, batch size, hash chunk and family member limits must be positive"
            )
        object.__setattr__(self, "required_tables", tuple(self.required_tables))
        object.__setattr__(self, "required_columns", MappingProxyType(dict(self.required_columns)))

    @property
    def max_source_size(self) -> int:
        return self.max_source_size_bytes


@dataclass(frozen=True, slots=True)
class SourceStat:
    size: int
    mtime_ns: int
    inode: int
    device: int
    ctime_ns: int = 0


@dataclass(frozen=True, slots=True)
class ColumnManifest:
    name: str
    declared_type: str
    not_null: bool
    default: str | None
    primary_key_order: int


@dataclass(frozen=True, slots=True)
class IndexManifest:
    name: str
    unique: bool
    origin: str
    partial: bool
    columns: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TableManifest:
    name: str
    columns: tuple[ColumnManifest, ...]
    indexes: tuple[IndexManifest, ...]
    primary_key: tuple[str, ...]
    row_count: int
    row_digests: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RowManifest:
    table: str
    primary_key: object
    values: Mapping[str, object]
    digest: str


@dataclass(frozen=True, slots=True)
class SourceManifest:
    source_path: Path
    source_sha256: str
    schema_signature: str
    tables: tuple[TableManifest, ...]
    ordered_row_digests: tuple[str, ...]
    source_identity_digest: str


def _quoted(identifier: str) -> str:
    if not identifier or "\x00" in identifier or '"' in identifier:
        raise SourceError(f"invalid SQLite identifier: {identifier!r}")
    return '"' + identifier + '"'


def _stat_value(stat_result: os.stat_result) -> SourceStat:
    return SourceStat(
        stat_result.st_size,
        stat_result.st_mtime_ns,
        stat_result.st_ino,
        stat_result.st_dev,
        stat_result.st_ctime_ns,
    )


def _source_stat(path: Path) -> SourceStat:
    try:
        stat_result = os.stat(path, follow_symlinks=False)
    except OSError as error:
        raise SourceError(f"cannot stat source database: {path}") from error
    if not stat.S_ISREG(stat_result.st_mode):
        raise SourceError("source database must be a regular, non-symlink file")
    return _stat_value(stat_result)


def _reject_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{path}{suffix}")
        if sidecar.exists() or sidecar.is_symlink():
            raise SourceError(
                f"SQLite sidecar exists: {sidecar.name}; create a consistent backup snapshot first"
            )


class _PinnedSource:
    __slots__ = ("descriptor", "path", "before", "config")

    def __init__(
        self, descriptor: int, path: Path, before: SourceStat, config: SourceConfig
    ) -> None:
        self.descriptor = descriptor
        self.path = path
        self.before = before
        self.config = config

    @classmethod
    def open(cls, path: Path, config: SourceConfig) -> _PinnedSource:
        _reject_sidecars(path)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor: int | None = None
        try:
            descriptor = os.open(path, flags)
            descriptor_stat = os.fstat(descriptor)
            path_stat = os.stat(path, follow_symlinks=False)
        except OSError as error:
            if descriptor is not None:
                os.close(descriptor)
            raise SourceError(f"cannot open source database: {path}") from error
        checked = _stat_value(descriptor_stat)
        if not stat.S_ISREG(descriptor_stat.st_mode) or checked != _stat_value(path_stat):
            os.close(descriptor)
            raise SourceError("source database changed while it was being opened")
        if checked.size > config.max_source_size_bytes:
            os.close(descriptor)
            raise SourceError(
                "source database exceeds maximum size "
                f"({checked.size} > {config.max_source_size_bytes})"
            )
        return cls(descriptor, path, checked, config)

    def digest(self) -> str:
        digest = hashlib.sha256()
        offset = 0
        try:
            while offset < self.before.size:
                chunk = os.pread(
                    self.descriptor,
                    min(self.config.hash_chunk_size, self.before.size - offset),
                    offset,
                )
                if not chunk:
                    raise SourceError("source database ended while it was being hashed")
                digest.update(chunk)
                offset += len(chunk)
        except OSError as error:
            raise SourceError(f"cannot read source database: {self.path}") from error
        self.recheck()
        return digest.hexdigest()

    def recheck(self) -> None:
        current = _stat_value(os.fstat(self.descriptor))
        path_current = _source_stat(self.path)
        if current != self.before or path_current != self.before:
            raise SourceError("source database changed while it was being read")
        _reject_sidecars(self.path)

    def close(self) -> None:
        os.close(self.descriptor)


def source_file_sha256(path: Path, *, config: SourceConfig | None = None) -> str:
    """Hash the source file and reject changes during the bounded read."""
    config = config or SourceConfig()
    pinned = _PinnedSource.open(Path(path), config)
    try:
        return pinned.digest()
    finally:
        pinned.close()


def _descriptor_uri(descriptor: int) -> str:
    return f"file:/dev/fd/{descriptor}?mode=ro&immutable=1"


@contextmanager
def _open_pinned_connection(pinned: _PinnedSource) -> Iterator[sqlite3.Connection]:
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(_descriptor_uri(pinned.descriptor), uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        if connection.execute("PRAGMA query_only").fetchone()[0] != 1:
            raise SourceError("SQLite query_only protection was not enabled")
        yield connection
    except sqlite3.Error as error:
        raise SourceError(f"cannot open immutable source database: {pinned.path}") from error
    finally:
        if connection is not None:
            connection.close()


@contextmanager
def open_source(path: Path, *, config: SourceConfig | None = None) -> Iterator[sqlite3.Connection]:
    """Open a source with SQLite's immutable and query-only protections."""
    config = config or SourceConfig()
    pinned = _PinnedSource.open(Path(path), config)
    try:
        with _open_pinned_connection(pinned) as connection:
            yield connection
    finally:
        try:
            pinned.recheck()
        finally:
            pinned.close()


def _validate_integrity(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if integrity is None or integrity[0] != "ok":
        raise SourceError(
            f"SQLite integrity check failed: {integrity[0] if integrity else 'no result'}"
        )
    foreign_key_cursor = connection.execute("PRAGMA foreign_key_check")
    if foreign_key_cursor.fetchmany(1):
        raise SourceError("SQLite foreign-key check failed (at least one violation)")


def _validate_contract(connection: sqlite3.Connection, config: SourceConfig) -> None:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    actual = {str(row[0]) for row in rows}
    expected = set(config.required_tables)
    missing = sorted(expected - actual)
    if missing:
        raise SourceError(f"source table contract mismatch; missing={missing}")
    for table in config.required_tables:
        columns = tuple(
            str(row[1]) for row in connection.execute(f"PRAGMA table_info({_quoted(table)})")
        )
        required = tuple(config.required_columns.get(table, ()))
        if columns != required:
            missing = sorted(set(required) - set(columns))
            extra = sorted(set(columns) - set(required))
            raise SourceError(
                f"source table {table!r} column contract mismatch; missing={missing}, extra={extra}"
            )


def validate_source(path: Path, *, config: SourceConfig | None = None) -> str:
    """Validate a source and return its stable schema signature."""
    config = config or SourceConfig()
    path = Path(path)
    pinned = _PinnedSource.open(path, config)
    try:
        initial_digest = pinned.digest()
        with _open_pinned_connection(pinned) as connection:
            _validate_integrity(connection)
            _validate_contract(connection, config)
            signature = schema_signature(connection, config=config)
        pinned.recheck()
        if pinned.digest() != initial_digest:
            raise SourceError("source database changed while it was being validated")
        return signature
    finally:
        pinned.close()


def _index_manifest(connection: sqlite3.Connection, table: str) -> tuple[IndexManifest, ...]:
    indexes: list[IndexManifest] = []
    for row in connection.execute(f"PRAGMA index_list({_quoted(table)})").fetchall():
        name = str(row[1])
        columns = tuple(
            str(item[2])
            for item in connection.execute(f"PRAGMA index_info({_quoted(name)})").fetchall()
        )
        indexes.append(IndexManifest(name, bool(row[2]), str(row[3]), bool(row[4]), columns))
    return tuple(sorted(indexes, key=lambda item: item.name))


def table_manifest(
    connection: sqlite3.Connection, table: str, *, row_digests: Sequence[str] = ()
) -> TableManifest:
    """Build deterministic metadata for one source table."""
    rows = connection.execute(f"PRAGMA table_info({_quoted(table)})").fetchall()
    if not rows:
        raise SourceError(f"source table does not exist: {table}")
    columns = tuple(
        ColumnManifest(str(row[1]), str(row[2]), bool(row[3]), row[4], int(row[5])) for row in rows
    )
    primary_key = tuple(
        item.name
        for item in sorted(columns, key=lambda item: item.primary_key_order)
        if item.primary_key_order
    )
    return TableManifest(
        table,
        columns,
        _index_manifest(connection, table),
        primary_key,
        len(row_digests),
        tuple(row_digests),
    )


def schema_manifest(
    connection: sqlite3.Connection, *, config: SourceConfig | None = None
) -> tuple[TableManifest, ...]:
    """Return sorted table, column and index metadata."""
    config = config or SourceConfig()
    _validate_contract(connection, config)
    return tuple(table_manifest(connection, table) for table in sorted(config.required_tables))


def schema_signature(connection: sqlite3.Connection, *, config: SourceConfig | None = None) -> str:
    """Hash the sorted schema manifest and source DDL."""
    manifest = schema_manifest(connection, config=config)
    registered_tables = frozenset(config.required_tables)
    objects = [
        row
        for row in connection.execute(
            "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        if str(row[2]) in registered_tables
    ]
    payload = json.dumps(
        [
            [
                table.name,
                [
                    [
                        column.name,
                        column.declared_type,
                        column.not_null,
                        column.default,
                        column.primary_key_order,
                    ]
                    for column in table.columns
                ],
                [
                    [index.name, index.unique, index.origin, index.partial, list(index.columns)]
                    for index in table.indexes
                ],
            ]
            for table in manifest
        ]
        + [[str(row[0]), str(row[1]), str(row[2]), str(row[3])] for row in objects],
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=False,
    ).encode()
    return hashlib.sha256(b"legacy-schema-v1\0" + payload).hexdigest()


def iter_row_manifests(
    connection: sqlite3.Connection, table: TableManifest | str, *, batch_size: int = 256
) -> Iterator[RowManifest]:
    """Yield rows in primary-key order using bounded ``fetchmany`` batches."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    table_name = table.name if isinstance(table, TableManifest) else table
    metadata = table if isinstance(table, TableManifest) else table_manifest(connection, table_name)
    if not metadata.primary_key:
        raise SourceError(f"source table has no primary key: {table_name}")
    columns = tuple(column.name for column in metadata.columns)
    order = ", ".join(f"{_quoted(column)} ASC" for column in metadata.primary_key)
    query = (
        f"SELECT {', '.join(_quoted(column) for column in columns)} "
        f"FROM {_quoted(table_name)} ORDER BY {order}"
    )
    cursor = connection.execute(query)
    while batch := cursor.fetchmany(batch_size):
        for row in batch:
            primary_key = row[metadata.primary_key[0]]
            values = MappingProxyType({column: row[column] for column in columns})
            yield RowManifest(
                table_name,
                primary_key,
                values,
                canonical_row_digest(table_name, primary_key, values),
            )


def build_source_manifest(
    path: Path, *, config: SourceConfig | None = None, media_manifest_digest: str = ""
) -> SourceManifest:
    """Validate and build the physical and semantic source manifest."""
    config = config or SourceConfig()
    path = Path(path)
    pinned = _PinnedSource.open(path, config)
    try:
        source_sha256 = pinned.digest()
        with _open_pinned_connection(pinned) as connection:
            _validate_integrity(connection)
            _validate_contract(connection, config)
            schema = schema_signature(connection, config=config)
            tables: list[TableManifest] = []
            ordered: list[str] = []
            for table_name in sorted(config.required_tables):
                digests = tuple(
                    row.digest
                    for row in iter_row_manifests(
                        connection, table_name, batch_size=config.batch_size
                    )
                )
                ordered.extend(digests)
                tables.append(table_manifest(connection, table_name, row_digests=digests))
        pinned.recheck()
        final_sha256 = pinned.digest()
        if final_sha256 != source_sha256:
            raise SourceError("source database changed while its manifest was being built")
        identity = source_identity_digest(schema, ordered, media_manifest_digest)
        return SourceManifest(path, final_sha256, schema, tuple(tables), tuple(ordered), identity)
    finally:
        pinned.close()


__all__ = [
    "SOURCE_TABLES",
    "REQUIRED_SOURCE_COLUMNS",
    "SourceError",
    "SourceConfig",
    "SourceStat",
    "ColumnManifest",
    "IndexManifest",
    "TableManifest",
    "RowManifest",
    "SourceManifest",
    "open_source",
    "source_file_sha256",
    "validate_source",
    "table_manifest",
    "schema_manifest",
    "schema_signature",
    "iter_row_manifests",
    "build_source_manifest",
]
