"""Focused regression tests for the Task 5 target and people stages."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.runner import (
    TargetError,
    initialise_target,
    reconciliation_digest,
    run_migration,
)
from app.legacy_migration.stages.people import migrate_people
from app.legacy_migration.stages.reference import migrate_reference
from app.legacy_migration.types import RunStatus
from app.models.migration_provenance import MigrationProvenance
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_target_rejects_existing_nonempty_file(tmp_path: Path) -> None:
    target = tmp_path / "existing.sqlite"
    target.write_bytes(b"not a fresh target")
    with pytest.raises(TargetError, match="empty and run-owned"):
        initialise_target(target)


def test_people_ids_are_deterministic_and_duplicate_phones_do_not_link(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    first = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "one.sqlite",
        database_centre_code="EC",
    )
    second = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "two.sqlite",
        database_centre_code="EC",
    )
    assert first.status is RunStatus.BLOCKED
    assert second.status is RunStatus.BLOCKED
    rows: list[tuple[object, ...]] = []
    for target in (first.target_db, second.target_db):
        with closing(sqlite3.connect(target)) as connection:
            rows.append(
                tuple(
                    connection.execute(
                        "SELECT id, mobile FROM sangat WHERE mobile = '0400000001' "
                        "ORDER BY first_name"
                    ).fetchone()
                )
            )
    assert rows[0] == rows[1]
    assert rows[0][0] != rows[0][1]
    with closing(sqlite3.connect(first.target_db)) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM sangat WHERE mobile = '0400000001'"
            ).fetchone()[0]
            == 2
        )
        assert connection.execute("SELECT COUNT(*) FROM family_sangat").fetchone()[0] == 2


def test_people_quarantines_blank_required_identity(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection:
        connection.execute(
            'UPDATE "sangat_person" SET "first_name" = ? WHERE "id" = ?', ("  ", 100)
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    with closing(sqlite3.connect(result.target_db)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sangat").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM sangat WHERE first_name = 'Alex'").fetchone()[
                0
            ]
            == 0
        )


def test_source_digest_is_unchanged_and_quarantine_propagates(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    before = hashlib.sha256(fixture.database_path.read_bytes()).hexdigest()
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )
    after = hashlib.sha256(fixture.database_path.read_bytes()).hexdigest()
    assert result.status is RunStatus.BLOCKED
    assert before == after
    assert next(stage for stage in result.stages if stage.stage == "attendance").issue_ids
    with closing(sqlite3.connect(result.target_db)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sangat").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM migration_provenance").fetchone()[0] == 0


def test_reconciliation_digest_excludes_operational_provenance(tmp_path: Path) -> None:
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    with Session(engine) as session:
        before = reconciliation_digest(session)
        session.add(
            MigrationProvenance(
                id="00000000-0000-0000-0000-000000000001",
                run_id="run-test",
                source_identity_digest="a" * 64,
                source_schema_digest="b" * 64,
                source_media_digest="c" * 64,
                mapping_version="v1",
                application_revision="test",
                completed_at=__import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc
                ),
                reconciliation_digest="d" * 64,
            )
        )
        session.commit()
        assert reconciliation_digest(session) == before
    engine.dispose()


def test_stage_order_is_reference_before_people(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path)
    target = initialise_target(tmp_path / "target.sqlite")
    engine = create_engine(f"sqlite:///{target}")
    with fixture.connect() as source, Session(engine) as session:
        context = MigrationContext("legacy-django", session, tmp_path, None)
        reference = migrate_reference(context, source)
        people = migrate_people(context, source)
    engine.dispose()
    assert reference.stage == "reference"
    assert people.stage == "people"
    assert reference.status is RunStatus.SUCCEEDED


def _migrate_with_person_names(
    tmp_path: Path, first: str, middle: str | None, last: str
) -> tuple[RunStatus, list[tuple[object, ...]]]:
    fixture = build_legacy_database(tmp_path / "source")
    with closing(sqlite3.connect(fixture.database_path)) as connection:
        connection.execute(
            'UPDATE "sangat_person" SET "first_name" = ?, "middle_name" = ?, "last_name" = ? '
            'WHERE "id" = ?',
            (first, middle, last, 100),
        )
        connection.commit()
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )
    with closing(sqlite3.connect(result.target_db)) as connection:
        rows = connection.execute(
            "SELECT first_name, middle_name, last_name FROM sangat WHERE first_name = ?",
            (first.strip(),),
        ).fetchall()
    return result.status, [tuple(row) for row in rows]


def test_blank_family_name_uses_middle_name(tmp_path: Path) -> None:
    _, rows = _migrate_with_person_names(tmp_path, "Zed", " Quill ", "  ")
    assert rows == [("Zed", " Quill ", "Quill")]


def test_blank_family_and_middle_name_use_first_name(tmp_path: Path) -> None:
    _, rows = _migrate_with_person_names(tmp_path, " Zed ", "  ", "")
    assert [row[2] for row in rows] == ["Zed"]


def test_blank_first_name_still_quarantines_with_blank_family_name(tmp_path: Path) -> None:
    status, rows = _migrate_with_person_names(tmp_path, "  ", "Quill", "")
    assert status is RunStatus.BLOCKED
    assert rows == []
