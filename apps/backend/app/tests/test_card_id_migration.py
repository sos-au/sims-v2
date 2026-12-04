"""Migration 0143 fills sevadar.card_id from v1 values and card rows."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.identifier_alias import ExternalIdentifierAlias
from app.models.role_enum import permission_id
from app.tests.test_card_permissions import _alembic

pytestmark = [pytest.mark.unit, pytest.mark.migration]
PRINT_EVENT_COLUMNS = {
    "print_format",
    "same_qr_code",
    "reason_code",
    "from_status",
    "qr_credential_id",
}


def _seed(connection, key: str, *, first: str, v1_card: str | None, codes: list[str]) -> None:
    connection.execute(
        text(
            "INSERT INTO sangat (id, centre_id, first_name, last_name, gender, status, "
            "created_at, updated_at) VALUES (:p, 'c1', :first, 'Test', 'FEMALE', 'ACTIVE', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"p": f"p-{key}", "first": first},
    )
    connection.execute(
        text(
            "INSERT INTO sevadar (id, sangat_id, simsv1_card_id, status, is_initiated, "
            "induction_completed, profile_kind, created_at, updated_at) VALUES (:s, :p, :v1, "
            "'Active', 0, 0, 'PERMANENT', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"s": f"s-{key}", "p": f"p-{key}", "v1": v1_card},
    )
    for index, code in enumerate(codes):
        connection.execute(
            text(
                "INSERT INTO id_card (id, centre_id, sevadar_id, card_code, status, issued_at, "
                "created_at, updated_at) VALUES (:id, 'c1', :s, :code, 'DRAFT', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": f"card-{key}-{index}", "s": f"s-{key}", "code": code},
        )


def _card_ids(connection) -> dict[str, str | None]:
    return dict(connection.execute(text("SELECT id, card_id FROM sevadar")).all())


def test_upgrade_fills_card_ids_and_logs_conflicts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'ids.db'}"
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO centre (id, name, code, state, centre_type, timezone, "
                    "is_active, topology_version, created_at, updated_at) VALUES ('c1', 'Mel', "
                    "'MEL', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
                    "CURRENT_TIMESTAMP)"
                )
            )
            _seed(connection, "v1", first="Vee", v1_card="36914", codes=[])
            _seed(connection, "v2", first="Vtwo", v1_card=None, codes=["3000425"])
            _seed(connection, "n99", first="Nine", v1_card="996914", codes=[])
            _seed(connection, "d1", first="Dupa", v1_card="38000", codes=[])
            _seed(connection, "d2", first="Dupb", v1_card="38000", codes=[])
            _seed(connection, "diff", first="Diff", v1_card="31234", codes=["1234"])
            _seed(connection, "mixed", first="Mixed", v1_card=None, codes=["3000001", "3000002"])
            _seed(connection, "none", first="None", v1_card=None, codes=[])
            connection.execute(
                text(
                    "INSERT INTO external_identifier_alias (id, source_system, namespace, "
                    "identifier_type, entity_type, external_id, entity_uuid, valid_from, "
                    "provenance, created_at, updated_at) VALUES ('a1', 'sims', 'MEL', "
                    "'HUMAN_REF', 'sevadar', 'SVD-MEL-000009', 's-d1', CURRENT_TIMESTAMP, "
                    "'{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        with caplog.at_level(logging.WARNING, logger="alembic.0143"):
            _alembic(db_url, "upgrade", "0143_canonical_card_id")

        with engine.connect() as connection:
            assert _card_ids(connection) == {
                "s-v1": "36914",
                "s-v2": "3000425",
                "s-n99": None,
                "s-d1": None,
                "s-d2": None,
                "s-diff": "31234",
                "s-mixed": None,
                "s-none": None,
            }
        logged = [r.getMessage() for r in caplog.records if r.name == "alembic.0143"]
        text_log = "\n".join(logged)
        assert "Nine" in text_log and "s-n99" in text_log
        assert "Dupa" in text_log and "Dupb" in text_log and "SVD-MEL-000009" in text_log
        assert "Diff" in text_log and "s-diff" in text_log and "'1234'" in text_log
        assert "Mixed" in text_log and "s-mixed" in text_log
        assert "Vee" not in text_log and "Vtwo" not in text_log

        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            columns = {row[1] for row in connection.execute(text("PRAGMA table_info(sevadar)"))}
            assert "card_id" not in columns
    finally:
        engine.dispose()


def _insert_centre(connection) -> None:
    connection.execute(
        text(
            "INSERT INTO centre (id, name, code, state, centre_type, timezone, "
            "is_active, topology_version, created_at, updated_at) VALUES ('c1', 'Mel', "
            "'MEL', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)"
        )
    )


def test_migration_creates_draft_rows_for_existing_sevadars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'drafts.db'}"
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.begin() as connection:
            _insert_centre(connection)
            _seed(connection, "fresh", first="Fresh", v1_card="36914", codes=[])
            _seed(connection, "owned", first="Owned", v1_card="38000", codes=["38000"])
            _seed(connection, "nocard", first="Nocard", v1_card="99123", codes=[])
            _seed(connection, "printed", first="Printed", v1_card="39500", codes=[])
            connection.execute(
                text(
                    "INSERT INTO qr_credential (id, sevadar_id, centre_id, token_digest, kind, "
                    "status, issued_at, active_key, created_at, updated_at) VALUES ('q1', "
                    "'s-fresh', 'c1', 'digest-1', 'OPAQUE', 'ACTIVE', CURRENT_TIMESTAMP, "
                    "'s-fresh', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        _alembic(db_url, "upgrade", "0143_canonical_card_id")

        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT c.sevadar_id, s.card_id, c.status, c.centre_id, c.qr_credential_id, "
                    "c.active_key, c.created_by, c.updated_by FROM id_card c "
                    "JOIN sevadar s ON s.id = c.sevadar_id "
                    "WHERE c.sevadar_id = 's-fresh' ORDER BY c.sevadar_id"
                )
            ).all()
            assert [tuple(r) for r in rows] == [
                ("s-fresh", "36914", "DRAFT", "c1", "q1", "s-fresh", "system", "system"),
            ]
            fresh = connection.execute(
                text("SELECT id, comments FROM id_card WHERE sevadar_id = 's-fresh'")
            ).one()
            assert fresh.comments is None
            events = connection.execute(
                text("SELECT event_type, source FROM id_card_event WHERE id_card_id = :i"),
                {"i": fresh.id},
            ).all()
            assert [tuple(e) for e in events] == [("ISSUED", "MIGRATION")]
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM id_card WHERE comments IS NOT NULL")
                ).scalar_one()
                == 0
            )

        with engine.begin() as connection:
            printed_card = connection.execute(
                text("SELECT id FROM id_card WHERE sevadar_id = 's-printed'")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO id_card_batch (id, centre_id, batch_number, status, "
                    "output_format, item_count, warning_count, created_at, updated_at) VALUES "
                    "('b1', 'c1', 'B-1', 'OUTPUT_GENERATED', 'PAPER_PDF', 1, 0, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO id_card_batch_item (id, batch_id, card_id, sevadar_id, "
                    "print_order, validation_state, photo_source, created_at, updated_at) VALUES "
                    "('bi1', 'b1', :card, 's-printed', 1, 'OK', 'PHOTO', CURRENT_TIMESTAMP, "
                    "CURRENT_TIMESTAMP)"
                ),
                {"card": printed_card},
            )

        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            left = connection.execute(text("SELECT sevadar_id FROM id_card")).scalars().all()
            assert sorted(left) == ["s-owned", "s-printed"]
            assert connection.execute(text("SELECT COUNT(*) FROM id_card_event")).scalar() == 1
    finally:
        engine.dispose()


def _insert_alias(connection, alias_id: str, identifier_type: str) -> None:
    connection.execute(
        text(
            "INSERT INTO external_identifier_alias (id, source_system, namespace, "
            "identifier_type, entity_type, external_id, entity_uuid, valid_from, "
            "provenance, created_at, updated_at) VALUES (:id, 'sims', 'MEL', :t, 'sevadar', "
            ":id, 's-v1', CURRENT_TIMESTAMP, '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": alias_id, "t": identifier_type},
    )


def _insert_card(connection, card_id: str, sevadar_id: str) -> None:
    connection.execute(
        text(
            "INSERT INTO id_card (id, centre_id, sevadar_id, status, issued_at, created_at, "
            "updated_at) VALUES (:id, 'c1', :s, 'DRAFT', CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": card_id, "s": sevadar_id},
    )


def _columns(connection, table: str) -> set[str]:
    return {row[1] for row in connection.execute(text(f"PRAGMA table_info({table})"))}


def _table_sql(connection, name: str) -> str:
    return connection.execute(
        text("SELECT sql FROM sqlite_master WHERE name = :n"), {"n": name}
    ).scalar_one()


def _prepare_v0140(db_url: str) -> None:
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    try:
        with engine.begin() as connection:
            _insert_centre(connection)
            _seed(connection, "v1", first="Vee", v1_card="36914", codes=[])
            connection.execute(
                text("UPDATE sevadar SET simsv1_sevadar_id = 6914 WHERE id = 's-v1'")
            )
            _seed(connection, "nocard", first="Nocard", v1_card=None, codes=[])
            for alias_id, kind in (
                ("a-num", "CARD_NUMBER"),
                ("a-dig", "CARD_CODE_DIGEST"),
                ("a-code", "CARD_CODE"),
                ("a-low", "card_number"),
                ("a-ref", "HUMAN_REF"),
                ("a-leg", "LEGACY"),
                ("a-home", "HOME_SEVADAR"),
            ):
                _insert_alias(connection, alias_id, kind)
    finally:
        engine.dispose()


def _open(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def test_upgrade_drops_old_card_storage_and_allows_two_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'drop.db'}"
    _prepare_v0140(db_url)
    _alembic(db_url, "upgrade", "0143_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            assert "simsv1_card_id" not in _columns(connection, "sevadar")
            assert "card_code" not in _columns(connection, "id_card")
            assert "id_qr_code" in _columns(connection, "qr_credential")
            assert "token_digest" not in _columns(connection, "qr_credential")
            assert "uq_qr_credential_centre_code" in _table_sql(connection, "qr_credential")
            assert PRINT_EVENT_COLUMNS <= _columns(connection, "id_card_event")
            assert "reason VARCHAR(2000)" in _table_sql(connection, "id_card_event")
            assert _table_sql(connection, "trg_id_card_event_no_update")
            kinds = sorted(
                connection.execute(
                    text("SELECT identifier_type FROM external_identifier_alias")
                ).scalars()
            )
            assert kinds == ["HOME_SEVADAR", "HUMAN_REF", "LEGACY"]
            _insert_card(connection, "extra-1", "s-v1")
            _insert_card(connection, "extra-2", "s-v1")
            with Session(connection) as orm_session:
                loaded = orm_session.exec(select(ExternalIdentifierAlias)).all()
            assert len(loaded) == 3
            count = connection.execute(
                text("SELECT COUNT(*) FROM id_card WHERE sevadar_id = 's-v1'")
            ).scalar_one()
            assert count == 3
    finally:
        engine.dispose()


def test_downgrade_restores_old_card_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'down.db'}"
    _prepare_v0140(db_url)
    _alembic(db_url, "upgrade", "0143_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_card(connection, "extra-v1", "s-v1")
            _insert_card(connection, "extra-nocard", "s-nocard")
        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            assert "card_id" not in _columns(connection, "sevadar")
            assert (
                connection.execute(
                    text("SELECT simsv1_card_id FROM sevadar WHERE id = 's-v1'")
                ).scalar_one()
                == "36914"
            )
            assert (
                connection.execute(
                    text("SELECT simsv1_card_id FROM sevadar WHERE id = 's-nocard'")
                ).scalar_one()
                is None
            )
            codes = dict(
                connection.execute(text("SELECT sevadar_id, card_code FROM id_card")).all()
            )
            assert codes["s-v1"] == "36914"
            assert codes["s-nocard"] == "extra-nocard"
            assert "uq_id_card_centre_code" in _table_sql(connection, "id_card")
            assert _table_sql(connection, "ix_id_card_card_code")
            assert _table_sql(connection, "ix_sevadar_simsv1_card_id")
            assert "token_digest" in _columns(connection, "qr_credential")
            assert "id_qr_code" not in _columns(connection, "qr_credential")
            assert "uq_qr_credential_centre_digest" in _table_sql(connection, "qr_credential")
            assert _table_sql(connection, "ix_qr_credential_token_digest")
            assert not PRINT_EVENT_COLUMNS & _columns(connection, "id_card_event")
            assert "reason VARCHAR(500)" in _table_sql(connection, "id_card_event")
            assert _table_sql(connection, "trg_id_card_event_no_update")
            assert _table_sql(connection, "trg_id_card_event_no_delete")
    finally:
        engine.dispose()


def test_downgrade_skips_unique_constraint_when_codes_repeat(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'dup.db'}"
    _prepare_v0140(db_url)
    _alembic(db_url, "upgrade", "0143_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_card(connection, "extra-1", "s-v1")
            _insert_card(connection, "extra-2", "s-v1")
        with caplog.at_level(logging.WARNING, logger="alembic.0143"):
            _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            codes = connection.execute(
                text("SELECT card_code FROM id_card WHERE sevadar_id = 's-v1'")
            ).scalars()
            assert list(codes) == ["36914", "36914"]
            assert "uq_id_card_centre_code" not in _table_sql(connection, "id_card")
        assert any("uq_id_card_centre_code" in r.getMessage() for r in caplog.records)
    finally:
        engine.dispose()


def test_upgrade_names_each_sevadar_left_without_a_card_row(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'rowless.db'}"
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_centre(connection)
            _seed(connection, "taken", first="Taken", v1_card="40000", codes=[])
            _seed(connection, "holder", first="Holder", v1_card="41000", codes=["40000"])

        with caplog.at_level(logging.WARNING, logger="alembic.0143"):
            _alembic(db_url, "upgrade", "0143_canonical_card_id")

        with engine.connect() as connection:
            assert _card_ids(connection) == {"s-taken": "40000", "s-holder": "41000"}
            rows = connection.execute(text("SELECT sevadar_id FROM id_card")).scalars().all()
            assert rows == ["s-holder"]
        logged = [r.getMessage() for r in caplog.records if r.name == "alembic.0143"]
        rowless = [line for line in logged if "no card row" in line]
        assert len(rowless) == 1
        assert "Taken" in rowless[0] and "s-taken" in rowless[0] and "40000" in rowless[0]
    finally:
        engine.dispose()


EVENT_TRIGGER_NAMES = {"trg_id_card_event_no_update", "trg_id_card_event_no_delete"}
# The values the code before 0143 can read.
OLD_CARD_STATUSES = {"DRAFT", "PRINTED", "ACTIVE", "DAMAGED", "REVOKED", "RETURNED"}
OLD_EVENT_TYPES = {
    "ISSUED",
    "MARKED_PRINTED",
    "HANDED_OVER",
    "REVOKED",
    "RETURNED",
    "DAMAGED",
    "COMMENT",
}


def _event_triggers(connection) -> set[str]:
    return set(
        connection.execute(
            text(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                "AND tbl_name = 'id_card_event'"
            )
        ).scalars()
    )


def _use_cards_after_upgrade(engine) -> None:
    """What a few days of use do: reset, undo, revoke, issue new, and a print mark."""
    from app.models.id_card import (
        CardLifecycleRequest,
        IdCard,
        IdCardStatus,
        IdCardTransition,
        PrintFormat,
        QrResetReason,
        QrResetRequest,
        QrResetUndoRequest,
    )
    from app.models.user import Role, User, UserCentreRole
    from app.services.card_lifecycle import reset_card_qr, undo_card_qr_reset
    from app.services.card_revocation import issue_new_card
    from app.services.id_cards import transition_id_card

    with Session(engine) as db:
        db.add(User(id="u-op", username="operator"))
        admin = db.exec(select(Role).where(Role.name == "NATIONAL_ADMIN")).one()
        db.add(UserCentreRole(user_id="u-op", role_id=admin.id, centre_id=None))
        db.commit()
        card = db.exec(select(IdCard).where(IdCard.sevadar_id == "s-use")).one()
        reset_card_qr(
            db,
            sevadar_id="s-use",
            body=QrResetRequest(reason_code=QrResetReason.CARD_LOST),
            actor_id="u-op",
        )
        db.commit()
        undo_card_qr_reset(db, sevadar_id="s-use", body=QrResetUndoRequest(), actor_id="u-op")
        db.commit()
        revoke = IdCardTransition(to_status=IdCardStatus.REVOKED, reason="Found by a stranger")
        transition_id_card(db, card_id=card.id, body=revoke, actor_id="u-op", allow_revoke=True)
        issue_new_card(
            db, card_id=card.id, body=CardLifecycleRequest(reason="New card"), actor_id="u-op"
        )
        db.commit()
        printed = db.exec(select(IdCard).where(IdCard.sevadar_id == "s-printed")).one()
        mark = IdCardTransition(to_status=IdCardStatus.PRINTED, print_format=PrintFormat.PDF)
        transition_id_card(db, card_id=printed.id, body=mark, actor_id="u-op", allow_revoke=False)


def _prepare_used_database(db_url: str):
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = _open(db_url)
    with engine.begin() as connection:
        _insert_centre(connection)
        _seed(connection, "use", first="Usha", v1_card="36914", codes=[])
        _seed(connection, "printed", first="Prem", v1_card="39500", codes=[])
        _seed(connection, "fresh", first="Fresh", v1_card="38000", codes=[])
        connection.execute(
            text(
                "UPDATE sevadar SET simsv1_sevadar_id = CAST(simsv1_card_id AS INTEGER) "
                "WHERE simsv1_card_id IS NOT NULL"
            )
        )
        connection.execute(
            text(
                "INSERT INTO qr_credential (id, sevadar_id, centre_id, token_digest, kind, "
                "status, issued_at, active_key, created_at, updated_at) VALUES ('q-use', "
                "'s-use', 'c1', 'digest-use', 'OPAQUE', 'ACTIVE', CURRENT_TIMESTAMP, "
                "'s-use', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
    _alembic(db_url, "upgrade", "0143_canonical_card_id")
    # The ORM and services match the head schema, so the use runs at head.
    _alembic(db_url, "upgrade", "head")
    _use_cards_after_upgrade(engine)
    _alembic(db_url, "downgrade", "0143_canonical_card_id")
    return engine


def test_downgrade_after_use_keeps_used_rows_and_upgrades_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'used.db'}"
    engine = _prepare_used_database(db_url)
    try:
        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")

        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "0142_restore_seva_triggers"
            assert EVENT_TRIGGER_NAMES <= _event_triggers(connection)
            rows = connection.execute(
                text(
                    "SELECT sevadar_id, card_code, status, active_key FROM id_card "
                    "ORDER BY issued_at"
                )
            ).all()
            assert sorted({(r.sevadar_id, r.card_code) for r in rows}) == [
                ("s-printed", "39500"),
                ("s-use", "36914"),
            ]
            assert {r.status for r in rows} <= OLD_CARD_STATUSES
            assert sorted(r.status for r in rows if r.sevadar_id == "s-use") == [
                "DRAFT",
                "RETURNED",
                "REVOKED",
            ]
            assert [r.active_key for r in rows if r.status == "RETURNED"] == [None]
            events = connection.execute(text("SELECT event_type, reason FROM id_card_event")).all()
            assert {e.event_type for e in events} <= OLD_EVENT_TYPES
            assert ("COMMENT", "New card") in {(e.event_type, e.reason) for e in events}
            printed_events = connection.execute(
                text(
                    "SELECT e.event_type FROM id_card_event e JOIN id_card c "
                    "ON c.id = e.id_card_id WHERE c.sevadar_id = 's-printed'"
                )
            ).scalars()
            assert sorted(printed_events) == ["ISSUED", "MARKED_PRINTED"]
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []

        _alembic(db_url, "upgrade", "0143_canonical_card_id")

        with engine.connect() as connection:
            assert _card_ids(connection) == {
                "s-use": "36914",
                "s-printed": "39500",
                "s-fresh": "38000",
            }
            assert EVENT_TRIGGER_NAMES <= _event_triggers(connection)
            fresh = connection.execute(
                text("SELECT status FROM id_card WHERE sevadar_id = 's-fresh'")
            ).scalars()
            assert list(fresh) == ["DRAFT"]
    finally:
        engine.dispose()


def test_failed_downgrade_leaves_the_database_at_0143(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'late.db'}"
    engine = _prepare_used_database(db_url)
    try:
        with engine.begin() as connection:
            before = connection.execute(text("SELECT COUNT(*) FROM id_card")).scalar_one()
            # The downgrade adds this permission in its last steps, after every rebuild.
            connection.execute(
                text(
                    "CREATE TRIGGER trg_test_late_failure BEFORE INSERT ON permission "
                    "WHEN NEW.code = 'qr_credential.write' BEGIN "
                    "SELECT RAISE(ABORT, 'late failure'); END"
                )
            )

        with pytest.raises(Exception, match="late failure"):
            _alembic(db_url, "downgrade", "0142_restore_seva_triggers")

        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "0143_canonical_card_id"
            assert "card_id" in _columns(connection, "sevadar")
            assert "card_code" not in _columns(connection, "id_card")
            assert "id_qr_code" in _columns(connection, "qr_credential")
            assert PRINT_EVENT_COLUMNS <= _columns(connection, "id_card_event")
            assert EVENT_TRIGGER_NAMES <= _event_triggers(connection)
            after = connection.execute(text("SELECT COUNT(*) FROM id_card")).scalar_one()
            assert after == before
        with engine.begin() as connection:
            connection.execute(text("DROP TRIGGER trg_test_late_failure"))
        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
    finally:
        engine.dispose()


def _export_rows(connection) -> tuple[int, int]:
    permissions = connection.execute(
        text("SELECT COUNT(*) FROM permission WHERE code = 'id_cards.export'")
    ).scalar_one()
    grants = connection.execute(
        text(
            "SELECT COUNT(*) FROM role_permission WHERE permission_id IN "
            "(SELECT id FROM permission WHERE code = 'id_cards.export')"
        )
    ).scalar_one()
    return permissions, grants


def test_upgrade_deletes_the_export_permission_and_downgrade_restores_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    db_url = f"sqlite:///{tmp_path / 'export.db'}"
    _alembic(db_url, "upgrade", "0142_restore_seva_triggers")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            pid = permission_id("id_cards.export")
            connection.execute(
                text(
                    "INSERT INTO permission (id, code, module, description, created_at, "
                    "updated_at) VALUES (:id, 'id_cards.export', 'id_cards', 'Export', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"id": pid},
            )
            connection.execute(
                text(
                    "INSERT INTO role_permission (role_id, permission_id) "
                    "SELECT id, :pid FROM role LIMIT 1"
                ),
                {"pid": pid},
            )
            assert _export_rows(connection) == (1, 1)
        _alembic(db_url, "upgrade", "0143_canonical_card_id")
        with engine.connect() as connection:
            assert _export_rows(connection) == (0, 0)
        _alembic(db_url, "downgrade", "0142_restore_seva_triggers")
        with engine.connect() as connection:
            assert _export_rows(connection) == (1, 0)
    finally:
        engine.dispose()
