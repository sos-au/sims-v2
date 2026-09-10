"""Legacy Django identity, credential and role migration stage."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid5

from sqlmodel import Session, select

from app.legacy_migration.context import LEGACY_MIGRATION_NAMESPACE, MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError, RoleAssignment, resolve_role
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.role_enum import PERMISSIONS, permission_id, role_id
from app.models.role_enum import Role as RoleEnum
from app.models.user import (
    IdentityAccount,
    LocalCredential,
    Permission,
    Role,
    RolePermission,
    User,
    UserCentreRole,
)
from app.services.local_auth import PASSWORD_MAX_ITERATIONS

LEGACY_MIN_ITERATIONS = 1_000
LEGACY_MAX_ITERATIONS = PASSWORD_MAX_ITERATIONS


def _write_protected_report(path: Path, payload: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o400)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


LEGACY_MAX_SALT_BYTES = 48
_DJANGO_BASE64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")


@dataclass(frozen=True, slots=True)
class DjangoPassword:
    password_hash: str
    password_salt: str
    iterations: int
    salt_text: str


def _decode_canonical(value: str, *, label: str) -> bytes:
    if not value or not _DJANGO_BASE64.fullmatch(value) or len(value) % 4:
        raise ValueError(f"invalid {label} base64")
    try:
        decoded = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error) as error:
        raise ValueError(f"invalid {label} base64") from error
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError(f"noncanonical {label} base64")
    return decoded


def parse_django_pbkdf2(encoded: str) -> DjangoPassword:
    """Parse exactly the reviewed Django PBKDF2-SHA256 format."""
    if not isinstance(encoded, str):
        raise ValueError("password hash must be text")
    parts = encoded.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        raise ValueError("unsupported password hash algorithm")
    _, iteration_text, salt_text, digest_text = parts
    if not iteration_text.isdecimal() or str(int(iteration_text)) != iteration_text:
        raise ValueError("invalid PBKDF2 iteration count")
    iterations = int(iteration_text)
    if not LEGACY_MIN_ITERATIONS <= iterations <= LEGACY_MAX_ITERATIONS:
        raise ValueError("PBKDF2 iteration count is outside the reviewed bound")
    try:
        salt_bytes = salt_text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("invalid password salt") from error
    if not salt_bytes or len(salt_bytes) > LEGACY_MAX_SALT_BYTES:
        raise ValueError("password salt is empty or oversized")
    digest = _decode_canonical(digest_text, label="password digest")
    if len(digest) != hashlib.sha256().digest_size:
        raise ValueError("password digest must be exactly 32 bytes")
    return DjangoPassword(
        password_hash=digest_text,
        password_salt=base64.b64encode(salt_bytes).decode("ascii"),
        iterations=iterations,
        salt_text=salt_text,
    )


def _rows(
    source: sqlite3.Connection, table: str, order_by: str, *, batch_size: int
) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = source.execute(f'SELECT * FROM "{table}" ORDER BY {order_by}')
    while True:
        batch = cursor.fetchmany(batch_size)
        if not batch:
            return
        yield from batch


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    else:
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("invalid legacy user date") from error
    return result if result.tzinfo is not None else result.replace(tzinfo=timezone.utc)


def _decision_expiry(decision: Mapping[str, Any] | None) -> datetime | None:
    value = decision.get("expires_at") if decision else None
    if value is None:
        return None
    expiry = datetime.combine(date.fromisoformat(value), time.max, tzinfo=timezone.utc)
    return expiry


def _dependent_evidence(
    dependent: tuple[SourceRef, ...],
) -> tuple[tuple[str | int, ...], tuple[str, ...]]:
    ids = tuple(item.source_primary_key for item in dependent)
    if len(set(ids)) != len(ids):
        ids = tuple(f"{item.source_table}:{item.source_primary_key}" for item in dependent)
    return ids, tuple(item.source_row_hash for item in dependent)


def _record(
    context: MigrationContext,
    source: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    archive: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is not None:
        context.ledger.add(
            LedgerEntry(source, disposition, target_ref=target, archive_ref=archive, reason=reason)
        )


def _issue(
    context: MigrationContext,
    kind: str,
    source: SourceRef,
    summary: str,
    *,
    dependent: tuple[SourceRef, ...] = (),
) -> str:
    dependent_ids, dependent_hashes = _dependent_evidence(dependent)
    issue = MigrationIssue(
        kind,
        source,
        summary,
        dependent_row_ids=dependent_ids,
        dependent_row_hashes=dependent_hashes,
    )
    context.add_issue(issue)
    return issue.issue_id


def _decision(context: MigrationContext, issue_id: str | None) -> Mapping[str, Any] | None:
    if issue_id is None:
        return None
    return next((item for item in context.decisions if item.get("issue_id") == issue_id), None)


def _custom_role_id(context: MigrationContext, role: str, centre_id: str) -> str:
    return str(
        uuid5(
            LEGACY_MIGRATION_NAMESPACE,
            f"{context.source_system}\x00custom-role\x00{role}\x00{centre_id}",
        )
    )


def _role_row(
    session: Session, context: MigrationContext, assignment: RoleAssignment, centre_id: str
) -> Role:
    role_name = assignment.role
    if role_name is None:
        raise MappingError("active role assignment is missing a role")
    if role_name in {member.value for member in RoleEnum}:
        identifier = role_id(RoleEnum(role_name))
        role = session.get(Role, identifier)
    else:
        identifier = _custom_role_id(context, role_name, centre_id)
        role = session.get(Role, identifier)
    if role is None:
        role = Role(
            id=identifier,
            name=role_name,
            label=role_name.replace("_", " ").title(),
            label_key=f"legacy:{role_name}:{centre_id}",
            description="Imported legacy access role",
            is_default=False,
            is_national=assignment.scope == "national",
            is_system=role_name in {member.value for member in RoleEnum},
            is_active=True,
            owner_centre_id=None if assignment.scope == "national" else centre_id,
        )
        session.add(role)
        session.flush()
    for permission in assignment.permissions:
        if permission not in PERMISSIONS:
            raise MappingError(f"permission absent from target catalogue: {permission}")
        permission_row = session.get(Permission, permission_id(permission))
        if permission_row is None:
            raise MappingError(f"target permission is not seeded: {permission}")
        if (
            session.exec(
                select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == permission_row.id,
                )
            ).first()
            is None
        ):
            session.add(RolePermission(role_id=role.id, permission_id=permission_row.id))
    return role


def _relationship_rows(
    source: sqlite3.Connection, user_id: Any
) -> tuple[
    tuple[str, ...], tuple[str, ...], dict[tuple[str, str], SourceRef], tuple[SourceRef, ...]
]:
    group_names: dict[Any, str] = {
        row["id"]: row["name"]
        for row in source.execute(
            'SELECT "id", "name" FROM "auth_group" '
            'WHERE "id" IN (SELECT "group_id" FROM "configmgmt_sotsuser_groups" '
            'WHERE "sotsuser_id" = ?) ORDER BY "id"',
            (user_id,),
        )
    }
    groups: list[str] = []
    permissions: list[str] = []
    refs: dict[tuple[str, str], SourceRef] = {}
    dependent: list[SourceRef] = []
    for row in source.execute(
        'SELECT * FROM "configmgmt_sotsuser_groups" WHERE "sotsuser_id" = ? ORDER BY "id"',
        (user_id,),
    ):
        ref = SourceRef.from_row("configmgmt_sotsuser_groups", row["id"], dict(row))
        dependent.append(ref)
        name = group_names.get(row["group_id"], "")
        if name:
            groups.append(name)
            refs[("group", name)] = ref
    for row in source.execute(
        'SELECT j.*, p.codename FROM "configmgmt_sotsuser_user_permissions" '
        'j JOIN "auth_permission" p ON p.id = j.permission_id '
        "WHERE j.sotsuser_id = ? ORDER BY j.id",
        (user_id,),
    ):
        relationship_row = {
            "id": row["id"],
            "sotsuser_id": row["sotsuser_id"],
            "permission_id": row["permission_id"],
        }
        ref = SourceRef.from_row(
            "configmgmt_sotsuser_user_permissions", row["id"], relationship_row
        )
        dependent.append(ref)
        permission = str(row["codename"])
        permissions.append(permission)
        refs[("direct_permission", permission)] = ref
    return tuple(groups), tuple(permissions), refs, tuple(dependent)


def _role_assignment(
    context: MigrationContext,
    user: Mapping[str, Any],
    groups: tuple[str, ...],
    direct_permissions: tuple[str, ...],
    refs: Mapping[tuple[str, str], SourceRef],
    dependent: tuple[SourceRef, ...],
    source_ref: SourceRef,
) -> tuple[RoleAssignment, Mapping[str, Any] | None, str | None]:
    assignment = resolve_role(
        is_superuser=bool(user["is_superuser"]),
        is_active=bool(user["is_active"]),
        centre_id=user["centre_id"],
        groups=groups,
        direct_permissions=direct_permissions,
        relationship_refs=refs,
    )
    if assignment.active:
        return assignment, None, None
    if bool(user["is_superuser"]) and assignment.role == RoleEnum.NATIONAL_ADMIN.value:
        return (
            RoleAssignment(assignment.role, assignment.scope, assignment.permissions, True),
            None,
            None,
        )
    if assignment.blocked_reason == "inactive user":
        return assignment, None, None
    issue_kind = (
        "direct_permission"
        if direct_permissions
        else "multi_group"
        if len(groups) != 1
        else "unknown_group"
        if groups and groups[0] not in context.mapping_bundle.roles
        else "missing_centre"
    )
    issue_id = _issue(
        context,
        issue_kind,
        source_ref,
        assignment.blocked_reason or "legacy role requires review",
        dependent=dependent,
    )
    decision = _decision(context, issue_id)
    if (
        decision
        and decision.get("resolution") == "MIGRATE"
        and decision.get("approved_role")
        and decision.get("selected_centre_id")
    ):
        selected_role = str(decision["approved_role"])
        if selected_role in {member.value for member in RoleEnum}:
            from app.models.role_enum import ROLE_PERMISSIONS

            permissions = tuple(sorted(ROLE_PERMISSIONS[RoleEnum(selected_role)]))
        else:
            permissions = tuple(
                context.mapping_bundle.role(
                    next(
                        (
                            name
                            for name, mapping in context.mapping_bundle.roles.items()
                            if mapping.role == selected_role
                        ),
                        "",
                    )
                ).permissions
            )
        return RoleAssignment(selected_role, "centre", permissions, True), decision, None
    if decision and decision.get("resolution") in {"DEACTIVATE", "ARCHIVE", "SKIP"}:
        return RoleAssignment(None, None, (), False, assignment.blocked_reason), decision, None
    return assignment, decision, issue_id


def identity_decision_issues(
    source: sqlite3.Connection, bundle: MappingBundle, *, batch_size: int = 256
) -> tuple[MigrationIssue, ...]:
    issues: list[MigrationIssue] = []
    seen_usernames: dict[str, SourceRef] = {}
    seen_emails: dict[str, SourceRef] = {}
    for row in _rows(source, "configmgmt_sotsuser", '"id"', batch_size=batch_size):
        values = dict(row)
        source_ref = SourceRef.from_row("configmgmt_sotsuser", row["id"], values)
        collision_refs: list[SourceRef] = []
        collision_reasons: list[str] = []
        canonical_username = str(values["username"]).strip().casefold()
        previous_username = seen_usernames.get(canonical_username)
        if previous_username is not None:
            collision_refs.append(previous_username)
            collision_reasons.append(
                f"username collides with source row {previous_username.source_primary_key}"
            )
        canonical_email = str(values["email"] or "").strip().casefold()
        previous_email = seen_emails.get(canonical_email) if canonical_email else None
        if previous_email is not None and previous_email not in collision_refs:
            collision_refs.append(previous_email)
            collision_reasons.append(
                f"email collides with source row {previous_email.source_primary_key}"
            )
        if collision_refs:
            issues.append(
                MigrationIssue(
                    "identity_collision",
                    source_ref,
                    "; ".join(collision_reasons),
                    dependent_row_ids=tuple(ref.source_primary_key for ref in collision_refs),
                    dependent_row_hashes=tuple(ref.source_row_hash for ref in collision_refs),
                )
            )
        invalid_fields: list[str] = []
        dependent: tuple[SourceRef, ...] = ()
        try:
            groups, direct_permissions, refs, dependent = _relationship_rows(source, values["id"])
            assignment = resolve_role(
                is_superuser=bool(values["is_superuser"]),
                is_active=bool(values["is_active"]),
                centre_id=values["centre_id"],
                groups=groups,
                direct_permissions=direct_permissions,
                relationship_refs=refs,
            )
            if not (
                assignment.active
                or assignment.blocked_reason == "inactive user"
                or (
                    bool(values["is_superuser"])
                    and assignment.role == RoleEnum.NATIONAL_ADMIN.value
                )
            ):
                kind = (
                    "direct_permission"
                    if direct_permissions
                    else "multi_group"
                    if len(groups) != 1
                    else "unknown_group"
                    if groups and groups[0] not in bundle.roles
                    else "missing_centre"
                )
                issues.append(
                    MigrationIssue(
                        kind,
                        source_ref,
                        assignment.blocked_reason or "legacy role requires review",
                        dependent_row_ids=_dependent_evidence(dependent)[0],
                        dependent_row_hashes=_dependent_evidence(dependent)[1],
                    )
                )
        except MappingError, TypeError, ValueError, KeyError:
            pass
        try:
            parse_django_pbkdf2(values["password"])
        except (MappingError, TypeError, ValueError, KeyError) as error:
            invalid_fields.append(str(error))
        for field in ("date_joined", "last_login"):
            try:
                _parse_datetime(values[field])
            except (TypeError, ValueError, KeyError) as error:
                invalid_fields.append(f"{field}: {error}")
        if invalid_fields:
            issues.append(
                MigrationIssue(
                    "identity_invalid",
                    source_ref,
                    "; ".join(invalid_fields),
                    dependent_row_ids=_dependent_evidence(dependent)[0],
                    dependent_row_hashes=_dependent_evidence(dependent)[1],
                )
            )
        if not invalid_fields and not collision_refs:
            seen_usernames[canonical_username] = source_ref
            if canonical_email:
                seen_emails[canonical_email] = source_ref
    return tuple(issues)


def migrate_identities(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    *,
    batch_size: int = 256,
) -> StageResult:
    """Import users and local credentials, with explicit role and session policy."""
    if decisions:
        context.decisions = tuple(decisions)
    session = context.target_session
    bundle = context.mapping_bundle or MappingBundle.load(source_connection=source)
    context.mapping_bundle = bundle
    issues: list[str] = []
    processed = 0
    known_collision_issues = {
        issue.source.source_primary_key: issue
        for issue in identity_decision_issues(source, bundle, batch_size=batch_size)
        if issue.kind == "identity_collision"
    }
    counts: Counter[str] = Counter()
    assignment_ids: dict[int | str, str] = {}
    relationship_map: dict[tuple[str, int | str], tuple[Disposition, str | None, str]] = {}
    relationship_reasons: dict[int | str, str] = {}
    eligible_users: set[int | str] = set()
    permission_users: set[int | str] = set()
    try:
        with session.begin():
            for row in _rows(
                source, "configmgmt_sotsgroup", '"group_ptr_id"', batch_size=batch_size
            ):
                _record(
                    context,
                    SourceRef.from_row("configmgmt_sotsgroup", row["group_ptr_id"], dict(row)),
                    Disposition.TRANSFORMED,
                    target=f"policy:role-catalogue:{row['group_ptr_id']}",
                    archive=f"archive:legacy-role:{row['group_ptr_id']}",
                    reason="role policy is authoritative",
                )
            for row in _rows(source, "auth_group", '"id"', batch_size=batch_size):
                _record(
                    context,
                    SourceRef.from_row("auth_group", row["id"], dict(row)),
                    Disposition.TRANSFORMED,
                    target=f"policy:role-catalogue:{row['id']}",
                    archive=f"archive:legacy-group:{row['id']}",
                    reason="role policy is authoritative",
                )
            for row in _rows(source, "auth_group_permissions", '"id"', batch_size=batch_size):
                _record(
                    context,
                    SourceRef.from_row("auth_group_permissions", row["id"], dict(row)),
                    Disposition.ARCHIVED_EXCEPTION,
                    archive=f"archive:legacy-group-permission:{row['id']}",
                    reason="legacy group permissions are represented by role policy",
                )
            for row in _rows(source, "auth_permission", '"id"', batch_size=batch_size):
                _record(
                    context,
                    SourceRef.from_row("auth_permission", row["id"], dict(row)),
                    Disposition.TRANSFORMED,
                    target=f"policy:permission-catalogue:{row['id']}",
                    archive=f"archive:legacy-permission:{row['id']}",
                    reason="legacy permission catalogue is not imported",
                )
            for row in _rows(source, "django_content_type", '"id"', batch_size=batch_size):
                _record(
                    context,
                    SourceRef.from_row("django_content_type", row["id"], dict(row)),
                    Disposition.ARCHIVED_EXCEPTION,
                    archive=f"archive:django-content-type:{row['id']}",
                    reason="legacy permission catalogue is not imported",
                )
            for row in _rows(source, "django_session", '"session_key"', batch_size=batch_size):
                key_digest = hashlib.sha256(str(row["session_key"]).encode("utf-8")).hexdigest()
                raw_ref = SourceRef.from_row("django_session", row["session_key"], dict(row))
                _record(
                    context,
                    SourceRef("django_session", key_digest, raw_ref.source_row_hash),
                    Disposition.SECURITY_RETIRED,
                    archive=f"archive:django-session-sha256:{key_digest}",
                    reason="Django sessions are never imported",
                )
                counts["django_sessions_skipped"] += 1
            for row in _rows(source, "configmgmt_sotsuser_groups", '"id"', batch_size=batch_size):
                # The relationship is recorded again as transformed or quarantined below.
                pass
            seen_usernames: dict[str, SourceRef] = {}
            seen_emails: dict[str, SourceRef] = {}
            for row in _rows(source, "configmgmt_sotsuser", '"id"', batch_size=batch_size):
                values = dict(row)
                source_ref = SourceRef.from_row("configmgmt_sotsuser", row["id"], values)
                try:
                    groups, direct_permissions, refs, dependent = _relationship_rows(
                        source, values["id"]
                    )
                    assignment, decision, issue_id = _role_assignment(
                        context, values, groups, direct_permissions, refs, dependent, source_ref
                    )
                    if issue_id is not None and issue_id not in issues:
                        issues.append(issue_id)
                    canonical_username = str(values["username"]).strip().casefold()
                    canonical_email = str(values["email"] or "").strip().casefold()
                    collision_refs: list[SourceRef] = []
                    collision_reasons: list[str] = []
                    previous_username = seen_usernames.get(canonical_username)
                    if previous_username is not None:
                        collision_refs.append(previous_username)
                        collision_reasons.append(
                            f"username collides with source row "
                            f"{previous_username.source_primary_key}"
                        )
                    previous_email = seen_emails.get(canonical_email) if canonical_email else None
                    if previous_email is not None and previous_email not in collision_refs:
                        collision_refs.append(previous_email)
                        collision_reasons.append(
                            f"email collides with source row {previous_email.source_primary_key}"
                        )
                    collision_issue: MigrationIssue | None = None
                    if collision_refs:
                        collision_issue = MigrationIssue(
                            "identity_collision",
                            source_ref,
                            "; ".join(collision_reasons),
                            dependent_row_ids=_dependent_evidence(tuple(collision_refs))[0],
                            dependent_row_hashes=_dependent_evidence(tuple(collision_refs))[1],
                        )
                        context.add_issue(collision_issue)
                    else:
                        collision_issue = known_collision_issues.get(values["id"])
                        if collision_issue is not None:
                            context.add_issue(collision_issue)
                    if collision_issue is not None:
                        collision_decision = _decision(context, collision_issue.issue_id)
                        if collision_decision and collision_decision.get("resolution") == "ARCHIVE":
                            for relationship in dependent:
                                relationship_map[
                                    (relationship.source_table, relationship.source_primary_key)
                                ] = (
                                    Disposition.ARCHIVED_EXCEPTION,
                                    None,
                                    "reviewed identity collision archive decision",
                                )
                            _record(
                                context,
                                source_ref,
                                Disposition.ARCHIVED_EXCEPTION,
                                archive=f"archive:legacy-identity:{values['id']}",
                                reason="reviewed identity collision decision",
                            )
                            counts["users_archived"] += 1
                            processed += 1
                            continue
                        issues.append(collision_issue.issue_id)
                        _record(
                            context,
                            source_ref,
                            Disposition.QUARANTINED,
                            reason="canonical identity collision",
                        )
                        processed += 1
                        continue
                    if decision and decision.get("resolution") == "ARCHIVE":
                        for relationship in dependent:
                            relationship_map[
                                (relationship.source_table, relationship.source_primary_key)
                            ] = (
                                Disposition.ARCHIVED_EXCEPTION,
                                None,
                                "reviewed identity archive decision",
                            )
                        _record(
                            context,
                            source_ref,
                            Disposition.ARCHIVED_EXCEPTION,
                            archive=f"archive:legacy-identity:{values['id']}",
                            reason="reviewed archive decision",
                        )
                        counts["users_archived"] += 1
                        processed += 1
                        continue
                    parsed = parse_django_pbkdf2(values["password"])
                    joined = _parse_datetime(values["date_joined"])
                    last_login = _parse_datetime(values["last_login"])
                    seen_usernames[canonical_username] = source_ref
                    if canonical_email:
                        seen_emails[canonical_email] = source_ref
                    user_id = str(context.target_id("configmgmt_sotsuser", values["id"]))
                    effective_active = bool(values["is_active"])
                    user = User(
                        id=user_id,
                        username=str(values["username"]).strip().casefold(),
                        email=str(values["email"]).strip().casefold() or None,
                        first_name=values["first_name"] or None,
                        last_name=values["last_name"] or None,
                        is_active=effective_active,
                        last_login_at=last_login,
                        created_at=joined or datetime.now(timezone.utc),
                        updated_at=joined or datetime.now(timezone.utc),
                    )
                    session.add(user)
                    session.flush()
                    session.add(
                        IdentityAccount(
                            id=str(context.target_id("identity_account", values["id"])),
                            user_id=user_id,
                            provider="local",
                            issuer="sims-local",
                            subject=user.username,
                            email=user.email,
                            verified_at=joined,
                            created_at=joined or datetime.now(timezone.utc),
                            updated_at=joined or datetime.now(timezone.utc),
                        )
                    )
                    session.add(
                        LocalCredential(
                            id=str(context.target_id("local_credential", values["id"])),
                            user_id=user_id,
                            password_hash=parsed.password_hash,
                            password_salt=parsed.password_salt,
                            iterations=parsed.iterations,
                            force_change=bool(values["must_change_password"]),
                            password_changed_at=joined or datetime.now(timezone.utc),
                            created_at=joined or datetime.now(timezone.utc),
                            updated_at=joined or datetime.now(timezone.utc),
                        )
                    )
                    if issue_id is not None and issue_id not in issues:
                        issues.append(issue_id)
                    if decision and decision.get("resolution") == "DEACTIVATE":
                        user.is_active = False
                        session.add(user)
                    if assignment.active:
                        eligible_users.add(values["id"])
                        if direct_permissions:
                            permission_users.add(values["id"])
                        relationship_reasons[values["id"]] = (
                            "reviewed role decision"
                            if decision
                            else "superuser precedence"
                            if values["is_superuser"]
                            else "approved group mapping"
                        )
                        centre_source = (
                            decision.get("selected_centre_id") if decision else values["centre_id"]
                        )
                        if decision and centre_source is not None:
                            centre_row = source.execute(
                                'SELECT "centre_id" FROM "configmgmt_centre" '
                                'WHERE CAST("centre_id" AS TEXT) = ?',
                                (str(centre_source),),
                            ).fetchone()
                            if centre_row is None:
                                raise MappingError("selected centre is not in source inventory")
                            centre_source = centre_row["centre_id"]
                        if assignment.scope == "national":
                            centre_id = None
                        elif centre_source is not None:
                            centre_id = str(context.target_id("configmgmt_centre", centre_source))
                        else:
                            raise MappingError("active centre role has no centre")
                        role = _role_row(session, context, assignment, centre_id or "national")
                        assignment_id = str(
                            uuid5(
                                LEGACY_MIGRATION_NAMESPACE,
                                f"assignment\0{values['id']}\0{role.id}\0{centre_id or 'national'}",
                            )
                        )
                        assignment_ids[values["id"]] = assignment_id
                        for relationship in dependent:
                            relationship_map[
                                (relationship.source_table, relationship.source_primary_key)
                            ] = (
                                Disposition.TRANSFORMED,
                                assignment_id,
                                relationship_reasons.get(values["id"], "role assignment consumed"),
                            )
                        expires_at = _decision_expiry(decision)
                        valid_from = joined or datetime.now(timezone.utc)
                        if expires_at is not None and expires_at <= valid_from:
                            valid_from = expires_at - timedelta(microseconds=1)
                        session.add(
                            UserCentreRole(
                                id=assignment_id,
                                user_id=user_id,
                                role_id=role.id,
                                centre_id=centre_id,
                                granted_at=valid_from,
                                valid_from=valid_from,
                                expires_at=expires_at,
                                grant_source="LEGACY_MIGRATION",
                            )
                        )
                        counts["role_assignments"] += 1
                    else:
                        counts["role_assignments_blocked"] += 1
                        if not values["is_active"] or (
                            decision and decision.get("resolution") == "DEACTIVATE"
                        ):
                            for relationship in dependent:
                                relationship_map[
                                    (relationship.source_table, relationship.source_primary_key)
                                ] = (
                                    Disposition.ARCHIVED_EXCEPTION,
                                    None,
                                    "inactive or deactivated identity relationship retired",
                                )
                    _record(context, source_ref, Disposition.MIGRATE, target=user_id)
                    counts["users"] += 1
                    counts["credentials"] += 1
                    processed += 1
                except (MappingError, TypeError, ValueError, KeyError) as error:
                    issue_id = _issue(
                        context, "identity_invalid", source_ref, str(error), dependent=dependent
                    )
                    decision = _decision(context, issue_id)
                    if decision and decision.get("resolution") == "ARCHIVE":
                        for relationship in dependent:
                            relationship_map[
                                (relationship.source_table, relationship.source_primary_key)
                            ] = (
                                Disposition.ARCHIVED_EXCEPTION,
                                None,
                                "reviewed invalid-identity archive decision",
                            )
                        _record(
                            context,
                            source_ref,
                            Disposition.ARCHIVED_EXCEPTION,
                            archive=f"archive:legacy-identity:{values['id']}",
                            reason="reviewed archive decision",
                        )
                        counts["users_archived"] += 1
                        processed += 1
                        continue
                    issues.append(issue_id)
                    resolution = decision.get("resolution") if decision else "none"
                    _record(
                        context,
                        source_ref,
                        Disposition.QUARANTINED,
                        reason=f"identity_invalid resolution {resolution} is unsupported",
                    )
            for row in _rows(source, "configmgmt_sotsuser_groups", '"id"', batch_size=batch_size):
                ref = SourceRef.from_row("configmgmt_sotsuser_groups", row["id"], dict(row))
                disposition, target, reason = relationship_map.get(
                    ("configmgmt_sotsuser_groups", row["id"]),
                    (Disposition.QUARANTINED, None, "role assignment requires reviewed decision"),
                )
                if disposition is Disposition.QUARANTINED:
                    issues.append(_issue(context, "relationship_unresolved", ref, reason))
                _record(
                    context,
                    ref,
                    disposition,
                    target=target,
                    archive=f"archive:legacy-user-group:{row['id']}"
                    if disposition is not Disposition.QUARANTINED
                    else None,
                    reason=reason,
                )
            for row in _rows(
                source, "configmgmt_sotsuser_user_permissions", '"id"', batch_size=batch_size
            ):
                ref = SourceRef.from_row(
                    "configmgmt_sotsuser_user_permissions", row["id"], dict(row)
                )
                disposition, target, reason = relationship_map.get(
                    ("configmgmt_sotsuser_user_permissions", row["id"]),
                    (Disposition.QUARANTINED, None, "direct permission requires reviewed decision"),
                )
                if disposition is Disposition.QUARANTINED:
                    issues.append(_issue(context, "relationship_unresolved", ref, reason))
                _record(
                    context,
                    ref,
                    disposition,
                    target=target,
                    archive=f"archive:legacy-user-permission:{row['id']}"
                    if disposition is not Disposition.QUARANTINED
                    else None,
                    reason=reason,
                )
        counts["identity_accounts"] = len(session.exec(select(IdentityAccount)).all())
        counts["roles"] = len(session.exec(select(Role)).all())
        session.rollback()
        report = {
            "format": "legacy-identity-reconciliation-v1",
            "counts": dict(sorted(counts.items())),
            "issue_count": len(issues),
            "pii": False,
        }
        Path(context.media_staging_root).mkdir(parents=True, exist_ok=True)
        _write_protected_report(
            Path(context.media_staging_root) / "identity-reconciliation.json",
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
        )
        return StageResult(
            "identities",
            RunStatus.BLOCKED if issues else RunStatus.SUCCEEDED,
            processed,
            tuple(issues),
        )
    except Exception as error:
        session.rollback()
        return StageResult("identities", RunStatus.FAILED, processed, tuple(issues), str(error))


run_identities_stage = migrate_identities
migrate_identity = migrate_identities

__all__ = [
    "DjangoPassword",
    "LEGACY_MAX_ITERATIONS",
    "LEGACY_MIN_ITERATIONS",
    "identity_decision_issues",
    "migrate_identities",
    "migrate_identity",
    "parse_django_pbkdf2",
    "run_identities_stage",
]
