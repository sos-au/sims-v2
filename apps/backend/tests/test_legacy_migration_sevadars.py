"""Focused tests for the sevadar migration stage."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.mappings import MappingBundle, source_identity_for
from app.legacy_migration.runner import run_migration
from app.legacy_migration.source import SourceConfig, build_source_manifest
from app.legacy_migration.stages.sevadars import (
    _incomplete_contact_note,
    _language_values,
    sevadars_decision_issues,
)
from app.legacy_migration.types import RunStatus
from app.services.qr_credentials import digest_token
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


@contextmanager
def _connection(path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def test_language_values_split_explicit_combined_languages() -> None:
    assert _language_values("SWAHILI AND SPANISH") == ("SWAHILI", "SPANISH")
    assert _language_values("GUJRATI & TAMIL") == ("GUJRATI", "TAMIL")


def test_incomplete_contact_data_is_retained_in_sevadar_note() -> None:
    note = _incomplete_contact_note(
        {
            "emergency_contact_name": None,
            "emergency_contact_phone": "0400000000",
            "contact_relationship_id": "FAMILY",
            "parent_1_name": None,
            "parent_1_number": None,
            "parent_2_name": None,
            "parent_2_number": None,
        }
    )
    assert note is not None
    assert "0400000000" in note
    assert "FAMILY" in note


def test_combined_free_text_languages_create_two_links(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar SET other_languages = ? WHERE id = ?",
            ("SWAHILI AND SPANISH", 600),
        )
        connection.commit()

    result = run_migration(fixture.database_path, fixture.media_root, tmp_path / "target.sqlite")

    with _connection(result.target_db) as connection:
        codes = connection.execute(
            "SELECT language.code FROM sevadar_language "
            "JOIN sevadar ON sevadar.id = sevadar_language.sevadar_id "
            "JOIN language ON language.id = sevadar_language.language_id "
            "WHERE sevadar.simsv1_sevadar_id = ? ORDER BY language.code",
            (600,),
        ).fetchall()
    assert [row[0] for row in codes] == ["hindi", "spanish", "swahili"]


def test_sevadars_import_card_qr_alias_language_and_contact_projections(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    result = run_migration(fixture.database_path, fixture.media_root, tmp_path / "target.sqlite")

    assert result.status is RunStatus.BLOCKED
    with _connection(result.target_db) as connection:
        sevadars = connection.execute(
            "SELECT simsv1_sevadar_id, simsv1_card_id FROM sevadar ORDER BY simsv1_sevadar_id"
        ).fetchall()
        assert [(row[0], row[1]) for row in sevadars] == [(600, "30600"), (601, "30601")]

        qr_rows = connection.execute(
            "SELECT token_digest, kind, status FROM qr_credential ORDER BY token_digest"
        ).fetchall()
        assert {row[0] for row in qr_rows} == {
            digest_token("synthetic-card-600"),
            digest_token("synthetic-card-601"),
        }
        assert {(row[1], row[2]) for row in qr_rows} == {("LEGACY", "ACTIVE")}
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM qr_credential WHERE token_digest LIKE '%synthetic-card%'"
            ).fetchone()[0]
            == 0
        )

        assert (
            connection.execute("SELECT COUNT(*) FROM language WHERE code = 'hindi'").fetchone()[0]
            == 1
        )
        contact = connection.execute("SELECT name, phone FROM emergency_contact").fetchone()
        assert tuple(contact) == ("Synthetic Contact", "0400000001")
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM external_identifier_alias WHERE identifier_type = 'LEGACY'"
            ).fetchone()[0]
            == 2
        )

    media_manifest = result.target_db.parent.parent / "media-references.json"
    references = json.loads(media_manifest.read_text())
    assert references["sevadar_photo"][0]["sha256"] == fixture.media_manifest[0].sha256
    assert references["sevadar_photo"][0]["size"] == fixture.media_manifest[0].size
    assert references["sevadar_photo"][1]["missing"] is True
    ledger_records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "ledger.jsonl").read_text().splitlines()
    ]
    assert sum(record["source_table"] == "sevamgmt_sevadar" for record in ledger_records) == 3
    assert (
        sum(record["source_table"] == "sevamgmt_sevadar_languages" for record in ledger_records)
        == 2
    )
    media_records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
    ]
    assert sum(record["source_kind"] == "database" for record in media_records) == 3
    assert sum(record["source_kind"] == "blob" for record in media_records) == 1


def test_sevadar_projection_ids_and_qr_digests_are_deterministic(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    first = run_migration(fixture.database_path, fixture.media_root, tmp_path / "one.sqlite")
    second = run_migration(fixture.database_path, fixture.media_root, tmp_path / "two.sqlite")

    assert first.status is RunStatus.BLOCKED
    assert second.status is RunStatus.BLOCKED
    with _connection(first.target_db) as left, _connection(second.target_db) as right:
        left_rows = left.execute(
            "SELECT sevadar.id, simsv1_card_id, token_digest "
            "FROM sevadar JOIN qr_credential ON qr_credential.sevadar_id = sevadar.id "
            "ORDER BY simsv1_card_id"
        ).fetchall()
        right_rows = right.execute(
            "SELECT sevadar.id, simsv1_card_id, token_digest "
            "FROM sevadar JOIN qr_credential ON qr_credential.sevadar_id = sevadar.id "
            "ORDER BY simsv1_card_id"
        ).fetchall()
        assert [tuple(row) for row in left_rows] == [tuple(row) for row in right_rows]


def test_qr_digest_collision_is_quarantined_before_import(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar SET qr_code = ? WHERE id = 601",
            ("synthetic-card-600",),
        )
        connection.commit()

    result = run_migration(fixture.database_path, fixture.media_root, tmp_path / "target.sqlite")

    assert result.status is RunStatus.BLOCKED
    sevadar_stage = next(stage for stage in result.stages if stage.stage == "sevadars")
    assert sevadar_stage.processed == 0
    with _connection(result.target_db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sevadar").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM qr_credential").fetchone()[0] == 0


def test_approved_profile_photo_omission_retains_sevadar(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    media = build_media_manifest(fixture.media_root)
    manifest = build_source_manifest(
        fixture.database_path,
        config=SourceConfig(),
        media_manifest_digest=media_manifest_digest(media),
    )
    with _connection(fixture.database_path) as connection:
        bundle = MappingBundle.load(source_connection=connection)
        issue = next(
            item
            for item in sevadars_decision_issues(connection, bundle, fixture.media_root)
            if item.kind == "PHOTO_MEDIA_MISSING"
        )
    decision = {
        "issue_id": issue.issue_id,
        "resolution": "ARCHIVE",
        "source_identity_digest": source_identity_for(
            manifest.schema_signature,
            manifest.ordered_row_digests,
            media_manifest_digest(media),
        ).digest,
        "source_table": issue.source.source_table,
        "source_primary_key": issue.source.source_primary_key,
        "source_row_hash": issue.source.source_row_hash,
        "rationale": (
            "Approved omission of unavailable legacy sevadar profile photo; "
            "retain sevadar metadata and omit unavailable file reference."
        ),
    }

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        application_revision="test-profile-photo-approval",
        decisions=(decision,),
        publish=False,
    )

    assert result.status is RunStatus.BLOCKED
    with _connection(result.target_db) as connection:
        missing = connection.execute(
            "SELECT photo_file_id FROM sevadar WHERE simsv1_sevadar_id = ?",
            (601,),
        ).fetchone()
    assert missing[0] is None
    media_records = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
    ]
    photo = next(
        item for item in media_records if item["source_reference"] == "sevamgmt_sevadar:601:image"
    )
    assert photo["disposition"] == "MISSING_APPROVED"
