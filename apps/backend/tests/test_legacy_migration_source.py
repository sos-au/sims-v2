"""Contract tests for the synthetic legacy source database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tests.helpers.legacy_database import LEGACY_SOURCE_TABLES, build_legacy_database


pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_fixture_has_all_source_tables_and_generated_media(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)

    assert fixture.database_path.is_file()
    assert fixture.source_tables == LEGACY_SOURCE_TABLES
    assert fixture.media_root.is_dir()
    assert [entry.relative_path for entry in fixture.media_manifest] == ["photos/600.bin"]
    assert (fixture.media_root / "photos/600.bin").read_bytes() == b"synthetic-fixture-media-v1"
    assert all("db.sqlite3" not in str(path) for path in (fixture.database_path, fixture.media_root))

    with fixture.connect() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        }
    assert tables == set(LEGACY_SOURCE_TABLES)


def test_fixture_relationships_cover_people_cards_and_activity(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)

    with fixture.connect() as connection:
        duplicate_people = connection.execute(
            """
            SELECT first_name, last_name, mobile, COUNT(*)
            FROM sangat_person
            GROUP BY first_name, last_name, mobile
            HAVING COUNT(*) > 1
            """
        ).fetchone()
        family_members = connection.execute(
            "SELECT family_id, GROUP_CONCAT(sangat_member_id) FROM sangat_family_member GROUP BY family_id"
        ).fetchone()
        cards = connection.execute(
            "SELECT COUNT(*) FROM sevamgmt_sevadar_idcard WHERE sevadar_id = 600"
        ).fetchone()
        joined_activity = connection.execute(
            """
            SELECT p.id, sv.id, seva.id, attendance.id
            FROM sangat_person AS p
            JOIN sevamgmt_sevadar AS sv ON sv.person_id = p.id
            JOIN sevamgmt_seva AS seva ON seva.sevadar_id = sv.id
            JOIN attandancemgmt_attendance AS attendance ON attendance.seva_id = seva.id
            WHERE p.id = 100
            """
        ).fetchone()

    assert duplicate_people is not None
    assert duplicate_people[3] == 2
    assert family_members is not None
    assert family_members[1] == "100,101"
    assert cards is not None and cards[0] == 2
    assert joined_activity is not None
    assert tuple(joined_activity) == (100, 600, 1200, 1300)


def test_fixture_contains_migration_edge_cases(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)

    with fixture.connect() as connection:
        missing_media = connection.execute(
            "SELECT id FROM sevamgmt_sevadar WHERE photo_file_id IS NULL ORDER BY id"
        ).fetchall()
        unknown_codes = connection.execute(
            """
            SELECT gender_id FROM sangat_person WHERE gender_id = 'UNKNOWN_CODE'
            UNION ALL
            SELECT codes_id FROM sevamgmt_sevadar_languages WHERE codes_id = 'UNKNOWN_LANGUAGE'
            """
        ).fetchall()
        dst_fold = connection.execute(
            "SELECT scheduled_time FROM attandancemgmt_attendance WHERE id = 1300"
        ).fetchone()
        retired = connection.execute(
            """
            SELECT sevadar_id FROM sevamgmt_sevadar_availability
            WHERE is_active = 0 AND retired_at IS NOT NULL
            """
        ).fetchone()
        absent_document = connection.execute(
            "SELECT file_id FROM sevamgmt_sevadar_document WHERE id = 900"
        ).fetchone()

    assert [row[0] for row in missing_media] == [601, 602]
    assert {row[0] for row in unknown_codes} == {"UNKNOWN_CODE", "UNKNOWN_LANGUAGE"}
    assert dst_fold is not None and dst_fold[0] == "2024-04-07T02:30:00"
    assert retired is not None and retired[0] == 602
    assert absent_document is not None and absent_document[0] is None


def test_fixture_is_read_only_when_opened_as_a_source(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)

    with fixture.connect() as connection:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("DELETE FROM sangat_person WHERE id = 100")


def test_fixture_builds_same_source_rows_in_different_directories(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first = build_legacy_database(first_root)
    second = build_legacy_database(second_root)

    with first.connect() as left, second.connect() as right:
        for table in LEGACY_SOURCE_TABLES:
            left_rows = left.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            right_rows = right.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            assert [tuple(row) for row in left_rows] == [tuple(row) for row in right_rows]
    assert first.media_manifest_digest == second.media_manifest_digest
