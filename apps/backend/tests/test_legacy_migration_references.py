"""The migration run gives every sevadar, sangat member and family its human reference."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine, select

from app.legacy_migration.reconcile import FIXED_STAGE_REGISTRY, run_target_checks
from app.legacy_migration.runner import MigrationResult, reconciliation_digest, run_migration
from app.legacy_migration.stages import STAGE_ORDER
from app.legacy_migration.types import RunStatus, StageResult
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.services.identifiers import allocate_human_reference_for_request
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]

_REFERENCES = (
    "SELECT entity_type, entity_uuid, external_id FROM external_identifier_alias "
    "WHERE identifier_type = 'HUMAN_REF' AND valid_to IS NULL"
)


def _renumber_sevadar(database: Path, old: int, new: int) -> None:
    """Give a v1 sevadar a new number, with every v1 row that points at it."""
    with closing(sqlite3.connect(database)) as connection, connection:
        tables = [
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        ]
        for table in tables:
            for link in connection.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
                if link[2] == "sevamgmt_sevadar":
                    connection.execute(
                        f'UPDATE "{table}" SET "{link[3]}" = ? WHERE "{link[3]}" = ?', (new, old)
                    )
        connection.execute("UPDATE sevamgmt_sevadar SET id = ? WHERE id = ?", (new, old))


def _migrate(tmp_path: Path, numbers: dict[int, int]) -> MigrationResult:
    fixture = build_legacy_database(tmp_path / "source")
    for old, new in numbers.items():
        _renumber_sevadar(fixture.database_path, old, new)
    return run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )


def _stage(result: MigrationResult, name: str) -> StageResult:
    return next(stage for stage in result.stages if stage.stage == name)


def _rows(database: Path, query: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(database)) as connection:
        return [tuple(row) for row in connection.execute(query).fetchall()]


def test_references_stage_runs_after_the_stages_that_create_people() -> None:
    assert STAGE_ORDER.index("sevadars") < STAGE_ORDER.index("references")
    assert STAGE_ORDER.index("references") < STAGE_ORDER.index("cards")
    assert tuple(stage.name for stage in FIXED_STAGE_REGISTRY) == STAGE_ORDER


def test_v1_sevadars_keep_their_numbers_and_every_record_has_a_reference(
    tmp_path: Path,
) -> None:
    result = _migrate(tmp_path, {600: 1020, 601: 8589})

    assert result.status is RunStatus.BLOCKED, [stage.error for stage in result.stages]
    names = [stage.stage for stage in result.stages]
    assert names.index("sevadars") < names.index("references") < names.index("cards")
    target = result.target_db
    sevadars = _rows(
        target,
        "SELECT s.simsv1_sevadar_id, a.external_id FROM sevadar s "
        "JOIN external_identifier_alias a ON a.entity_uuid = s.id "
        "AND a.entity_type = 'sevadar' AND a.identifier_type = 'HUMAN_REF' "
        "AND a.valid_to IS NULL ORDER BY s.simsv1_sevadar_id",
    )
    assert sevadars == [(1020, "SVD-EC-001020"), (8589, "SVD-EC-008589")]
    references = _rows(target, _REFERENCES)
    for table, entity_type, prefix in (
        ("sangat", "sangat", "SGT-EC-"),
        ("family", "family", "FAM-EC-"),
        ("sevadar", "sevadar", "SVD-EC-"),
    ):
        ids = {row[0] for row in _rows(target, f'SELECT id FROM "{table}"')}
        held = {row[1]: row[2] for row in references if row[0] == entity_type}
        assert ids, table
        assert set(held) == ids, table
        assert all(str(value).startswith(prefix) for value in held.values()), held
    assert _rows(target, "SELECT DISTINCT created_by FROM external_identifier_alias") == [
        ("initial_migration",)
    ]


def test_sangat_and_family_references_start_at_1000(tmp_path: Path) -> None:
    result = _migrate(tmp_path, {600: 1020, 601: 8589})

    references = _rows(result.target_db, _REFERENCES)
    assert sorted(row[2] for row in references if row[0] == "sangat") == [
        "SGT-EC-001000",
        "SGT-EC-001001",
    ]
    assert [row[2] for row in references if row[0] == "family"] == ["FAM-EC-001000"]
    assert dict(
        _rows(result.target_db, "SELECT entity_type, next_sequence FROM identifier_namespace")
    ) == {"sangat": 1002, "family": 1001, "sevadar": 8590}


def test_sevadar_counter_follows_the_highest_v1_number(tmp_path: Path) -> None:
    result = _migrate(tmp_path, {600: 1020, 601: 8589})

    assert _rows(
        result.target_db,
        "SELECT next_sequence FROM identifier_namespace WHERE entity_type = 'sevadar'",
    ) == [(8590,)]
    engine = create_engine(f"sqlite:///{result.target_db}")
    try:
        with Session(engine) as session:
            centre = session.exec(select(Centre).where(Centre.code == "EC")).one()
            sangat = Sangat(
                centre_id=centre.id,
                first_name="Later",
                last_name="Example",
                gender=GenderEnum.FEMALE,
            )
            session.add(sangat)
            session.flush()
            sevadar = Sevadar(sangat_id=sangat.id)
            session.add(sevadar)
            session.commit()
            alias = allocate_human_reference_for_request(
                session,
                entity_type="sevadar",
                entity_uuid=sevadar.id,
                centre_id=centre.id,
                writer_id="request-writer",
            )
            assert alias.external_id == "SVD-EC-008590"
    finally:
        engine.dispose()


def test_stage_result_counts_match_the_rows(tmp_path: Path) -> None:
    result = _migrate(tmp_path, {600: 1020, 601: 8589})

    stage = _stage(result, "references")
    target = result.target_db
    held = {
        entity_type: len([row for row in _rows(target, _REFERENCES) if row[0] == entity_type])
        for entity_type in ("sangat", "family", "sevadar")
    }
    assert held == {"sangat": 2, "family": 1, "sevadar": 2}
    assert (stage.status, stage.issue_ids, stage.error) == (RunStatus.SUCCEEDED, (), None)
    assert dict(stage.counts) == held
    assert stage.processed == sum(held.values())
    report = json.loads((target.parent.parent / "final-report.json").read_text())
    counts = report["counts"]
    assert counts["target:external_identifier_alias"] == sum(held.values())
    assert {name: counts[f"stage:references:{name}"] for name in held} == held
    assert counts["stage:references:processed"] == stage.processed
    assert run_target_checks(target)["ok"]
    engine = create_engine(f"sqlite:///{target}")
    try:
        with Session(engine) as session:
            assert len(reconciliation_digest(session)) == 64
    finally:
        engine.dispose()


def test_stage_result_refuses_invalid_counts() -> None:
    valid = (("sangat", 2), ("family", 1))
    assert StageResult("references", RunStatus.SUCCEEDED, 3, counts=valid).counts == valid
    invalid: tuple[tuple[tuple[str, int], ...], ...] = (
        (("sangat", -1),),
        (("", 1),),
        (("sangat", True),),
        (("sangat", 1), ("sangat", 2)),
    )
    for counts in invalid:
        with pytest.raises(ValueError, match="counts"):
            StageResult("references", RunStatus.SUCCEEDED, counts=counts)


def test_v1_number_outside_the_range_stops_the_stage(tmp_path: Path) -> None:
    result = _migrate(tmp_path, {600: 1020, 601: 1000000})

    stage = _stage(result, "references")
    assert result.status is RunStatus.FAILED
    assert stage.status is RunStatus.FAILED
    assert stage.error is not None and "1000000" in stage.error, stage.error
    assert not {"cards", "admin_log"} & {item.stage for item in result.stages}
