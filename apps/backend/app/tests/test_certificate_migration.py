"""Regression tests for legacy certificate migration helpers."""

from datetime import date

import pytest
from sqlalchemy import create_engine, text

from scripts.migrate_certificates import (
    _certificate_exists,
    build_certificate_codes,
    build_sevadar_map,
    require_complete_certificate_type_mapping,
    require_complete_sevadar_mapping,
    stable_certificate_code,
    validate_legacy_certificate_catalog,
)


@pytest.mark.unit
def test_certificate_codes_are_stable_and_include_wwcc() -> None:
    rows = [
        {"id": 2, "name": "Working With Children Check"},
        {"id": 1, "name": "Police Check"},
    ]

    assert build_certificate_codes(rows) == {1: "POLICE_CHECK", 2: "WWCC"}


@pytest.mark.unit
def test_duplicate_certificate_names_get_stable_bounded_codes() -> None:
    rows = [
        {"id": 1, "name": "A_3"},
        {"id": 2, "name": "A"},
        {"id": 3, "name": "A"},
        {"id": 4, "name": "A certificate name that is far too long " * 2},
        {"id": 5, "name": "A certificate name that is far too long " * 2},
    ]

    codes = build_certificate_codes(rows)

    assert len(codes) == 5
    assert len(set(codes.values())) == 5
    assert all(len(code) <= 32 for code in codes.values())
    assert stable_certificate_code("Working With Children", 3, {}) == "WWCC"


@pytest.mark.unit
def test_sevadar_mapping_rejects_ambiguous_legacy_ids() -> None:
    with pytest.raises(RuntimeError, match="Ambiguous target sevadar mapping"):
        build_sevadar_map(
            [
                {"legacy_sevadar_id": 42, "sid": "target-1", "centre_id": "centre-1"},
                {"legacy_sevadar_id": 42, "sid": "target-2", "centre_id": "centre-1"},
            ]
        )


@pytest.mark.unit
def test_duplicate_legacy_certificate_names_fail_before_writes() -> None:
    with pytest.raises(RuntimeError, match="duplicate legacy certificate name"):
        validate_legacy_certificate_catalog(
            [{"id": 1, "name": "Police Check"}, {"id": 2, "name": "Police Check"}]
        )


@pytest.mark.unit
def test_certificate_type_mapping_rejects_missing_source_type() -> None:
    with pytest.raises(RuntimeError, match=r"missing certificate types \(99\)"):
        require_complete_certificate_type_mapping(
            [{"cert_type_legacy_id": 99}],
            [{"id": 1}],
        )


@pytest.mark.unit
def test_certificate_migration_requires_complete_sevadar_mapping() -> None:
    with pytest.raises(RuntimeError, match=r"missing legacy IDs \(42\)"):
        require_complete_sevadar_mapping(
            [{"legacy_sevadar_id": 42}],
            {},
        )


@pytest.mark.unit
def test_certificate_rerun_detects_existing_exact_row() -> None:
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE sevadar_certificate ("
                    "sevadar_id TEXT, certificate_type_id TEXT, id_number TEXT, expiry_date DATE)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO sevadar_certificate "
                    "(sevadar_id, certificate_type_id, id_number, expiry_date) "
                    "VALUES ('sevadar-1', 'type-1', 'CERT-1', '2030-01-01')"
                )
            )

            assert _certificate_exists(
                conn,
                sevadar_id="sevadar-1",
                certificate_type_id="type-1",
                id_number="CERT-1",
                expiry_date=date(2030, 1, 1),
            )
            assert not _certificate_exists(
                conn,
                sevadar_id="sevadar-1",
                certificate_type_id="type-1",
                id_number="CERT-2",
                expiry_date=date(2030, 1, 1),
            )
    finally:
        engine.dispose()
