from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.hashers import check_password
from sqlalchemy import event
from sqlmodel import Session, create_engine, select

from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.ledger import DispositionLedger
from app.legacy_migration.mappings import MappingBundle
from app.legacy_migration.runner import (
    _enable_sqlite_foreign_keys,
    _stage_sources,
    initialise_target,
)
from app.legacy_migration.source import SourceConfig
from app.legacy_migration.stages.identities import (
    identity_decision_issues,
    migrate_identities,
    parse_django_pbkdf2,
)
from app.legacy_migration.types import Disposition, RunStatus
from app.models.centre import Centre
from app.models.user import AuthSession, LocalCredential, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.services import local_auth
from tests.helpers.legacy_database import build_legacy_database

if not settings.configured:
    settings.configure(PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"])


pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_django_pbkdf2_parser_preserves_salt_and_digest() -> None:
    encoded = "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w="
    parsed = parse_django_pbkdf2(encoded)
    credential = LocalCredential(
        id="credential",
        user_id="user",
        password_hash=parsed.password_hash,
        password_salt=parsed.password_salt,
        iterations=parsed.iterations,
    )

    assert check_password("legacy fixture pass", encoded)
    assert not check_password("wrong password", encoded)
    assert local_auth.verify_password("legacy fixture pass", credential)
    assert not local_auth.verify_password("wrong password", credential)
    assert parsed.iterations == 210_000
    assert parsed.salt_text == "fixture-salt"
    assert parsed.password_salt == base64.b64encode(b"fixture-salt").decode()


@pytest.mark.parametrize(
    "encoded",
    [
        "!disabled",
        "bcrypt$1$salt$" + "A" * 44,
        "pbkdf2_sha256$210000$$" + "A" * 44,
        "pbkdf2_sha256$210000$salt$not-base64",
        "pbkdf2_sha256$210000$salt$" + base64.b64encode(b"short").decode(),
        "pbkdf2_sha256$1$salt$" + base64.b64encode(b"x" * 32).decode(),
    ],
)
def test_django_pbkdf2_parser_rejects_malformed_hashes(encoded: str) -> None:
    with pytest.raises(ValueError):
        parse_django_pbkdf2(encoded)


def test_identity_stage_imports_credential_without_django_sessions(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    password = "legacy fixture pass"
    salt = "fixture-salt"
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210_000)
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute(
            "UPDATE configmgmt_sotsuser "
            "SET password=?, must_change_password=0, is_superuser=1 WHERE id=1",
            (f"pbkdf2_sha256$210000${salt}${base64.b64encode(digest).decode()}",),
        )
        source.executemany(
            "INSERT INTO configmgmt_sotsuser("
            "id,password,last_login,is_superuser,username,first_name,last_name,"
            "email,is_staff,is_active,date_joined,designation,centre_id,"
            "must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    user_id,
                    "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w=",
                    None,
                    int(user_id in {2, 4, 6}),
                    f"forced-{user_id}",
                    "Forced",
                    "User",
                    f"forced-{user_id}@example.invalid",
                    0,
                    int(user_id in {2, 4, 6}),
                    "2024-01-01T00:00:00+00:00",
                    None,
                    10,
                    1,
                )
                for user_id in range(2, 8)
            ],
        )
    with fixture.connect() as source, Session(engine) as session:
        ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
        context = MigrationContext("legacy-django", session, tmp_path, ledger)
        result = migrate_identities(context, source)
        assert result.status is RunStatus.SUCCEEDED
        user_id = str(source_to_target_id("legacy-django", "configmgmt_sotsuser", 1))
        user = session.get(User, user_id)
        assert user is not None and user.is_active
        credential = session.exec(
            select(LocalCredential).where(LocalCredential.user_id == user_id)
        ).one()
        assert credential.force_change is False
        assert local_auth.verify_password(password, credential)
        assert result.processed == 7
        assert session.exec(select(UserCentreRole)).all().__len__() == 4
        assert session.exec(select(LocalCredential)).all().__len__() == 7
        forced_users = [
            session.get(
                User, str(source_to_target_id("legacy-django", "configmgmt_sotsuser", item))
            )
            for item in range(2, 8)
        ]
        assert all(
            user is not None
            and session.exec(select(LocalCredential).where(LocalCredential.user_id == user.id))
            .one()
            .force_change
            for user in forced_users
        )
        assert (
            sum(
                credential.force_change
                for credential in session.exec(select(LocalCredential)).all()
            )
            == 6
        )
        role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
        assignment = session.exec(
            select(UserCentreRole).where(UserCentreRole.user_id == user_id)
        ).one()
        assert assignment.role_id == role.id and assignment.centre_id is None
        entries = {
            (entry.source.source_table, entry.source.source_primary_key): entry
            for entry in ledger.entries
        }
        assert entries[("configmgmt_sotsuser_groups", 1)].disposition is Disposition.TRANSFORMED
        assert (
            entries[("configmgmt_sotsuser_user_permissions", 1)].disposition
            is Disposition.TRANSFORMED
        )
        report_text = (tmp_path / "identity-reconciliation.json").read_text()
        assert "synthetic_operator" not in report_text
        report = json.loads(report_text)
        assert report["counts"]["users"] == 7
        assert report["counts"]["role_assignments"] == 4
        assert report["counts"]["role_assignments_blocked"] == 3
        assert report["counts"]["identity_accounts"] == 7
    engine.dispose()


