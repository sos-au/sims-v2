"""Versioned legacy mappings, closed role policy and reviewed decisions."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sqlmodel import SQLModel

from app import models as _models  # noqa: F401
from app.legacy_migration.source import REQUIRED_SOURCE_COLUMNS, SOURCE_TABLES
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    SourceRef,
    source_identity_digest,
)
from app.models.role_enum import PERMISSIONS, ROLE_PERMISSIONS, Role


class MappingError(ValueError):
    """Raised when a reviewed mapping or decision contract is unsafe."""


@dataclass(frozen=True, slots=True)
class CodeMapping:
    source_field: str
    source_value: str
    target_value: str
    target_domains: tuple[str, ...] = ()
    target_values: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_values", MappingProxyType(dict(self.target_values)))


@dataclass(frozen=True, slots=True)
class TableMapping:
    source_table: str
    target_table: str | None
    action: str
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
    target_table: str | None = None


@dataclass(frozen=True, slots=True)
class RoleMapping:
    source_group: str
    role: str
    scope: str
    permissions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RelationshipDisposition:
    source_ref: SourceRef
    disposition: Disposition = Disposition.TRANSFORMED
    reason: str = "superuser precedence"

    @property
    def source_kind(self) -> str:
        return (
            "group"
            if self.source_ref.source_table == "configmgmt_sotsuser_groups"
            else "direct_permission"
        )

    @property
    def source_value(self) -> str:
        return str(self.source_ref.source_primary_key)


@dataclass(frozen=True, slots=True)
class RoleAssignment:
    role: str | None
    scope: str | None
    permissions: tuple[str, ...]
    active: bool
    blocked_reason: str | None = None
    transformed_relationships: tuple[RelationshipDisposition, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    schema_signature: str
    media_manifest_digest: str
    ordered_row_digests: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "ordered_row_digests", tuple(self.ordered_row_digests))

    @property
    def digest(self) -> str:
        return source_identity_digest(
            self.schema_signature, self.ordered_row_digests, self.media_manifest_digest
        )

    @property
    def source_identity_digest(self) -> str:
        return self.digest


def _deep_freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _deep_freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_deep_freeze(item) for item in value)
    return value


def _write_protected_file(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = -1
            stream.write(payload)
            stream.flush()
            os.fchmod(stream.fileno(), 0o400)
            os.fsync(stream.fileno())
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@dataclass(frozen=True, slots=True)
class MappingBundle:
    root: Path
    tables: Mapping[str, TableMapping]
    fields: Mapping[str, Mapping[str, FieldMapping]]
    codes: Mapping[tuple[str, str], CodeMapping]
    roles: Mapping[str, RoleMapping]
    decisions_schema: Mapping[str, Any]
    raw_files: Mapping[str, bytes]

    def __post_init__(self) -> None:
        object.__setattr__(self, "tables", MappingProxyType(dict(self.tables)))
        object.__setattr__(self, "fields", _deep_freeze(self.fields))
        object.__setattr__(self, "codes", MappingProxyType(dict(self.codes)))
        object.__setattr__(self, "roles", MappingProxyType(dict(self.roles)))
        object.__setattr__(self, "decisions_schema", _deep_freeze(self.decisions_schema))
        object.__setattr__(self, "raw_files", MappingProxyType(dict(self.raw_files)))

    @classmethod
    def load(
        cls, root: Path | None = None, *, source_connection: Any | None = None
    ) -> MappingBundle:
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
        for name in (
            "tables.v1.json",
            "fields.v1.json",
            "codes.v1.json",
            "roles.v1.json",
            "decisions.schema.json",
        ):
            try:
                payload = self.raw_files[name]
            except KeyError as error:
                raise MappingError(f"validated mapping bytes missing: {name}") from error
            _write_protected_file(destination / name, payload)
        os.chmod(destination, 0o500)
        _fsync_directory(destination)
        return destination

    def code(
        self,
        source_field: str,
        source_value: str,
        target_table: str | None = None,
        target_column: str | None = None,
    ) -> str:
        try:
            mapping = self.codes[(source_field, source_value)]
        except KeyError as error:
            raise MappingError(f"unknown source code: {source_field}={source_value}") from error
        if not isinstance(target_table, str) or not isinstance(target_column, str):
            raise MappingError("code lookup requires a destination table and column")
        domain = f"{target_table}.{target_column}"
        if domain not in mapping.target_domains:
            raise MappingError(f"code mapping has no reviewed destination domain: {domain}")
        target = mapping.target_values.get(domain)
        if target is None:
            raise MappingError(f"target code is not valid for destination: {domain}")
        if domain != "language.code" and target not in _enum_values(target_table, target_column):
            raise MappingError(f"target code is not valid for destination: {domain}")
        if domain == "language.code" and not re.fullmatch(r"[a-z][a-z0-9_-]{0,19}", target):
            raise MappingError(f"target language code is not valid: {target!r}")
        return target

    def role(self, source_group: str) -> RoleMapping:
        try:
            return self.roles[source_group]
        except KeyError as error:
            raise MappingError(f"unknown source group: {source_group}") from error


_ALLOWED_ACTIONS = frozenset({"migrate", "transform", "archive", "security_retire"})
_ALLOWED_RESOLUTIONS = frozenset({"MIGRATE", "REVIEW", "SKIP", "RETAIN", "DEACTIVATE", "ARCHIVE"})
_TARGET_TABLES = frozenset(SQLModel.metadata.tables)
_TARGET_COLUMNS = {
    table_name: frozenset(table.columns.keys())
    for table_name, table in SQLModel.metadata.tables.items()
}
_ALLOWED_TARGET_CODES = frozenset(
    value
    for table in SQLModel.metadata.tables.values()
    for column in table.columns
    if getattr(column.type, "enums", None)
    for value in column.type.enums
)
_ALLOWED_TARGET_CODES |= frozenset(value.value for value in Role)


def _enum_values(table_name: str, column_name: str) -> frozenset[str]:
    column = SQLModel.metadata.tables[table_name].columns[column_name]
    return frozenset(getattr(column.type, "enums", ()))


_CODE_TARGET_VALUES = {
    "Gender": _enum_values("sangat", "gender"),
    "Title": _enum_values("sangat", "title"),
    "Role": _enum_values("seva", "role"),
    "Transport": _enum_values("waitlist_entry", "transport_mode"),
    "Waitlist Status": _enum_values("waitlist_entry", "status"),
    "Status": _ALLOWED_TARGET_CODES,
}


_LIMITED_DATA_PERMISSIONS = (
    "centre.read",
    "sangat.read",
    "sangat.write",
    "sevadar.read",
    "sevadar.write",
    "attendance.read",
    "attendance.qr",
    "attendance.manual",
    "sangat_attendance.read",
    "sangat_attendance.write",
    "event.read",
)

_APPROVED_CUSTOM_PERMISSIONS = {
    "Data Entry": ("DATA_ENTRY", _LIMITED_DATA_PERMISSIONS),
    "Checkin": (
        "CHECKIN",
        (
            "centre.read",
            "sevadar.read",
            "attendance.read",
            "attendance.qr",
            "attendance.manual",
            "event.read",
        ),
    ),
    "Seva Desk": ("SEVA_DESK", _LIMITED_DATA_PERMISSIONS),
    "ViewOnly": (
        "VIEW_ONLY",
        (
            "centre.read",
            "sangat.read",
            "sevadar.read",
            "attendance.read",
            "sangat_attendance.read",
            "waitlist.read",
            "event.read",
            "reports.attendance.read",
            "reports.seva.read",
            "id_cards.read",
        ),
    ),
}


def _approved_role_rows() -> dict[str, tuple[str, str, tuple[str, ...]]]:
    return {
        "Admin": (
            Role.CENTRE_ADMIN.value,
            "centre",
            tuple(sorted(ROLE_PERMISSIONS[Role.CENTRE_ADMIN])),
        ),
        **{
            group: (role, "centre", permissions)
            for group, (role, permissions) in _APPROVED_CUSTOM_PERMISSIONS.items()
        },
    }


_ALLOWED_TRANSFORMS = frozenset(
    {
        "qr_token",
        "language_lookup",
        "code_lookup:Gender",
        "code_lookup:Title",
        "code_lookup:Status",
        "reviewed_user_centre_role_assignment",
        "reviewed_role_assignment",
        "reviewed_centre_role_assignment",
        "code_lookup:Transport",
        "code_lookup:Role",
        "code_lookup:Waitlist",
        "legacy_address_postcode",
        "legacy_address_country",
        "legacy_address_state",
        "legacy_contact_preference",
        "legacy_sevadar_person",
        "legacy_language_links",
        "legacy_attendance_seva_reference",
        "legacy_sangat_event_centre_reference",
        "legacy_emergency_contact",
        "legacy_datetime",
        "django_pbkdf2_to_local_credential",
        "legacy_forced_change",
    }
)
_REVIEWED_HANDLERS = {
    ("configmgmt_address", "pin"): ("legacy_address_postcode", "sangat_address", "postcode"),
    ("configmgmt_address", "country_id"): ("legacy_address_country", "sangat_address", "country"),
    ("configmgmt_address", "state_id"): ("legacy_address_state", "sangat_address", "state"),
    ("configmgmt_sotsuser", "last_login"): ("legacy_datetime", "user", "last_login_at"),
    ("configmgmt_sotsuser", "date_joined"): ("legacy_datetime", "user", "created_at"),
    ("configmgmt_sotsuser", "password"): (
        "django_pbkdf2_to_local_credential",
        "local_credential",
        "password_hash",
    ),
    ("configmgmt_sotsuser", "must_change_password"): (
        "legacy_forced_change",
        "local_credential",
        "force_change",
    ),
    ("configmgmt_sotsuser", "centre_id"): (
        "reviewed_centre_role_assignment",
        "user_centre_role",
        "centre_id",
    ),
    ("configmgmt_sotsuser_groups", "sotsuser_id"): (
        "reviewed_user_centre_role_assignment",
        "user_centre_role",
        "user_id",
    ),
    ("configmgmt_sotsuser_groups", "group_id"): (
        "reviewed_role_assignment",
        "user_centre_role",
        "role_id",
    ),
    ("sangat_person", "gender_id"): ("code_lookup:Gender", "sangat", "gender"),
    ("sangat_person", "title_id"): ("code_lookup:Title", "sangat", "title"),
    ("sangat_person", "contact_preference"): (
        "legacy_contact_preference",
        "sangat",
        "contact_preference",
    ),
    ("sangat_person", "status_id"): ("code_lookup:Status", "sangat", "status"),
    ("sevamgmt_sevadar", "created_dttm"): ("legacy_datetime", "sevadar", "created_at"),
    ("sevamgmt_sevadar", "updated_dttm"): ("legacy_datetime", "sevadar", "updated_at"),
    ("sevamgmt_sevadar", "emergency_contact_name"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "name",
    ),
    ("sevamgmt_sevadar", "emergency_contact_phone"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "phone",
    ),
    ("sevamgmt_sevadar", "contact_relationship_id"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "relationship",
    ),
    ("sevamgmt_sevadar", "parent_1_name"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "name",
    ),
    ("sevamgmt_sevadar", "person_id"): ("legacy_sevadar_person", "sevadar", "sangat_id"),
    ("sevamgmt_sevadar", "other_languages"): (
        "legacy_language_links",
        "sevadar_language",
        "language_id",
    ),
    ("sevamgmt_sevadar", "parent_1_number"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "phone",
    ),
    ("sevamgmt_sevadar", "parent_2_name"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "name",
    ),
    ("sevamgmt_sevadar", "parent_2_number"): (
        "legacy_emergency_contact",
        "emergency_contact",
        "phone",
    ),
    ("sevamgmt_sevadar", "status_id"): ("code_lookup:Status", "sevadar", "status"),
    ("sevamgmt_sevadar", "qr_code"): ("qr_token", "qr_credential", "id_qr_code"),
    ("sevamgmt_sevadar_languages", "codes_id"): (
        "language_lookup",
        "sevadar_language",
        "language_id",
    ),
    ("sevamgmt_seva", "role_id"): ("code_lookup:Role", "seva", "role"),
    ("sevamgmt_seva", "status_id"): ("code_lookup:Status", "seva", "status"),
    ("sevamgmt_waitlist", "status_id"): ("code_lookup:Waitlist", "waitlist_entry", "status"),
    ("sevamgmt_waitlist", "transport_id"): (
        "code_lookup:Transport",
        "waitlist_entry",
        "transport_mode",
    ),
    ("attandancemgmt_attendance", "created_dttm"): (
        "legacy_datetime",
        "sevadar_attendance",
        "created_at",
    ),
    ("attandancemgmt_attendance", "updated_dttm"): (
        "legacy_datetime",
        "sevadar_attendance",
        "updated_at",
    ),
    ("attandancemgmt_attendance", "seva_id"): (
        "legacy_attendance_seva_reference",
        "sevadar_attendance",
        "logical_event_key",
    ),
    ("attandancemgmt_sangat_attendance", "created_dttm"): (
        "legacy_datetime",
        "sangat_attendance",
        "created_at",
    ),
    ("attandancemgmt_sangat_attendance", "updated_dttm"): (
        "legacy_datetime",
        "sangat_attendance",
        "updated_at",
    ),
    ("attandancemgmt_sangat_attendance", "event_id"): (
        "legacy_sangat_event_centre_reference",
        "sangat_attendance",
        "centre_id",
    ),
}
_REVIEWED_CODE_KEYS = frozenset(
    {
        ("Gender", "F"),
        ("Gender", "MALE"),
        ("Gender", "FEMALE"),
        ("Title", "MR"),
        ("Title", "MRS"),
        ("Title", "MS"),
        ("Title", "OTHER"),
        ("Language", "ENG"),
        ("Language", "HIN"),
        ("Language", "PUN"),
        ("Language", "SINDHI"),
        ("Language", "GUJARATI"),
        ("Language", "GUJRATI"),
        ("Language", "MARATHI"),
        ("Language", "TAGALOG"),
        ("Language", "URDU"),
        ("Language", "GERMAN"),
        ("Language", "TAMIL"),
        ("Language", "HARYANVI"),
        ("Language", "MALAY"),
        ("Language", "MALAYSIAN"),
        ("Language", "INDONESIAN"),
        ("Language", "JAPANESE"),
        ("Language", "TELUGU"),
        ("Language", "TELEGU"),
        ("Language", "TELAGU"),
        ("Language", "NEPALI"),
        ("Language", "NEPALESE"),
        ("Language", "BENGALI"),
        ("Language", "DOGRI"),
        ("Language", "ARABIC"),
        ("Language", "SANSKRIT"),
        ("Language", "ODIYA"),
        ("Language", "MACEDONIAN"),
        ("Language", "CEBUANO"),
        ("Language", "SWAHILI"),
        ("Language", "SWAHERI"),
        ("Language", "BHOJPURI"),
        ("Language", "GREEK"),
        ("Language", "SPANISH"),
        ("Language", "LEARNING SPANISH"),
        ("Language", "FRENCH (BASIC)"),
        ("Language", "CONVERSATIONAL FRENCH"),
        ("Language", "A BIT OF SPANISH"),
        ("Language", "CAN UNDERSTAND ENGLISH"),
        ("Language", "KOREAN"),
        ("Language", "MARWADI"),
        ("Language", "FILIPINO"),
        ("Language", "ITALIAN"),
        ("Language", "ZULU"),
        ("Language", "BANGLA"),
        ("Language", "HIMACHALI"),
        ("Language", "HIMACHALI (MANDYALI)"),
        ("Language", "PAHARI (HIMACHAL)"),
        ("Language", "AFRICAN"),
        ("Language", "PHILLIPINES"),
        ("Language", "POLISH"),
        ("Language", "CHINESE"),
        ("Language", "BAHASA INDONESIA"),
        ("Language", "BHASA MALAY"),
        ("Language", "LITTLE ENGLISH"),
        ("Language", "BASIC SPANISH"),
        ("Language", "FRENCH"),
        ("Language", "GUJURATI"),
        ("Language", "HARYANWI"),
        ("Language", "HARIYANVI"),
        ("Language", "JAPANEESE"),
        ("Language", "KISWAHILI"),
        ("Language", "PAHADI"),
        ("Language", "KANGRI (HIMACHALI)"),
        ("Language", "TAGLO"),
        ("Language", "KANNADA"),
        ("Language", "RUSSIAN"),
        ("Language", "RUSSIAN (BEGINNER)"),
        ("Language", "CZECH"),
        ("Language", "SLOVAK"),
        ("Language", "DUTCH"),
        ("Language", "FINNISH"),
        ("Language", "TURKISH"),
        ("Language", "MALYALAM"),
        ("ContactRelationship", "PARENT"),
        ("ContactRelationship", "GUARDIAN"),
        ("ContactRelationship", "SPOUSE"),
        ("ContactRelationship", "SIBLING"),
        ("ContactRelationship", "CHILD"),
        ("ContactRelationship", "FAMILY"),
        ("ContactRelationship", "FRIEND"),
        ("ContactRelationship", "OTHER"),
        ("Status", "ACTIVE"),
        ("Status", "CLOSED"),
        ("Status", "INACTIV"),
        ("Status", "ONBREAK"),
        ("Status", "DRAFT"),
        ("Status", "BLOCK"),
        ("Status", "SACTIVE"),
        ("Status", "SINACTI"),
        ("Status", "ACTV"),
        ("Status", "NOTREAC"),
        ("Status", "MOVEINT"),
        ("Status", "OPTOUT"),
        ("Status", "LEFTCO"),
        ("Status", "INACTV"),
        ("Status", "CLOSD"),
        ("Status", "P2014"),
        ("Role", "SEVADAR"),
        ("Role", "HSEVADR"),
        ("Role", "2ND_INC"),
        ("Role", "3rd_INC"),
        ("Role", "RELISVDR"),
        ("Role", "ASSI"),
        ("Role", "TREA"),
        ("Role", "CONV"),
        ("Role", "SECR"),
        ("Role", "NATITRS"),
        ("Role", "CHAIR"),
        ("Role", "REPR"),
        ("Role", "SECSEV"),
        ("Role", "SECSEVB"),
        ("Role", "SECSEVA"),
        ("Transport", "CAR"),
        ("Transport", "TRAIN"),
        ("Waitlist Status", "INTRSTD"),
        ("Waitlist Status", "COMMINT"),
        ("Waitlist Status", "REDYALC"),
        ("Waitlist Status", "ALLOCTD"),
        ("Waitlist Status", "RELISTD"),
        ("Waitlist Status", "CANCLD"),
    }
)
_REVIEWED_CODE_DOMAINS = {
    ("Gender", "F"): ("sangat.gender",),
    ("Gender", "MALE"): ("sangat.gender",),
    ("Gender", "FEMALE"): ("sangat.gender",),
    ("Title", "MR"): ("sangat.title",),
    ("Title", "MRS"): ("sangat.title",),
    ("Title", "MS"): ("sangat.title",),
    ("Title", "OTHER"): ("sangat.title",),
    ("Status", "NOTREAC"): ("sangat.status",),
    ("Status", "MOVEINT"): ("sangat.status",),
    ("Status", "OPTOUT"): ("sangat.status",),
    ("Status", "LEFTCO"): ("sangat.status",),
    ("Language", "ENG"): ("language.code",),
    ("Language", "HIN"): ("language.code",),
    ("Language", "PUN"): ("language.code",),
    ("Language", "SINDHI"): ("language.code",),
    ("Language", "GUJARATI"): ("language.code",),
    ("Language", "GUJRATI"): ("language.code",),
    ("Language", "MARATHI"): ("language.code",),
    ("Language", "TAGALOG"): ("language.code",),
    ("Language", "URDU"): ("language.code",),
    ("Language", "GERMAN"): ("language.code",),
    ("Language", "TAMIL"): ("language.code",),
    ("Language", "HARYANVI"): ("language.code",),
    ("Language", "MALAY"): ("language.code",),
    ("Language", "MALAYSIAN"): ("language.code",),
    ("Language", "INDONESIAN"): ("language.code",),
    ("Language", "JAPANESE"): ("language.code",),
    ("Language", "TELUGU"): ("language.code",),
    ("Language", "TELEGU"): ("language.code",),
    ("Language", "TELAGU"): ("language.code",),
    ("Language", "NEPALI"): ("language.code",),
    ("Language", "NEPALESE"): ("language.code",),
    ("Language", "BENGALI"): ("language.code",),
    ("Language", "DOGRI"): ("language.code",),
    ("Language", "ARABIC"): ("language.code",),
    ("Language", "SANSKRIT"): ("language.code",),
    ("Language", "ODIYA"): ("language.code",),
    ("Language", "MACEDONIAN"): ("language.code",),
    ("Language", "CEBUANO"): ("language.code",),
    ("Language", "SWAHILI"): ("language.code",),
    ("Language", "SWAHERI"): ("language.code",),
    ("Language", "BHOJPURI"): ("language.code",),
    ("Language", "GREEK"): ("language.code",),
    ("Language", "SPANISH"): ("language.code",),
    ("Language", "LEARNING SPANISH"): ("language.code",),
    ("Language", "FRENCH (BASIC)"): ("language.code",),
    ("Language", "CONVERSATIONAL FRENCH"): ("language.code",),
    ("Language", "A BIT OF SPANISH"): ("language.code",),
    ("Language", "CAN UNDERSTAND ENGLISH"): ("language.code",),
    ("Language", "KOREAN"): ("language.code",),
    ("Language", "MARWADI"): ("language.code",),
    ("Language", "FILIPINO"): ("language.code",),
    ("Language", "ITALIAN"): ("language.code",),
    ("Language", "ZULU"): ("language.code",),
    ("Language", "BANGLA"): ("language.code",),
    ("Language", "HIMACHALI"): ("language.code",),
    ("Language", "HIMACHALI (MANDYALI)"): ("language.code",),
    ("Language", "PAHARI (HIMACHAL)"): ("language.code",),
    ("Language", "AFRICAN"): ("language.code",),
    ("Language", "PHILLIPINES"): ("language.code",),
    ("Language", "POLISH"): ("language.code",),
    ("Language", "CHINESE"): ("language.code",),
    ("Language", "BAHASA INDONESIA"): ("language.code",),
    ("Language", "BHASA MALAY"): ("language.code",),
    ("Language", "LITTLE ENGLISH"): ("language.code",),
    ("Language", "BASIC SPANISH"): ("language.code",),
    ("Language", "FRENCH"): ("language.code",),
    ("Language", "GUJURATI"): ("language.code",),
    ("Language", "HARYANWI"): ("language.code",),
    ("Language", "HARIYANVI"): ("language.code",),
    ("Language", "JAPANEESE"): ("language.code",),
    ("Language", "KISWAHILI"): ("language.code",),
    ("Language", "PAHADI"): ("language.code",),
    ("Language", "KANGRI (HIMACHALI)"): ("language.code",),
    ("Language", "TAGLO"): ("language.code",),
    ("Language", "KANNADA"): ("language.code",),
    ("Language", "RUSSIAN"): ("language.code",),
    ("Language", "RUSSIAN (BEGINNER)"): ("language.code",),
    ("Language", "CZECH"): ("language.code",),
    ("Language", "SLOVAK"): ("language.code",),
    ("Language", "DUTCH"): ("language.code",),
    ("Language", "FINNISH"): ("language.code",),
    ("Language", "TURKISH"): ("language.code",),
    ("Language", "MALYALAM"): ("language.code",),
    ("ContactRelationship", "PARENT"): ("emergency_contact.relationship",),
    ("ContactRelationship", "GUARDIAN"): ("emergency_contact.relationship",),
    ("ContactRelationship", "SPOUSE"): ("emergency_contact.relationship",),
    ("ContactRelationship", "SIBLING"): ("emergency_contact.relationship",),
    ("ContactRelationship", "CHILD"): ("emergency_contact.relationship",),
    ("ContactRelationship", "FAMILY"): ("emergency_contact.relationship",),
    ("ContactRelationship", "FRIEND"): ("emergency_contact.relationship",),
    ("ContactRelationship", "OTHER"): ("emergency_contact.relationship",),
    ("Status", "ACTIVE"): ("sangat.status", "seva.status", "sevadar.status"),
    ("Status", "CLOSED"): ("seva.status", "sevadar.status"),
    ("Status", "INACTIV"): ("sangat.status", "seva.status", "sevadar.status"),
    ("Status", "ONBREAK"): ("sevadar.status",),
    ("Status", "DRAFT"): ("rotation_cycle.status", "rotation_proposal.status", "sevadar.status"),
    ("Status", "BLOCK"): ("sevadar.status",),
    ("Status", "SACTIVE"): ("sangat.status", "seva.status"),
    ("Status", "SINACTI"): ("sangat.status", "seva.status"),
    ("Status", "ACTV"): ("sangat.status", "seva.status"),
    ("Status", "INACTV"): ("seva.status",),
    ("Status", "CLOSD"): ("seva.status",),
    ("Status", "P2014"): ("seva.status",),
    ("Role", "SEVADAR"): ("seva.role",),
    ("Role", "HSEVADR"): ("seva.role",),
    ("Role", "2ND_INC"): ("seva.role",),
    ("Role", "3rd_INC"): ("seva.role",),
    ("Role", "RELISVDR"): ("seva.role",),
    ("Role", "ASSI"): ("seva.role",),
    ("Role", "TREA"): ("seva.role",),
    ("Role", "CONV"): ("seva.role",),
    ("Role", "SECR"): ("seva.role",),
    ("Role", "NATITRS"): ("seva.role",),
    ("Role", "CHAIR"): ("seva.role",),
    ("Role", "REPR"): ("seva.role",),
    ("Role", "SECSEV"): ("seva.role",),
    ("Role", "SECSEVB"): ("seva.role",),
    ("Role", "SECSEVA"): ("seva.role",),
    ("Transport", "CAR"): ("waitlist_entry.transport_mode",),
    ("Transport", "TRAIN"): ("waitlist_entry.transport_mode",),
    ("Waitlist Status", "INTRSTD"): ("waitlist_entry.status",),
    ("Waitlist Status", "COMMINT"): ("waitlist_entry.status",),
    ("Waitlist Status", "REDYALC"): ("waitlist_entry.status",),
    ("Waitlist Status", "ALLOCTD"): ("waitlist_entry.status",),
    ("Waitlist Status", "RELISTD"): ("waitlist_entry.status",),
    ("Waitlist Status", "CANCLD"): ("waitlist_entry.status",),
}


def _load_json(path: Path, payload: bytes | None = None) -> Any:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise MappingError(f"duplicate JSON field {key!r} in {path.name}")
            result[key] = value
        return result

    try:
        content = (payload if payload is not None else path.read_bytes()).decode("utf-8")
        return json.loads(content, object_pairs_hook=reject_duplicates)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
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


def _load_tables(root: Path, payload: bytes | None = None) -> dict[str, TableMapping]:
    document = _object(
        _load_json(root / "tables.v1.json", payload), {"version", "tables"}, "tables document"
    )
    if document.get("version") != "v1":
        raise MappingError("unsupported tables mapping version")
    tables: dict[str, TableMapping] = {}
    for index, raw in enumerate(_array(document["tables"], "tables")):
        item = _object(
            raw,
            {"source_table", "target_table", "action", "primary_key", "stable_order"},
            f"table {index}",
        )
        source = item.get("source_table")
        target = item.get("target_table")
        action = item.get("action")
        order = item.get("stable_order")
        if not isinstance(source, str) or source in tables:
            raise MappingError(f"duplicate source table: {source!r}")
        if source not in SOURCE_TABLES:
            raise MappingError(f"unknown source table: {source}")
        if action not in _ALLOWED_ACTIONS:
            raise MappingError(f"unknown table action for {source}: {action!r}")
        if target is not None and (not isinstance(target, str) or target not in _TARGET_TABLES):
            raise MappingError(f"unknown target table enum: {target!r}")
        if target is None and action not in {"archive", "security_retire"}:
            raise MappingError(f"table action {action} requires a target: {source}")
        primary_key = item.get("primary_key")
        if not isinstance(primary_key, str) or primary_key not in REQUIRED_SOURCE_COLUMNS[source]:
            raise MappingError(f"invalid primary key for {source}")
        if (
            not isinstance(order, list)
            or not order
            or any(
                not isinstance(column, str) or column not in REQUIRED_SOURCE_COLUMNS[source]
                for column in order
            )
            or len(set(order)) != len(order)
        ):
            raise MappingError(f"invalid stable ordering for {source}")
        tables[source] = TableMapping(source, target, action, item.get("primary_key"), tuple(order))
    if tuple(tables) != SOURCE_TABLES:
        missing = sorted(set(SOURCE_TABLES) - set(tables))
        extra = sorted(set(tables) - set(SOURCE_TABLES))
        raise MappingError(
            f"table registry must cover exact source tables; missing={missing}, extra={extra}"
        )
    return tables


def _load_fields(
    root: Path,
    tables: Mapping[str, TableMapping],
    payload: bytes | None = None,
) -> dict[str, dict[str, FieldMapping]]:
    document = _object(
        _load_json(root / "fields.v1.json", payload), {"version", "fields"}, "fields document"
    )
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
        for column_index, raw_column in enumerate(
            _array(item.get("columns"), f"columns for {source}")
        ):
            column = _object(
                raw_column,
                {"source_column", "action", "target_column", "target_table", "transform"},
                f"field {source}[{column_index}]",
            )
            name = column.get("source_column")
            action = column.get("action")
            if not isinstance(name, str) or name in columns:
                raise MappingError(f"duplicate source column in {source}: {name!r}")
            if name not in REQUIRED_SOURCE_COLUMNS[source]:
                raise MappingError(f"unknown source column in {source}: {name}")
            if action not in _ALLOWED_ACTIONS:
                raise MappingError(f"unknown field action for {source}.{name}: {action!r}")
            target = column.get("target_column")
            target_table = column.get("target_table", tables[source].target_table)
            if target_table is not None and target_table not in _TARGET_TABLES:
                raise MappingError(f"unknown target table {target_table!r} for {source}.{name}")
            if action in {"migrate", "transform"}:
                if not isinstance(target, str) or target_table is None:
                    raise MappingError(f"missing target column handler for {source}.{name}")
                if target not in _TARGET_COLUMNS.get(target_table, ()):
                    raise MappingError(
                        f"unknown target column {target_table}.{target} for {source}.{name}"
                    )
            if action in {"archive", "security_retire"} and target is not None:
                raise MappingError(f"retired field cannot have target handler: {source}.{name}")
            if tables[source].action == "security_retire" and action != "security_retire":
                raise MappingError(f"security-retired table has importable field: {source}.{name}")
            transform = column.get("transform")
            if action == "transform":
                expected_handler = _REVIEWED_HANDLERS.get((source, name))
                if (
                    expected_handler is None
                    or (transform, target_table, target) != expected_handler
                ):
                    raise MappingError(f"transform handler is not reviewed for {source}.{name}")
            elif transform is not None:
                raise MappingError(
                    f"non-transform field cannot declare a transform: {source}.{name}"
                )
            if transform is not None and transform not in _ALLOWED_TRANSFORMS:
                raise MappingError(f"unknown field transform for {source}.{name}: {transform!r}")
            columns[name] = FieldMapping(name, action, target, transform, target_table)
        expected = set(REQUIRED_SOURCE_COLUMNS[source])
        if set(columns) != expected:
            raise MappingError(
                f"field contract incomplete for {source}; missing={sorted(expected - set(columns))}"
            )
        result[source] = columns
    if set(result) != set(tables):
        raise MappingError("field contract missing table handlers")
    return result


def _load_codes(root: Path, payload: bytes | None = None) -> dict[tuple[str, str], CodeMapping]:
    document = _object(
        _load_json(root / "codes.v1.json", payload), {"version", "codes"}, "codes document"
    )
    if document.get("version") != "v1":
        raise MappingError("unsupported codes mapping version")
    result: dict[tuple[str, str], CodeMapping] = {}
    for index, raw in enumerate(_array(document["codes"], "codes")):
        item = _object(raw, {"source_field", "source_value", "target_values"}, f"code {index}")
        key = (item.get("source_field"), item.get("source_value"))
        if not all(isinstance(value, str) for value in key) or key in result:
            raise MappingError(f"duplicate source code value: {key!r}")
        if key not in _REVIEWED_CODE_KEYS:
            raise MappingError(f"unknown reviewed source code: {key!r}")
        target_values = item.get("target_values")
        if (
            not isinstance(target_values, dict)
            or not target_values
            or any(
                not isinstance(domain, str) or not isinstance(target, str)
                for domain, target in target_values.items()
            )
        ):
            raise MappingError(f"invalid target code values for {key!r}")
        expected_domains = _REVIEWED_CODE_DOMAINS[key]
        if set(target_values) != set(expected_domains):
            raise MappingError(f"source code destination contract is not reviewed: {key!r}")
        for domain, target in target_values.items():
            try:
                table_name, column_name = domain.split(".", 1)
                values = _enum_values(table_name, column_name)
            except (KeyError, ValueError) as error:
                raise MappingError(f"unknown target code domain: {domain}") from error
            if domain == "language.code":
                valid = bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,19}", target))
            else:
                valid = target in values
            if not valid:
                raise MappingError(f"target code {target!r} is not valid for domain {domain}")
        domains = tuple(target_values)
        result[key] = CodeMapping(
            key[0], key[1], next(iter(target_values.values())), domains, target_values
        )
    if set(result) != _REVIEWED_CODE_KEYS:
        raise MappingError(
            "code mapping must cover exact reviewed source values; "
            f"missing={sorted(_REVIEWED_CODE_KEYS - set(result))}, "
            f"extra={sorted(set(result) - _REVIEWED_CODE_KEYS)}"
        )

    return result


def _load_roles(root: Path, payload: bytes | None = None) -> dict[str, RoleMapping]:
    document = _object(
        _load_json(root / "roles.v1.json", payload),
        {"version", "roles", "superuser"},
        "roles document",
    )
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
        if role not in {member.value for member in Role} | {
            value[0] for value in _APPROVED_CUSTOM_PERMISSIONS.values()
        }:
            raise MappingError(f"unknown target role enum: {role!r}")
        if item.get("scope") not in {"centre", "national"}:
            raise MappingError(f"unknown role scope: {item.get('scope')!r}")
        if (
            not isinstance(permissions, list)
            or any(not isinstance(permission, str) for permission in permissions)
            or len(set(permissions)) != len(permissions)
        ):
            raise MappingError(f"invalid permissions for source group: {group}")
        unknown = set(permissions) - set(PERMISSIONS)
        if unknown:
            raise MappingError(f"permission absent from catalogue: {sorted(unknown)}")
        if role in {member.value for member in Role} and not permissions:
            permissions = sorted(ROLE_PERMISSIONS[Role(role)])
        result[group] = RoleMapping(group, role, item["scope"], tuple(permissions))
    expected = _approved_role_rows()
    if set(result) != set(expected):
        raise MappingError(
            "role mapping must cover exact approved groups; "
            f"missing={sorted(set(expected) - set(result))}, "
            f"extra={sorted(set(result) - set(expected))}"
        )
    for group, (expected_role, expected_scope, expected_permissions) in expected.items():
        actual = result[group]
        if (actual.role, actual.scope, actual.permissions) != (
            expected_role,
            expected_scope,
            expected_permissions,
        ):
            raise MappingError(f"role mapping for {group} differs from approved closed policy")
    superuser = _object(document["superuser"], {"role", "scope", "permissions"}, "superuser role")
    if (
        superuser.get("role") != Role.NATIONAL_ADMIN.value
        or superuser.get("scope") != "national"
        or superuser.get("permissions") != "ALL"
    ):
        raise MappingError("invalid superuser precedence mapping")
    return result


def load_mapping_bundle(
    root: Path | None = None, *, source_connection: Any | None = None
) -> MappingBundle:
    root = Path(root) if root is not None else Path(__file__).with_name("mappings")
    names = (
        "tables.v1.json",
        "fields.v1.json",
        "codes.v1.json",
        "roles.v1.json",
        "decisions.schema.json",
    )
    try:
        raw_files = {name: (root / name).read_bytes() for name in names}
    except OSError as error:
        raise MappingError("mapping bundle could not be read") from error
    tables = _load_tables(root, raw_files["tables.v1.json"])
    fields = _load_fields(root, tables, raw_files["fields.v1.json"])
    codes = _load_codes(root, raw_files["codes.v1.json"])
    roles = _load_roles(root, raw_files["roles.v1.json"])
    schema = _load_json(root / "decisions.schema.json", raw_files["decisions.schema.json"])
    _object(schema, {"$schema", "title", "type", "items"}, "decisions schema")
    if (
        schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema"
        or schema.get("title") != "Legacy migration reviewed decisions"
    ):
        raise MappingError("decisions schema metadata differs from the reviewed contract")
    if schema.get("type") != "array":
        raise MappingError("decisions schema must describe an array")
    items = _object(
        schema.get("items"),
        {"type", "additionalProperties", "required", "properties", "allOf"},
        "decision item schema",
    )
    if items.get("type") != "object" or items.get("additionalProperties") is not False:
        raise MappingError("decisions schema must reject unknown fields")
    properties = items.get("properties")
    required = items.get("required")
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise MappingError("decisions schema must declare properties and required fields")
    expected_properties = {
        "issue_id",
        "resolution",
        "source_identity_digest",
        "source_table",
        "source_primary_key",
        "source_row_hash",
        "selected_centre_id",
        "selected_area_id",
        "approved_role",
        "dependent_row_ids",
        "dependent_row_hashes",
        "rationale",
        "corrected_end_date",
        "expires_at",
        "fold",
        "timestamp_field",
    }
    if set(properties) != expected_properties or set(required) != {
        "issue_id",
        "resolution",
        "source_identity_digest",
    }:
        raise MappingError("decisions schema has incomplete field handlers")
    if set(properties["resolution"].get("enum", ())) != set(_ALLOWED_RESOLUTIONS):
        raise MappingError("decisions schema resolution enum is not the reviewed contract")
    if set(properties["approved_role"].get("enum", ())) != {
        "CENTRE_ADMIN",
        "COORDINATOR",
        "DATA_ENTRY",
        "CHECKIN",
        "SEVA_DESK",
        "VIEW_ONLY",
    }:
        raise MappingError("decisions schema role enum is not the reviewed contract")
    expected_rules = {
        "issue_id": {"type": "string", "pattern": "^issue_[0-9a-f]{64}$"},
        "resolution": {"enum": ["MIGRATE", "REVIEW", "SKIP", "RETAIN", "DEACTIVATE", "ARCHIVE"]},
        "source_identity_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "source_table": {"type": "string"},
        "source_primary_key": {"type": ["string", "integer"]},
        "source_row_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "selected_centre_id": {"type": "string", "minLength": 1},
        "selected_area_id": {"type": "string", "minLength": 1},
        "approved_role": {
            "enum": [
                "CENTRE_ADMIN",
                "COORDINATOR",
                "DATA_ENTRY",
                "CHECKIN",
                "SEVA_DESK",
                "VIEW_ONLY",
            ]
        },
        "dependent_row_ids": {
            "type": "array",
            "items": {"type": ["string", "integer"]},
            "uniqueItems": True,
        },
        "dependent_row_hashes": {
            "type": "array",
            "items": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "uniqueItems": True,
        },
        "rationale": {"type": "string"},
        "corrected_end_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
        "expires_at": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
        "fold": {"type": "integer", "enum": [0, 1]},
        "timestamp_field": {"enum": ["scheduled_time", "start_time", "end_time"]},
    }
    if properties != expected_rules:
        raise MappingError("decisions schema property rules differ from the reviewed contract")
    if source_connection is not None:
        inspect_source_columns(source_connection, fields)
    return MappingBundle(root, tables, fields, codes, roles, schema, raw_files)


def inspect_source_columns(
    connection: Any, field_contract: Mapping[str, Mapping[str, FieldMapping]] | None = None
) -> None:
    contract = field_contract or load_mapping_bundle().fields
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    actual_tables = {row[0] for row in rows}
    expected_tables = set(REQUIRED_SOURCE_COLUMNS)
    if actual_tables != expected_tables:
        raise MappingError(
            "source table contract mismatch; "
            f"missing={sorted(expected_tables - actual_tables)}, "
            f"extra={sorted(actual_tables - expected_tables)}"
        )
    for table, expected in REQUIRED_SOURCE_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
        if columns != set(expected) or set(contract[table]) != set(expected):
            raise MappingError(
                f"field contract mismatch for {table}; "
                f"missing={sorted(set(expected) - columns)}, "
                f"extra={sorted(columns - set(expected))}"
            )


def source_identity_for(
    schema_signature: str, ordered_row_digests: Iterable[str], media_manifest_digest: str
) -> SourceIdentity:
    return SourceIdentity(schema_signature, media_manifest_digest, tuple(ordered_row_digests))


def _known_issue_map(known_issues: Iterable[Any] | Mapping[str, Any]) -> dict[str, Any]:
    entries = (
        known_issues.items()
        if isinstance(known_issues, Mapping)
        else ((None, issue) for issue in known_issues)
    )
    result: dict[str, Any] = {}
    for supplied_id, issue in entries:
        issue_id = getattr(issue, "issue_id", None)
        kind = getattr(issue, "kind", None)
        source = getattr(issue, "source", None)
        evidence = getattr(issue, "dependent_evidence", None)
        if (
            not isinstance(issue_id, str)
            or re.fullmatch(r"issue_[0-9a-f]{64}", issue_id) is None
            or not isinstance(kind, str)
            or not kind
            or not isinstance(source, SourceRef)
        ):
            raise MappingError("known issue entries require complete issue records")
        if supplied_id is not None and supplied_id != issue_id:
            raise MappingError("known issue mapping key does not match its issue record")
        if not isinstance(evidence, Mapping) or set(evidence) != {"ids", "hashes"}:
            raise MappingError("known issue entries require dependent evidence")
        ids = evidence["ids"]
        hashes = evidence["hashes"]
        if (
            not isinstance(ids, (tuple, list))
            or not isinstance(hashes, (tuple, list))
            or len(ids) != len(hashes)
            or len(set(ids)) != len(ids)
            or len(set(hashes)) != len(hashes)
        ):
            raise MappingError("known issue entries require complete dependent evidence")
        if any(
            not isinstance(value, (str, int)) or isinstance(value, bool) for value in ids
        ) or any(
            not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
            for value in hashes
        ):
            raise MappingError("known issue entries require typed dependent evidence")
        if issue_id in result:
            raise MappingError(f"duplicate known issue ID: {issue_id}")
        result[issue_id] = issue
    return result


def _validate_decision_schema(item: Mapping[str, Any], index: int) -> None:
    allowed = {
        "issue_id",
        "resolution",
        "source_identity_digest",
        "source_table",
        "source_primary_key",
        "source_row_hash",
        "selected_centre_id",
        "selected_area_id",
        "approved_role",
        "dependent_row_ids",
        "dependent_row_hashes",
        "rationale",
        "corrected_end_date",
        "expires_at",
        "fold",
        "timestamp_field",
    }
    unknown = set(item) - allowed
    if unknown:
        raise MappingError(f"unknown decision fields at {index}: {sorted(unknown)}")
    for key in ("issue_id", "resolution", "source_identity_digest"):
        if key not in item:
            raise MappingError(f"decision {index} missing required field: {key}")
    if (
        not isinstance(item["issue_id"], str)
        or re.fullmatch(r"issue_[0-9a-f]{64}", item["issue_id"]) is None
    ):
        raise MappingError(f"invalid issue_id at {index}")
    if not isinstance(item["resolution"], str) or item["resolution"] not in _ALLOWED_RESOLUTIONS:
        raise MappingError(f"invalid resolution at {index}")
    if (
        not isinstance(item["source_identity_digest"], str)
        or re.fullmatch(r"[0-9a-f]{64}", item["source_identity_digest"]) is None
    ):
        raise MappingError(f"invalid source identity digest at {index}")
    if "source_table" in item and not isinstance(item["source_table"], str):
        raise MappingError(f"invalid source table at {index}")
    if "source_primary_key" in item and (
        not isinstance(item["source_primary_key"], (str, int))
        or isinstance(item["source_primary_key"], bool)
    ):
        raise MappingError(f"invalid source primary key at {index}")
    if "source_row_hash" in item and (
        not isinstance(item["source_row_hash"], str)
        or re.fullmatch(r"[0-9a-f]{64}", item["source_row_hash"]) is None
    ):
        raise MappingError(f"invalid source_row_hash at {index}")
    for key in ("selected_centre_id", "selected_area_id"):
        if key in item and (not isinstance(item[key], str) or not item[key]):
            raise MappingError(f"invalid {key} at {index}")
    if "approved_role" in item and item["approved_role"] not in {
        "CENTRE_ADMIN",
        "COORDINATOR",
        "DATA_ENTRY",
        "CHECKIN",
        "SEVA_DESK",
        "VIEW_ONLY",
    }:
        raise MappingError(f"invalid approved role at {index}")
    for key in ("dependent_row_ids", "dependent_row_hashes"):
        if key in item and not isinstance(item[key], list):
            raise MappingError(f"invalid {key} at {index}")
    if "dependent_row_ids" in item:
        values = item["dependent_row_ids"]
        if any(
            not isinstance(value, (str, int)) or isinstance(value, bool) for value in values
        ) or len(set(values)) != len(values):
            raise MappingError(f"invalid dependent row IDs at {index}")
    if "dependent_row_hashes" in item:
        values = item["dependent_row_hashes"]
        if any(
            not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
            for value in values
        ) or len(set(values)) != len(values):
            raise MappingError(f"invalid dependent row hashes at {index}")
    if "rationale" in item and not isinstance(item["rationale"], str):
        raise MappingError(f"invalid rationale at {index}")
    for key in ("corrected_end_date", "expires_at"):
        if key in item:
            value = item[key]
            if not isinstance(value, str):
                raise MappingError(f"invalid {key} at {index}")
            try:
                date.fromisoformat(value)
            except ValueError as error:
                raise MappingError(f"invalid {key} at {index}") from error
    if "fold" in item and (
        isinstance(item["fold"], bool)
        or not isinstance(item["fold"], int)
        or item["fold"] not in (0, 1)
    ):
        raise MappingError(f"invalid attendance fold at {index}")
    if "timestamp_field" in item and item["timestamp_field"] not in {
        "scheduled_time",
        "start_time",
        "end_time",
    }:
        raise MappingError(f"invalid attendance timestamp field at {index}")


def validate_decisions(
    decisions: Iterable[Mapping[str, Any]],
    identity: SourceIdentity,
    known_issues: Iterable[Any] | Mapping[str, Any],
    *,
    known_centre_ids: Iterable[str] | None = None,
) -> tuple[Mapping[str, Any], ...]:
    issues = _known_issue_map(known_issues)
    centres = None if known_centre_ids is None else set(known_centre_ids)
    validated: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(decisions):
        if not isinstance(raw, Mapping):
            raise MappingError(f"decision {index} must be an object")
        item = dict(raw)
        if item.get("source_identity_digest") != identity.digest:
            raise MappingError("decision canonical source identity does not match current source")
        _validate_decision_schema(item, index)
        issue_id = item["issue_id"]
        if issue_id not in issues:
            raise MappingError(f"unknown issue ID: {issue_id}")
        if issue_id in seen:
            raise MappingError(f"duplicate decision for issue ID: {issue_id}")
        seen.add(issue_id)
        selected_centre = item.get("selected_centre_id")
        approved_role = item.get("approved_role")
        issue = issues[issue_id]
        issue_kind = getattr(issue, "kind", "")
        if issue_kind.startswith("ATTENDANCE_AMBIGUOUS_"):
            expected_field = issue_kind.removeprefix("ATTENDANCE_AMBIGUOUS_").lower()
            if item.get("timestamp_field") != expected_field or "fold" not in item:
                raise MappingError(
                    "attendance ambiguity decisions require matching timestamp field and fold"
                )
            if item["resolution"] != "MIGRATE":
                raise MappingError("attendance ambiguity decisions require MIGRATE resolution")
        if (
            issue_kind in {"identity_invalid", "identity_collision"}
            and item["resolution"] != "ARCHIVE"
        ):
            raise MappingError(
                "identity collision or invalid exceptions only accept archive resolution"
            )
        if issue_kind == "FAMILY_MEMBER_LIMIT":
            raise MappingError("family membership limit issues do not accept decisions")
        needs_access = issue_kind in {
            "missing_centre",
            "unknown_group",
            "direct_permission",
            "multi_group",
            "role_conflict",
        }
        is_scope_conflict = issue_kind == "SEVA_SCOPE_CONFLICT"
        is_area_reuse = issue_kind == "SEVA_AREA_CENTRE_REUSE"
        is_area_unresolved = issue_kind == "SEVA_AREA_CENTRE_UNRESOLVED"
        is_family_centre = issue_kind == "FAMILY_CENTRE_UNRESOLVED"
        is_event_mapping = issue_kind == "EVENT_MAPPING_INVALID"
        is_profile_photo = issue_kind in {"PHOTO_MEDIA_MISSING", "PHOTO_MEDIA_INVALID"}
        if is_event_mapping:
            if item["resolution"] not in {"MIGRATE", "ARCHIVE"}:
                raise MappingError("event mapping exceptions require migrate or archive resolution")
            if item["resolution"] == "MIGRATE" and "corrected_end_date" not in item:
                raise MappingError("event mapping MIGRATE decisions require a corrected end date")
            if item["resolution"] == "ARCHIVE" and not str(item.get("rationale", "")).strip():
                raise MappingError("event mapping ARCHIVE decisions require an explicit reason")
        if is_profile_photo:
            if item["resolution"] != "ARCHIVE":
                raise MappingError("profile photo exceptions only accept archive resolution")
            if not str(item.get("rationale", "")).strip():
                raise MappingError("profile photo archive decisions require an explicit reason")
        if "corrected_end_date" in item and (
            not is_event_mapping or item["resolution"] != "MIGRATE"
        ):
            raise MappingError("corrected end dates are valid only for event MIGRATE decisions")
        if "expires_at" in item and (not needs_access or item["resolution"] != "MIGRATE"):
            raise MappingError("role expiry dates are valid only for access MIGRATE decisions")
        if selected_centre is not None and centres is not None and selected_centre not in centres:
            raise MappingError(
                f"selected centre is not in the reviewed centre inventory: {selected_centre}"
            )
        if selected_centre is not None and centres is None:
            raise MappingError(
                "reviewed centre inventory is required for selected centre decisions"
            )
        if (
            not needs_access
            and not is_family_centre
            and not is_scope_conflict
            and not is_area_reuse
            and not is_area_unresolved
            and (selected_centre is not None or approved_role is not None)
        ):
            raise MappingError(
                "centre and role selections require an access or family-centre exception"
            )
        if is_scope_conflict or is_area_reuse or is_area_unresolved:
            allowed_scope_resolutions = (
                {"MIGRATE", "ARCHIVE"}
                if is_area_reuse or is_area_unresolved
                else {"MIGRATE", "DEACTIVATE", "ARCHIVE"}
            )
            if item["resolution"] not in allowed_scope_resolutions:
                raise MappingError(
                    "scope conflicts require migrate, deactivate or archive resolution"
                )
            if (
                item["resolution"] == "DEACTIVATE"
                and is_scope_conflict
                and item.get("selected_area_id") is None
            ):
                raise MappingError("scope DEACTIVATE decisions require a reviewed target area")
            if item["resolution"] == "MIGRATE":
                if is_scope_conflict and item.get("selected_area_id") is None:
                    raise MappingError("scope MIGRATE decisions require a reviewed target area")
                if (is_area_reuse or is_area_unresolved) and item.get("selected_centre_id") is None:
                    raise MappingError("area MIGRATE decisions require a reviewed centre")
            if item["resolution"] == "ARCHIVE" and not str(item.get("rationale", "")).strip():
                raise MappingError("scope ARCHIVE decisions require an explicit reason")
        if is_family_centre and item["resolution"] not in {"MIGRATE", "ARCHIVE"}:
            raise MappingError("family-centre exceptions require a migrate or archive resolution")
        if is_family_centre and approved_role is not None:
            raise MappingError("family-centre decisions cannot assign an approved role")
        if is_family_centre and item["resolution"] == "MIGRATE" and selected_centre is None:
            raise MappingError("family-centre MIGRATE decisions require a selected centre")
        if needs_access and item["resolution"] not in {"MIGRATE", "DEACTIVATE", "ARCHIVE"}:
            raise MappingError("access exceptions require an import or retention resolution")
        if needs_access and item["resolution"] == "MIGRATE" and centres is None:
            raise MappingError("reviewed centre inventory is required for access decisions")
        if needs_access and item["resolution"] in {"MIGRATE", "DEACTIVATE", "ARCHIVE"}:
            evidence = getattr(issue, "dependent_evidence", None)
            if (
                not evidence
                or len(evidence.get("ids", ())) != len(evidence.get("hashes", ()))
                or bool(evidence.get("ids")) != bool(evidence.get("hashes"))
            ):
                raise MappingError("access decisions require complete dependent row evidence")
        if item["resolution"] != "MIGRATE" and (
            selected_centre is not None
            or approved_role is not None
            or (
                item.get("selected_area_id") is not None
                and not (is_scope_conflict and item["resolution"] == "DEACTIVATE")
            )
        ):
            raise MappingError(
                "centre, role and area selections are valid only for MIGRATE decisions"
            )
        if (
            needs_access
            and item["resolution"] == "MIGRATE"
            and (selected_centre is None or approved_role is None)
        ):
            raise MappingError("exact reviewed centre and approved role are required")
        source = (
            issue.source if isinstance(issue, MigrationIssue) else getattr(issue, "source", None)
        )
        if isinstance(source, SourceRef):
            for field, expected in (
                ("source_table", source.source_table),
                ("source_primary_key", source.source_primary_key),
                ("source_row_hash", source.source_row_hash),
            ):
                if field in item and item[field] != expected:
                    raise MappingError(f"decision source identity mismatch for {issue_id}: {field}")
        dependent_ids = item.get("dependent_row_ids")
        dependent_hashes = item.get("dependent_row_hashes")
        evidence = getattr(issue, "dependent_evidence", None)
        if (dependent_ids is None) != (dependent_hashes is None):
            raise MappingError("dependent exceptions must list exact IDs and hashes")
        if evidence is not None:
            expected_ids = tuple(evidence.get("ids", ()))
            expected_hashes = tuple(evidence.get("hashes", ()))
            if (
                tuple(dependent_ids or ()) != expected_ids
                or tuple(dependent_hashes or ()) != expected_hashes
            ):
                raise MappingError("dependent exceptions do not match affected row evidence")
        validated.append(_deep_freeze(item))
    return tuple(validated)


def _relationship_ref(kind: str, value: str) -> SourceRef:
    table = "auth_group" if kind == "group" else "auth_permission"
    digest = source_identity_digest("relationship", (f"{kind}:{value}",), "")
    return SourceRef(table, value, digest)


def resolve_role(
    *,
    is_superuser: bool,
    is_active: bool,
    centre_id: int | str | None,
    groups: Iterable[str] = (),
    direct_permissions: Iterable[str] = (),
    relationship_refs: Mapping[tuple[str, str], SourceRef] | None = None,
) -> RoleAssignment:
    groups = tuple(groups)
    direct_permissions = tuple(direct_permissions)
    if (groups or direct_permissions) and relationship_refs is None:
        raise MappingError("canonical relationship refs are required for attached relationships")
    refs = relationship_refs or {}
    if any(("group", group) not in refs for group in groups) or any(
        ("direct_permission", permission) not in refs for permission in direct_permissions
    ):
        raise MappingError("canonical relationship refs are incomplete")
    if any(refs[("group", group)].source_table != "configmgmt_sotsuser_groups" for group in groups):
        raise MappingError("group relationship refs must identify source join rows")
    if any(
        refs[("direct_permission", permission)].source_table
        != "configmgmt_sotsuser_user_permissions"
        for permission in direct_permissions
    ):
        raise MappingError("direct permission refs must identify source join rows")
    if is_superuser:
        transformed = tuple(
            RelationshipDisposition(refs[("group", group)]) for group in groups
        ) + tuple(
            RelationshipDisposition(refs[("direct_permission", permission)])
            for permission in direct_permissions
        )
        return RoleAssignment(
            Role.NATIONAL_ADMIN.value,
            "national",
            tuple(PERMISSIONS),
            is_active,
            transformed_relationships=transformed,
        )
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


CLOSED_ROLE_POLICY = MappingProxyType(_load_roles(Path(__file__).with_name("mappings")))


validate_mapping_bundle = load_mapping_bundle


def copy_mapping_bundle(bundle: MappingBundle, run_root: Path) -> Path:
    return bundle.copy_to(run_root)


role_decision = resolve_role
canonical_source_identity = source_identity_for


__all__ = [
    "CLOSED_ROLE_POLICY",
    "CodeMapping",
    "FieldMapping",
    "MappingBundle",
    "MappingError",
    "RelationshipDisposition",
    "RoleAssignment",
    "RoleMapping",
    "SourceIdentity",
    "TableMapping",
    "canonical_source_identity",
    "copy_mapping_bundle",
    "inspect_source_columns",
    "load_mapping_bundle",
    "role_decision",
    "resolve_role",
    "source_identity_for",
    "validate_decisions",
    "validate_mapping_bundle",
]
