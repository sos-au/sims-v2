"""Versioned legacy mappings, closed role policy and reviewed decisions."""
from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.legacy_migration.source import REQUIRED_SOURCE_COLUMNS, SOURCE_TABLES
from app.legacy_migration.types import MigrationIssue, SourceRef, source_identity_digest
from app.models.role_enum import PERMISSIONS, ROLE_PERMISSIONS, Role


class MappingError(ValueError):
    """Raised when a reviewed mapping or decision contract is unsafe."""


@dataclass(frozen=True, slots=True)
class CodeMapping:
    source_field: str
    source_value: str
    target_value: str


@dataclass(frozen=True, slots=True)
class TableMapping:
    source_table: str
    target_table: str
    primary_key: str | None
    stable_order: tuple[str, ...]

    @property
    def join_order(self) -> tuple[str, ...]:
        return self.stable_order


@dataclass(frozen=True, slots=True)
class FieldMapping:
    source_column: str
    action: str
    target_column: str | None = None
    transform: str | None = None


@dataclass(frozen=True, slots=True)
class RoleMapping:
    source_group: str
    role: str
    scope: str
    permissions: tuple[str, ...]

@dataclass(frozen=True, slots=True)
class RoleAssignment:
    role: str | None
    scope: str | None
    permissions: tuple[str, ...]
    active: bool
    blocked_reason: str | None = None
    transformed_relationships: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    schema_signature: str
    media_manifest_digest: str
    ordered_row_digests: tuple[str, ...]

    @property
    def digest(self) -> str:
        return source_identity_digest(self.schema_signature, self.ordered_row_digests, self.media_manifest_digest)

    @property
    def source_identity_digest(self) -> str:
        return self.digest


@dataclass(frozen=True, slots=True)
class MappingBundle:
    root: Path
    tables: Mapping[str, TableMapping]
    fields: Mapping[str, Mapping[str, FieldMapping]]
    codes: Mapping[tuple[str, str], CodeMapping]
    roles: Mapping[str, RoleMapping]
    decisions_schema: Mapping[str, Any]

    @classmethod
    def load(cls, root: Path | None = None, *, source_connection: Any | None = None) -> MappingBundle:
        return load_mapping_bundle(root, source_connection=source_connection)

    @property
    def table_names(self) -> tuple[str, ...]:
        return tuple(self.tables)

    @property
    def field_contract(self) -> Mapping[str, Mapping[str, FieldMapping]]:
        return self.fields

    def copy_to(self, run_root: Path) -> Path:
        destination = Path(run_root) / "mapping-bundle"
        destination.mkdir(parents=True, exist_ok=False)
        for name in ("tables.v1.json", "fields.v1.json", "codes.v1.json", "roles.v1.json", "decisions.schema.json"):
            shutil.copyfile(self.root / name, destination / name)
            os.chmod(destination / name, 0o400)
        os.chmod(destination, 0o500)
        return destination

    def code(self, source_field: str, source_value: str) -> str:
        try:
            return self.codes[(source_field, source_value)].target_value
        except KeyError as error:
            raise MappingError(f"unknown source code: {source_field}={source_value}") from error

    def role(self, source_group: str) -> RoleMapping:
        try:
            return self.roles[source_group]
        except KeyError as error:
            raise MappingError(f"unknown source group: {source_group}") from error


_ALLOWED_ACTIONS = frozenset({"migrate", "transform", "archive", "security_retire"})
_ALLOWED_RESOLUTIONS = frozenset({"MIGRATE", "REVIEW", "SKIP", "RETAIN", "DEACTIVATE", "ARCHIVE"})
_ALLOWED_TARGET_TABLES = frozenset({
    "user", "group", "user_group", "user_permission", "group_permission", "permission", "content_type",
    "centre", "address", "code", "person", "family", "family_member", "sevadar", "sevadar_language",
    "certificate", "sevadar_certificate", "document_type", "sevadar_document", "event", "seva_area_detail",
    "seva", "waitlist", "id_card", "attendance", "sangat_attendance", "sevadar_availability", "skill",
    "sevadar_skill", "data_import", "admin_log", "migration_record", "session",
})
_ALLOWED_TARGET_CODES = frozenset({
    "FEMALE", "MS", "ACTIVE", "CLOSED", "INACTIVE", "ON_BREAK", "DRAFT", "BLOCKED", "REGULAR", "SYNTHETIC",
    "KITCHEN", "SEVADAR", "CAR", "HINDI", "WAITING",
})


def _load_json(path: Path) -> Any:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise MappingError(f"duplicate JSON field {key!r} in {path.name}")
            result[key] = value
        return result

    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicates)
    except (OSError, json.JSONDecodeError) as error:
        raise MappingError(f"invalid mapping JSON: {path.name}") from error