def test_identity_stage_applies_custom_role_and_deactivate_decisions(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    encoded = "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w="
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute("DELETE FROM configmgmt_sotsuser_user_permissions WHERE sotsuser_id=1")
        source.execute(
            "UPDATE configmgmt_sotsuser SET password=?, is_superuser=0 WHERE id=1",
            (encoded,),
        )
        source.execute(
            "INSERT INTO configmgmt_sotsuser("
            "id,password,last_login,is_superuser,username,first_name,last_name,"
            "email,is_staff,is_active,date_joined,designation,centre_id,"
            "must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                2,
                encoded,
                None,
                0,
                "reviewed_deactivate",
                "Reviewed",
                "Deactivate",
                "deactivate@example.invalid",
                0,
                1,
                "2024-01-01T00:00:00+00:00",
                None,
                10,
                0,
            ),
        )
        source.execute(
            "INSERT INTO configmgmt_sotsuser_user_permissions("
            "id,sotsuser_id,permission_id) VALUES (?,?,?)",
            (2, 2, 1),
        )
    with fixture.connect() as source, Session(engine) as session:
        ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
        bundle = MappingBundle.load(source_connection=source)
        known_issues = identity_decision_issues(source, bundle)
        migrate_issue = next(
            issue
            for issue in known_issues
            if issue.source_ref.source_primary_key == 1 and issue.kind == "unknown_group"
        )
        deactivate_issue = next(
            issue
            for issue in known_issues
            if issue.source_ref.source_primary_key == 2 and issue.kind == "direct_permission"
        )
        decisions = (
            {
                "issue_id": migrate_issue.issue_id,
                "resolution": "MIGRATE",
                "approved_role": "DATA_ENTRY",
                "selected_centre_id": "10",
                "expires_at": "2025-01-31",
            },
            {"issue_id": deactivate_issue.issue_id, "resolution": "DEACTIVATE"},
        )
        session.add(
            Centre(
                id=str(source_to_target_id("legacy-django", "configmgmt_centre", 10)),
                name="Example Centre",
                code="EXAMPLE10",
            )
        )
        session.commit()
        context = MigrationContext(
            "legacy-django", session, tmp_path, ledger, mapping_bundle=bundle, decisions=decisions
        )
        result = migrate_identities(context, source)
        assert result.status is RunStatus.SUCCEEDED
        users = session.exec(select(User)).all()
        assert len(users) == 2
        deactivated_id = str(source_to_target_id("legacy-django", "configmgmt_sotsuser", 2))
        assert session.get(User, deactivated_id).is_active is False
        role = session.exec(select(RoleModel).where(RoleModel.name == "DATA_ENTRY")).one()
        assignment = session.exec(select(UserCentreRole)).one()
        assert assignment.role_id == role.id
        assert assignment.centre_id == str(
            source_to_target_id("legacy-django", "configmgmt_centre", 10)
        )
        assert assignment.expires_at.isoformat() == "2025-01-31T23:59:59.999999+00:00"
        entries = {
            (entry.source.source_table, entry.source.source_primary_key): entry
            for entry in ledger.entries
        }
        assert entries[("configmgmt_sotsuser_groups", 1)].disposition is Disposition.TRANSFORMED
        assert (
            entries[("configmgmt_sotsuser_user_permissions", 2)].disposition
            is Disposition.ARCHIVED_EXCEPTION
        )
        report = json.loads((tmp_path / "identity-reconciliation.json").read_text())
        assert report["counts"]["users"] == 2
        assert report["counts"]["credentials"] == 2
        assert report["counts"]["role_assignments"] == 1
        assert report["counts"]["role_assignments_blocked"] == 1
    engine.dispose()


