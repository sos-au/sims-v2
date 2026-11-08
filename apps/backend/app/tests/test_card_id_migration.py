"""Migration 0141 fills sevadar.card_id from v1 values and card rows."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.identifier_alias import ExternalIdentifierAlias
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
    _alembic(db_url, "upgrade", "0140_comms_management")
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

        with caplog.at_level(logging.WARNING, logger="alembic.0141"):
            _alembic(db_url, "upgrade", "0141_canonical_card_id")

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
        logged = [r.getMessage() for r in caplog.records if r.name == "alembic.0141"]
        text_log = "\n".join(logged)
        assert "Nine" in text_log and "s-n99" in text_log
        assert "Dupa" in text_log and "Dupb" in text_log and "SVD-MEL-000009" in text_log
        assert "Diff" in text_log and "s-diff" in text_log and "'1234'" in text_log
        assert "Mixed" in text_log and "s-mixed" in text_log
        assert "Vee" not in text_log and "Vtwo" not in text_log

        _alembic(db_url, "downgrade", "0140_comms_management")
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
    _alembic(db_url, "upgrade", "0140_comms_management")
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

        _alembic(db_url, "upgrade", "0141_canonical_card_id")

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

        _alembic(db_url, "downgrade", "0140_comms_management")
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
    _alembic(db_url, "upgrade", "0140_comms_management")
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
    _alembic(db_url, "upgrade", "0141_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            assert "simsv1_card_id" not in _columns(connection, "sevadar")
            assert "card_code" not in _columns(connection, "id_card")
            assert "id_qr_code" in _columns(connection, "qr_credential")
            assert "token_digest" not in _columns(connection, "qr_credential")
            assert "uq_qr_credential_centre_code" in _table_sql(connection, "qr_credential")
            assert PRINT_EVENT_COLUMNS <= _columns(connection, "id_card_event")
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
    _alembic(db_url, "upgrade", "0141_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_card(connection, "extra-v1", "s-v1")
            _insert_card(connection, "extra-nocard", "s-nocard")
        _alembic(db_url, "downgrade", "0140_comms_management")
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
    _alembic(db_url, "upgrade", "0141_canonical_card_id")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_card(connection, "extra-1", "s-v1")
            _insert_card(connection, "extra-2", "s-v1")
        with caplog.at_level(logging.WARNING, logger="alembic.0141"):
            _alembic(db_url, "downgrade", "0140_comms_management")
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
    _alembic(db_url, "upgrade", "0140_comms_management")
    engine = _open(db_url)
    try:
        with engine.begin() as connection:
            _insert_centre(connection)
            _seed(connection, "taken", first="Taken", v1_card="40000", codes=[])
            _seed(connection, "holder", first="Holder", v1_card="41000", codes=["40000"])

        with caplog.at_level(logging.WARNING, logger="alembic.0141"):
            _alembic(db_url, "upgrade", "0141_canonical_card_id")

        with engine.connect() as connection:
            assert _card_ids(connection) == {"s-taken": "40000", "s-holder": "41000"}
            rows = connection.execute(text("SELECT sevadar_id FROM id_card")).scalars().all()
            assert rows == ["s-holder"]
        logged = [r.getMessage() for r in caplog.records if r.name == "alembic.0141"]
        rowless = [line for line in logged if "no card row" in line]
        assert len(rowless) == 1
        assert "Taken" in rowless[0] and "s-taken" in rowless[0] and "40000" in rowless[0]
    finally:
        engine.dispose()
