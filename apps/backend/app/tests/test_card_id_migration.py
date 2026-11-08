"""Migration 0141 fills sevadar.card_id from v1 values and card rows."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlmodel import create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.tests.test_card_permissions import _alembic

pytestmark = [pytest.mark.unit, pytest.mark.migration]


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
                    "SELECT sevadar_id, card_code, status, centre_id, qr_credential_id, "
                    "active_key, created_by, updated_by FROM id_card "
                    "WHERE sevadar_id = 's-fresh' ORDER BY sevadar_id"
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