def test_identity_stage_quarantines_casefold_username_collision(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    encoded = "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w="
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute(
            "UPDATE configmgmt_sotsuser SET is_superuser=1, password=? WHERE id=1",
            (encoded,),
        )
        source.execute(
            "INSERT INTO configmgmt_sotsuser("
            "id,password,last_login,is_superuser,username,first_name,last_name,"
            "email,is_staff,is_active,date_joined,designation,centre_id,"
            "must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                2,
                encoded,
                None,
                1,
                "SYNTHETIC_OPERATOR",
                "Duplicate",
                "User",
                "duplicate@example.invalid",
                0,
                1,
                "2024-01-01T00:00:00+00:00",
                None,
                10,
                0,
            ),
        )
    with fixture.connect() as source, Session(engine) as session:
        ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
        context = MigrationContext("legacy-django", session, tmp_path, ledger)
        result = migrate_identities(context, source)
        assert result.status is RunStatus.BLOCKED
        assert any(issue.kind == "identity_collision" for issue in context.issues)
        entries = {
            (entry.source.source_table, entry.source.source_primary_key): entry
            for entry in ledger.entries
        }
        assert entries[("configmgmt_sotsuser", 2)].disposition is Disposition.QUARANTINED
    engine.dispose()


def test_identity_preflight_reserves_reviewed_role_identity(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    encoded = "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w="
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute(
            "UPDATE configmgmt_sotsuser SET password=?, is_superuser=0, centre_id=? WHERE id=1",
            (encoded, None),
        )
        source.execute(
            "INSERT INTO configmgmt_sotsuser("
            "id,password,last_login,is_superuser,username,first_name,last_name,"
            "email,is_staff,is_active,date_joined,designation,centre_id,"
            "must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                2,
                encoded,
                None,
                1,
                "SYNTHETIC_OPERATOR",
                "Duplicate",
                "User",
                "duplicate@example.invalid",
                0,
                1,
                "2024-01-01T00:00:00+00:00",
                None,
                10,
                0,
            ),
        )
    with fixture.connect() as source:
        issues = identity_decision_issues(source, MappingBundle.load(source_connection=source))
    assert any(
        issue.source_ref.source_primary_key == 1 and issue.kind == "direct_permission"
        for issue in issues
    )
    collisions = [issue for issue in issues if issue.kind == "identity_collision"]
    assert len(collisions) == 1
    assert collisions[0].source_ref.source_primary_key == 2
    assert collisions[0].dependent_row_ids == (1,)


