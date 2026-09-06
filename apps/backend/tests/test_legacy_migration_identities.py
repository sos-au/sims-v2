from __future__ import annotations

import base64
import hashlib
import hmac
import sqlite3
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine, select

from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.runner import initialise_target
from app.legacy_migration.stages.identities import parse_django_pbkdf2, migrate_identities
from app.legacy_migration.types import RunStatus
from app.models.user import AuthSession, IdentityAccount, LocalCredential, User
from app.services import local_auth
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def _django_check_password(password: str, encoded: str) -> bool:
    algorithm, iteration_text, salt, digest = encoded.split("$", 3)
    if algorithm != "pbkdf2_sha256":
        return False
    calculated = base64.b64encode(
        hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iteration_text))
    ).decode()
    return hmac.compare_digest(calculated, digest)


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

    assert _django_check_password("legacy fixture pass", encoded)
    assert not _django_check_password("wrong password", encoded)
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
    password = "legacy fixture pass"
    salt = "fixture-salt"
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 210_000)
    with sqlite3.connect(fixture.database_path) as source:
        source.execute(
            "UPDATE configmgmt_sotsuser SET password=?, must_change_password=1, is_superuser=1 WHERE id=1",
            (f"pbkdf2_sha256$210000${salt}${base64.b64encode(digest).decode()}",),
        )

    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    with fixture.connect() as source, Session(engine) as session:
        context = MigrationContext("legacy-django", session, tmp_path, None)
        result = migrate_identities(context, source)
        assert result.status is RunStatus.SUCCEEDED
        user_id = str(source_to_target_id("legacy-django", "configmgmt_sotsuser", 1))
        user = session.get(User, user_id)
        assert user is not None and user.is_active
        credential = session.exec(select(LocalCredential).where(LocalCredential.user_id == user_id)).one()
        assert credential.force_change is True
        assert local_auth.verify_password(password, credential)
        assert session.exec(select(IdentityAccount).where(IdentityAccount.user_id == user_id)).one()
        assert session.exec(select(LocalCredential).where(LocalCredential.user_id == user_id)).one()
        assert session.exec(select(User).where(User.username == "synthetic_operator")).one()
        assert result.processed >= 1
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
