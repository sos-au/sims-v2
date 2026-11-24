"""Card permission split: print per output, QR reset, and creation without a QR code."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.role_enum import PERMISSIONS, ROLE_PERMISSIONS, Role, permission_id
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services.privileged_assurance import PRIVILEGED_PERMISSIONS
from app.services.qr_credentials import issue_qr_credential
from app.tests.test_qr_credentials import _make_sevadar

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"
NEW_CODES = {"id_cards.print.pdf", "id_cards.print.badgy", "qr_credential.reset"}
CHANGED_DESCRIPTIONS = (
    "id_cards.revoke",
    "id_cards.write",
    "id_cards.placeholder_photo.approve",
)


def test_new_card_permissions_exist_with_plain_descriptions() -> None:
    assert PERMISSIONS["id_cards.print.pdf"] == "Print ID cards as PDF"
    assert PERMISSIONS["id_cards.print.badgy"] == "Print ID cards for Badgy"
    assert PERMISSIONS["qr_credential.reset"] == "Reset a sevadar's QR code and undo a reset"
    assert (
        PERMISSIONS["id_cards.revoke"]
        == "Revoke an ID card, reinstate a revoked card, or issue a new card"
    )
    assert PERMISSIONS["id_cards.write"] == "Mark ID cards printed and record handover"
    assert PERMISSIONS["id_cards.placeholder_photo.approve"] == (
        "Print ID cards with a placeholder photo when the profile has no photo"
    )
    assert "qr_credential.write" not in PERMISSIONS


def test_admins_and_coordinators_get_print_and_reset() -> None:
    for role in (Role.CENTRE_ADMIN, Role.COORDINATOR):
        assert NEW_CODES <= ROLE_PERMISSIONS[role]
    assert NEW_CODES <= ROLE_PERMISSIONS[Role.NATIONAL_ADMIN]
    for role in (Role.VIEWER, Role.NATIONAL_VIEWER):
        assert not NEW_CODES & ROLE_PERMISSIONS[role]


def test_qr_reset_is_privileged() -> None:
    assert "qr_credential.reset" in PRIVILEGED_PERMISSIONS
    assert "qr_credential.write" not in PRIVILEGED_PERMISSIONS


def _user_with_codes(session: Session, name: str, codes: set[str]) -> tuple[User, Centre]:
    centre = session.exec(select(Centre)).first() or Centre(
        name="Melbourne", code="MEL", state="VIC"
    )
    session.add(centre)
    session.flush()
    role = RoleModel(name=f"custom-{name}", label=name, owner_centre_id=centre.id)
    user = User(username=name, email=f"{name}@sims.org.au")
    session.add_all([role, user])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    session.refresh(user)
    return user, centre


def test_create_sevadar_needs_sevadar_write_only(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "creator", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    for path in ("/sevadars", "/sevadars/register"):
        assert authz_client.post(f"{API}{path}", json={"centre_id": centre.id}).status_code != 403

    other, _ = _user_with_codes(session, "reader", {"sevadar.read", "qr_credential.reset"})
    authz_client.set_user(other)
    for path in ("/sevadars", "/sevadars/register"):
        assert authz_client.post(f"{API}{path}", json={"centre_id": centre.id}).status_code == 403


@pytest.mark.parametrize(
    ("path", "needed"),
    [("/paper-print", "id_cards.print.pdf"), ("/badgy-print", "id_cards.print.badgy")],
)
def test_print_routes_need_their_own_permission(
    authz_client, session: Session, path: str, needed: str
) -> None:
    writer, centre = _user_with_codes(session, "writer", {"id_cards.write"})
    body = {"centre_id": centre.id, "sevadar_ids": ["missing"]}
    authz_client.set_user(writer)
    assert authz_client.post(f"{API}/id-cards{path}", json=body).status_code == 403

    printer, _ = _user_with_codes(session, "printer", {needed})
    authz_client.set_user(printer)
    assert authz_client.post(f"{API}/id-cards{path}", json=body).status_code != 403

    other = "id_cards.print.badgy" if needed.endswith("pdf") else "id_cards.print.pdf"
    wrong, _ = _user_with_codes(session, "wrongprinter", {other})
    authz_client.set_user(wrong)
    assert authz_client.post(f"{API}/id-cards{path}", json=body).status_code == 403


def test_qr_routes_need_reset_permission_not_sevadar_write(authz_client, session: Session) -> None:
    resetter, centre = _user_with_codes(
        session, "resetter", {"sevadar.read", "qr_credential.reset"}
    )
    sevadar = _make_sevadar(session, centre.id)
    issue_qr_credential(session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id="test-actor")
    session.commit()
    base = f"{API}/sevadars/{sevadar.id}/qr-code"

    authz_client.set_user(resetter)
    assert (
        authz_client.post(f"{base}/regenerate", json={"reason_code": "CARD_LOST"}).status_code
        == 200
    )
    assert authz_client.post(f"{base}/revert").status_code == 200

    editor, _ = _user_with_codes(session, "editor", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(editor)
    for action in ("regenerate", "revert"):
        body = {"reason_code": "CARD_LOST"}
        assert authz_client.post(f"{base}/{action}", json=body).status_code == 403


def _alembic(db_url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous


def _insert_role(connection, name: str, codes: list[str]) -> None:
    role_id = f"role-{name}"
    connection.execute(
        text(
            "INSERT INTO role (id, name, is_default, is_national, is_system, is_active, "
            "version, owner_centre_id, created_at, updated_at) VALUES (:id, :name, 0, 0, 0, 1, "
            "1, 'centre-x', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": role_id, "name": name},
    )
    for code in codes:
        connection.execute(
            text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
            {"r": role_id, "p": permission_id(code)},
        )


def _ensure_legacy_permission(connection) -> None:
    # Fresh databases seed permissions from the current catalogue, which no longer
    # lists the deleted code; databases that predate 0143 still hold it.
    connection.execute(
        text(
            "INSERT OR IGNORE INTO permission (id, code, module, description, created_at, "
            "updated_at) VALUES (:id, 'qr_credential.write', 'qr_credential', :d, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {
            "id": permission_id("qr_credential.write"),
            "d": "Issue, replace and revoke QR credentials",
        },
    )


def _codes_for(connection, role_name: str) -> set[str]:
    return set(
        connection.execute(
            text(
                "SELECT p.code FROM role_permission rp JOIN role r ON r.id = rp.role_id "
                "JOIN permission p ON p.id = rp.permission_id WHERE r.name = :n"
            ),
            {"n": role_name},
        ).scalars()
    )


def _permission_codes(connection) -> set[str]:
    return set(connection.execute(text("SELECT code FROM permission")).scalars())


@pytest.mark.migration
def test_migration_copies_role_grants(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # alembic's env.py calls fileConfig, which resets handlers and hides the log records.
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'cards.db'}"
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO centre (id, name, code, state, centre_type, timezone, is_active, "
                    "topology_version, created_at, updated_at) VALUES ('centre-x', 'Test Centre', "
                    "'TCX', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
                    "CURRENT_TIMESTAMP)"
                )
            )
            _ensure_legacy_permission(connection)
            _insert_role(connection, "Printer", ["id_cards.write", "qr_credential.write"])
            _insert_role(connection, "QrOnly", ["qr_credential.write"])
            _insert_role(connection, "Both", ["qr_credential.write", "sevadar.write"])
            _insert_role(connection, "Plain", ["sevadar.read"])
        old_links = _legacy_qr_links(engine)

        with caplog.at_level(logging.WARNING, logger="alembic.0143"):
            _alembic(db_url, "upgrade", "0143_canonical_card_id")
        records = [r for r in caplog.records if r.name == "alembic.0143"]
        assert records
        assert all(r.levelno == logging.WARNING for r in records)
        logged = " ".join(r.getMessage() for r in records)
        assert "QrOnly" in logged and "Printer" in logged
        assert "Both" not in logged and "Plain" not in logged

        with engine.connect() as connection:
            assert _codes_for(connection, "Printer") >= NEW_CODES
            assert _codes_for(connection, "QrOnly") == {"qr_credential.reset"}
            assert _codes_for(connection, "Plain") == {"sevadar.read"}
            assert "qr_credential.write" not in _permission_codes(connection)
            assert not connection.execute(
                text("SELECT 1 FROM role_permission WHERE permission_id = :p"),
                {"p": permission_id("qr_credential.write")},
            ).first()
            for code in (*NEW_CODES, *CHANGED_DESCRIPTIONS):
                description = connection.execute(
                    text("SELECT description FROM permission WHERE code = :c"), {"c": code}
                ).scalar_one()
                assert description == PERMISSIONS[code]

        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            assert not NEW_CODES & _permission_codes(connection)
            assert "qr_credential.write" in _permission_codes(connection)
            assert _legacy_qr_links(engine) == old_links
    finally:
        engine.dispose()


def _legacy_qr_links(engine) -> set[tuple[str, str]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT r.name, p.code FROM role_permission rp "
                "JOIN role r ON r.id = rp.role_id JOIN permission p ON p.id = rp.permission_id "
                "WHERE p.code = 'qr_credential.write' AND r.name IN ('Printer','QrOnly','Both')"
            )
        ).all()
    return {(name, code) for name, code in rows}