def _object(value: Any, allowed: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MappingError(f"{label} must be an object")
    unknown = set(value) - allowed
    if unknown:
        raise MappingError(f"unknown fields in {label}: {sorted(unknown)}")
    return value


def _array(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise MappingError(f"{label} must be an array")
    return value


def _load_tables(root: Path) -> dict[str, TableMapping]:
    document = _object(_load_json(root / "tables.v1.json"), {"version", "tables"}, "tables document")
    if document.get("version") != "v1":
        raise MappingError("unsupported tables mapping version")
    tables: dict[str, TableMapping] = {}
    for index, raw in enumerate(_array(document["tables"], "tables")):
        item = _object(raw, {"source_table", "target_table", "primary_key", "stable_order"}, f"table {index}")
        source = item.get("source_table")
        target = item.get("target_table")
        order = item.get("stable_order")
        if not isinstance(source, str) or source in tables:
            raise MappingError(f"duplicate source table: {source!r}")
        if source not in SOURCE_TABLES:
            raise MappingError(f"unknown source table: {source}")
        if not isinstance(target, str) or target not in _ALLOWED_TARGET_TABLES:
            raise MappingError(f"unknown target table enum: {target!r}")
        if not (item.get("primary_key") is None or isinstance(item.get("primary_key"), str)):
            raise MappingError(f"invalid primary key for {source}")
        if not isinstance(order, list) or not order or any(not isinstance(column, str) for column in order) or len(set(order)) != len(order):
            raise MappingError(f"invalid stable ordering for {source}")
        tables[source] = TableMapping(source, target, item.get("primary_key"), tuple(order))
    if tuple(tables) != SOURCE_TABLES:
        missing = sorted(set(SOURCE_TABLES) - set(tables))
        extra = sorted(set(tables) - set(SOURCE_TABLES))
        raise MappingError(f"table registry must cover exact source tables; missing={missing}, extra={extra}")
    return tables


def _load_fields(root: Path, tables: Mapping[str, TableMapping]) -> dict[str, dict[str, FieldMapping]]:
    document = _object(_load_json(root / "fields.v1.json"), {"version", "fields"}, "fields document")
    if document.get("version") != "v1":
        raise MappingError("unsupported fields mapping version")
    result: dict[str, dict[str, FieldMapping]] = {}
    for index, raw in enumerate(_array(document["fields"], "fields")):
        item = _object(raw, {"source_table", "columns"}, f"field table {index}")
        source = item.get("source_table")
        if not isinstance(source, str) or source not in tables:
            raise MappingError(f"unknown source table in fields: {source!r}")
        if source in result:
            raise MappingError(f"duplicate field table: {source}")
        columns: dict[str, FieldMapping] = {}
        for column_index, raw_column in enumerate(_array(item.get("columns"), f"columns for {source}")):
            column = _object(raw_column, {"source_column", "action", "target_column", "transform"}, f"field {source}[{column_index}]")
            name = column.get("source_column")
            action = column.get("action")
            if not isinstance(name, str) or name in columns:
                raise MappingError(f"duplicate source column in {source}: {name!r}")
            if name not in REQUIRED_SOURCE_COLUMNS[source]:
                raise MappingError(f"unknown source column in {source}: {name}")
            if action not in _ALLOWED_ACTIONS:
                raise MappingError(f"unknown field action for {source}.{name}: {action!r}")
            target = column.get("target_column")
            if action in {"migrate", "transform"} and not isinstance(target, str):
                raise MappingError(f"missing target column handler for {source}.{name}")
            if action in {"archive", "security_retire"} and target is not None:
                raise MappingError(f"retired field cannot have target handler: {source}.{name}")
            columns[name] = FieldMapping(name, action, target, column.get("transform"))
        expected = set(REQUIRED_SOURCE_COLUMNS[source])
        if set(columns) != expected:
            raise MappingError(f"field contract incomplete for {source}; missing={sorted(expected - set(columns))}")
        result[source] = columns
    if set(result) != set(tables):
        raise MappingError("field contract missing table handlers")
    return result


def _load_codes(root: Path) -> dict[tuple[str, str], CodeMapping]:
    document = _object(_load_json(root / "codes.v1.json"), {"version", "codes"}, "codes document")
    if document.get("version") != "v1":
        raise MappingError("unsupported codes mapping version")
    result: dict[tuple[str, str], CodeMapping] = {}
    for index, raw in enumerate(_array(document["codes"], "codes")):
        item = _object(raw, {"source_field", "source_value", "target_value"}, f"code {index}")
        key = (item.get("source_field"), item.get("source_value"))
        if not all(isinstance(value, str) for value in key) or key in result:
            raise MappingError(f"duplicate source code value: {key!r}")
        target = item.get("target_value")
        if not isinstance(target, str) or target not in _ALLOWED_TARGET_CODES:
            raise MappingError(f"unknown target code enum: {target!r}")
        result[key] = CodeMapping(key[0], key[1], target)
    return result


def _load_roles(root: Path) -> dict[str, RoleMapping]:
    document = _object(_load_json(root / "roles.v1.json"), {"version", "roles", "superuser"}, "roles document")
    if document.get("version") != "v1":
        raise MappingError("unsupported roles mapping version")
    result: dict[str, RoleMapping] = {}
    for index, raw in enumerate(_array(document["roles"], "roles")):
        item = _object(raw, {"source_group", "role", "scope", "permissions"}, f"role {index}")
        group = item.get("source_group")
        role = item.get("role")
        permissions = item.get("permissions")
        if not isinstance(group, str) or group in result:
            raise MappingError(f"duplicate source group: {group!r}")
        if role not in {member.value for member in Role} | {"CUSTOM"}:
            raise MappingError(f"unknown target role enum: {role!r}")
        if item.get("scope") not in {"centre", "national"}:
            raise MappingError(f"unknown role scope: {item.get('scope')!r}")
        if not isinstance(permissions, list) or any(not isinstance(permission, str) for permission in permissions) or len(set(permissions)) != len(permissions):
            raise MappingError(f"invalid permissions for source group: {group}")
        unknown = set(permissions) - set(PERMISSIONS)
        if unknown:
            raise MappingError(f"permission absent from catalogue: {sorted(unknown)}")
        if role in {member.value for member in Role} and not permissions:
            permissions = sorted(ROLE_PERMISSIONS[Role(role)])
        result[group] = RoleMapping(group, role, item["scope"], tuple(permissions))
    superuser = _object(document["superuser"], {"role", "scope", "permissions"}, "superuser role")
    if superuser.get("role") != Role.NATIONAL_ADMIN.value or superuser.get("scope") != "national" or superuser.get("permissions") != "ALL":
        raise MappingError("invalid superuser precedence mapping")
    return result


def load_mapping_bundle(root: Path | None = None, *, source_connection: Any | None = None) -> MappingBundle:
    root = Path(root) if root is not None else Path(__file__).with_name("mappings")
    tables = _load_tables(root)
    fields = _load_fields(root, tables)
    codes = _load_codes(root)
    roles = _load_roles(root)
    schema = _load_json(root / "decisions.schema.json")
    _object(schema, {"$schema", "title", "type", "items"}, "decisions schema")
    if schema.get("type") != "array":
        raise MappingError("decisions schema must describe an array")
    items = _object(schema.get("items"), {"type", "additionalProperties", "required", "properties"}, "decision item schema")
    if items.get("type") != "object" or items.get("additionalProperties") is not False:
        raise MappingError("decisions schema must reject unknown fields")
    properties = items.get("properties")
    required = items.get("required")
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise MappingError("decisions schema must declare properties and required fields")
    expected_properties = {"issue_id", "resolution", "source_identity_digest", "source_table", "source_primary_key", "source_row_hash", "dependent_row_ids", "dependent_row_hashes", "rationale"}
    if set(properties) != expected_properties or set(required) != {"issue_id", "resolution", "source_identity_digest"}:
        raise MappingError("decisions schema has incomplete field handlers")
    if source_connection is not None:
        inspect_source_columns(source_connection, fields)
    return MappingBundle(root, tables, fields, codes, roles, schema)


def inspect_source_columns(connection: Any, field_contract: Mapping[str, Mapping[str, FieldMapping]] | None = None) -> None:
    contract = field_contract or load_mapping_bundle().fields
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    actual_tables = {row[0] for row in rows}
    expected_tables = set(REQUIRED_SOURCE_COLUMNS)
    if actual_tables != expected_tables:
        raise MappingError(f"source table contract mismatch; missing={sorted(expected_tables - actual_tables)}, extra={sorted(actual_tables - expected_tables)}")
    for table, expected in REQUIRED_SOURCE_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
        if columns != set(expected) or set(contract[table]) != set(expected):
            raise MappingError(f"field contract mismatch for {table}; missing={sorted(set(expected) - columns)}, extra={sorted(columns - set(expected))}")


def source_identity_for(schema_signature: str, ordered_row_digests: Iterable[str], media_manifest_digest: str) -> SourceIdentity:
    return SourceIdentity(schema_signature, media_manifest_digest, tuple(ordered_row_digests))

def _known_issue_map(known_issues: Iterable[Any] | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(known_issues, Mapping):
        return dict(known_issues)
    result: dict[str, Any] = {}
    for issue in known_issues:
        issue_id = issue if isinstance(issue, str) else getattr(issue, "issue_id", None)
        if not isinstance(issue_id, str):
            raise MappingError("known issue entries must have issue IDs")
        result[issue_id] = issue
    return result


def validate_decisions(decisions: Iterable[Mapping[str, Any]], identity: SourceIdentity, known_issues: Iterable[Any] | Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    issues = _known_issue_map(known_issues)
    validated: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(decisions):
        if not isinstance(raw, Mapping):
            raise MappingError(f"decision {index} must be an object")
        item = dict(raw)
        allowed = {"issue_id", "resolution", "source_identity_digest", "source_table", "source_primary_key", "source_row_hash", "dependent_row_ids", "dependent_row_hashes", "rationale"}
        unknown = set(item) - allowed
        if unknown:
            raise MappingError(f"unknown decision fields at {index}: {sorted(unknown)}")
        if item.get("source_identity_digest") != identity.digest:
            raise MappingError("decision canonical source identity does not match current source")
        issue_id = item.get("issue_id")
        if issue_id not in issues:
            raise MappingError(f"unknown issue ID: {issue_id}")
        if issue_id in seen:
            raise MappingError(f"duplicate decision for issue ID: {issue_id}")
        seen.add(issue_id)
        resolution = item.get("resolution")
        if resolution not in _ALLOWED_RESOLUTIONS:
            raise MappingError(f"unknown decision resolution: {resolution!r}")
        issue = issues[issue_id]
        source = issue.source if isinstance(issue, MigrationIssue) else getattr(issue, "source", None)
        if isinstance(source, SourceRef):
            for field, expected in (("source_table", source.source_table), ("source_primary_key", source.source_primary_key), ("source_row_hash", source.source_row_hash)):
                if field in item and item[field] != expected:
                    raise MappingError(f"decision source identity mismatch for {issue_id}: {field}")
        dependent_ids = item.get("dependent_row_ids")
        dependent_hashes = item.get("dependent_row_hashes")
        if (dependent_ids is None) != (dependent_hashes is None):
            raise MappingError("dependent exceptions must list exact IDs and hashes")
        if dependent_ids is not None:
            valid_ids = isinstance(dependent_ids, list) and all(isinstance(value, (str, int)) and not isinstance(value, bool) for value in dependent_ids)
            valid_hashes = isinstance(dependent_hashes, list) and all(isinstance(value, str) and len(value) == 64 and set(value) <= set("0123456789abcdef") for value in dependent_hashes)
            if not valid_ids or not valid_hashes or not dependent_ids or len(dependent_ids) != len(dependent_hashes) or len(set(dependent_ids)) != len(dependent_ids) or len(set(dependent_hashes)) != len(dependent_hashes):
                raise MappingError("dependent exceptions must list exact IDs and hashes")
        validated.append(item)
    return tuple(validated)

def resolve_role(*, is_superuser: bool, is_active: bool, centre_id: int | str | None, groups: Iterable[str] = (), direct_permissions: Iterable[str] = ()) -> RoleAssignment:
    groups = tuple(groups)
    direct_permissions = tuple(direct_permissions)
    if is_superuser:
        transformed = tuple(
            [f"group:{group}:TRANSFORMED:superuser precedence" for group in groups]
            + [f"direct_permission:{permission}:TRANSFORMED:superuser precedence" for permission in direct_permissions]
        )
        return RoleAssignment(Role.NATIONAL_ADMIN.value, "national", tuple(PERMISSIONS), is_active, transformed_relationships=transformed)
    if not is_active:
        return RoleAssignment(None, None, (), False, "inactive user")
    if direct_permissions:
        return RoleAssignment(None, None, (), False, "direct permissions require reviewed decision")
    if len(groups) != 1:
        return RoleAssignment(None, None, (), False, "exactly one approved group is required")
    mapping = CLOSED_ROLE_POLICY.get(groups[0])
    if mapping is None:
        return RoleAssignment(None, None, (), False, "unknown group requires reviewed decision")
    if centre_id is None:
        return RoleAssignment(None, None, (), False, "centre is required for non-superuser")
    return RoleAssignment(mapping.role, "centre", mapping.permissions, True)


CLOSED_ROLE_POLICY = _load_roles(Path(__file__).with_name("mappings"))


validate_mapping_bundle = load_mapping_bundle


def copy_mapping_bundle(bundle: MappingBundle, run_root: Path) -> Path:
    return bundle.copy_to(run_root)
role_decision = resolve_role
canonical_source_identity = source_identity_for


__all__ = [
    "CLOSED_ROLE_POLICY", "CodeMapping", "FieldMapping", "MappingBundle", "MappingError", "RoleAssignment",
    "RoleMapping", "SourceIdentity", "TableMapping", "canonical_source_identity", "copy_mapping_bundle",
    "inspect_source_columns", "load_mapping_bundle", "role_decision", "resolve_role", "source_identity_for",
    "validate_decisions", "validate_mapping_bundle",
]