def test_identity_stage_honours_archived_collision_after_archived_role(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    encoded = "pbkdf2_sha256$210000$fixture-salt$Sj4Y6L+GEa6pFjjh/IwgBJ3fvODm+EERg7zqnUomS7w="
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute(
            "UPDATE configmgmt_sotsuser SET password=?, is_superuser=0, centre_id=? WHERE id=1",
            (encoded, None),
        )
        source.execute(
            "INSERT INTO configmgmt_sotsuser("
            "id,password,last_login,is_superuser,username,first_name,last_name,"
            "email,is_staff,is_active,date_joined,designation,centre_id,"
            "must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                2,
                encoded,
                None,
                1,
                "SYNTHETIC_OPERATOR",
                "Duplicate",
                "User",
                "duplicate@example.invalid",
                0,
                1,
                "2024-01-01T00:00:00+00:00",
                None,
                10,
                0,
            ),
        )
    with fixture.connect() as source, Session(engine) as session:
        ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
        bundle = MappingBundle.load(source_connection=source)
        known_issues = identity_decision_issues(source, bundle)
        decisions = tuple(
            {"issue_id": issue.issue_id, "resolution": "ARCHIVE"}
            for issue in known_issues
            if issue.source_ref.source_primary_key in {1, 2}
        )
        context = MigrationContext(
            "legacy-django", session, tmp_path, ledger, mapping_bundle=bundle, decisions=decisions
        )
        result = migrate_identities(context, source)
        assert result.status is RunStatus.SUCCEEDED
        assert sum(issue.kind == "identity_collision" for issue in context.issues) == 1
        entries = {
            (entry.source.source_table, entry.source.source_primary_key): entry
            for entry in ledger.entries
        }
        assert entries[("configmgmt_sotsuser", 2)].disposition is Disposition.ARCHIVED_EXCEPTION
        report = json.loads((tmp_path / "identity-reconciliation.json").read_text())
        assert report["counts"]["users_archived"] == 2
    engine.dispose()


def test_invalid_identity_archive_carries_dependent_evidence(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    with closing(sqlite3.connect(fixture.database_path)) as source, source:
        source.execute(
            "UPDATE configmgmt_sotsuser SET password=?, is_superuser=1 WHERE id=1",
            ("not-a-django-hash",),
        )
    with fixture.connect() as source, Session(engine) as session:
        ledger = DispositionLedger(expected_sources=_stage_sources(source, SourceConfig()))
        context = MigrationContext("legacy-django", session, tmp_path, ledger)
        bundle = MappingBundle.load(source_connection=source)
        issue = next(
            item
            for item in identity_decision_issues(source, bundle)
            if item.kind == "identity_invalid"
        )
        context.decisions = ({"issue_id": issue.issue_id, "resolution": "ARCHIVE"},)
        result = migrate_identities(context, source)
        assert result.status is RunStatus.SUCCEEDED
        assert issue.dependent_row_ids == (
            "configmgmt_sotsuser_groups:1",
            "configmgmt_sotsuser_user_permissions:1",
        )
        entries = {
            (entry.source.source_table, entry.source.source_primary_key): entry
            for entry in ledger.entries
        }
        assert (
            entries[("configmgmt_sotsuser_groups", 1)].disposition is Disposition.ARCHIVED_EXCEPTION
        )
        assert (
            entries[("configmgmt_sotsuser_user_permissions", 1)].disposition
            is Disposition.ARCHIVED_EXCEPTION
        )
        report = json.loads((tmp_path / "identity-reconciliation.json").read_text())
        assert report["counts"]["users_archived"] == 1
    engine.dispose()


def test_identity_stage_does_not_import_django_session(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    with fixture.connect() as source, Session(engine) as session:
        context = MigrationContext("legacy-django", session, tmp_path, None)
        migrate_identities(context, source)
        assert not session.exec(select(AuthSession)).all()
    engine.dispose()
