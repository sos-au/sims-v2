"""Focused tests for the sevadar migration stage."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from PIL import Image

from app.legacy_migration.context import source_to_target_id
from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.mappings import MappingBundle, MappingError, source_identity_for
from app.legacy_migration.runner import run_migration
from app.legacy_migration.source import SourceConfig, build_source_manifest
from app.legacy_migration.stages import sevadars as sevadars_stage
from app.legacy_migration.stages.sevadars import (
    _incomplete_contact_note,
    _language_values,
    sevadars_decision_issues,
)
from app.legacy_migration.types import RunStatus
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]

_LANGUAGE_LIST = Path(__file__).parents[1] / "fixtures" / "reference" / "languages.json"
_LINKED_LANGUAGES = (
    "SELECT language.code, language.name FROM sevadar_language "
    "JOIN sevadar ON sevadar.id = sevadar_language.sevadar_id "
    "JOIN language ON language.id = sevadar_language.language_id "
    "WHERE sevadar.simsv1_sevadar_id = ? ORDER BY language.code"
)


def test_profile_photo_derivatives_are_migrated_from_normalised_master(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    source_photo = fixture.media_root / "photos" / "600.jpg"
    output = io.BytesIO()
    Image.new("RGB", (1600, 800), (120, 80, 40)).save(output, format="JPEG")
    source_photo.write_bytes(output.getvalue())
    (fixture.media_root / "photos" / "600.bin").unlink()
    with _connection(fixture.database_path) as connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar SET image = ? WHERE id = ?",
            ("photos/600.jpg", 600),
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    target_id = str(source_to_target_id("legacy-django", "sevamgmt_sevadar", 600))
    with _connection(result.target_db) as connection:
        rows = connection.execute(
            "SELECT id, variant, source_file_id, storage_key, checksum, size_bytes, "
            "image_width, image_height FROM file WHERE entity_id = ? ORDER BY variant",
            (target_id,),
        ).fetchall()
        sevadar = connection.execute(
            "SELECT photo_file_id FROM sevadar WHERE id = ?", (target_id,)
        ).fetchone()
    assert result.status is RunStatus.BLOCKED
    assert {(row["variant"], row["image_width"], row["image_height"]) for row in rows} == {
        ("master", 800, 1000),
        ("card_print", 800, 1000),
        ("profile", 400, 500),
        ("thumbnail", 160, 200),
    }
    master = next(row for row in rows if row["variant"] == "master")
    assert sevadar["photo_file_id"] == master["id"]
    assert all(row["source_file_id"] == master["id"] for row in rows if row["variant"] != "master")
    media_root = result.target_db.parent.parent / "target" / "media"
    with Image.open(media_root / master["storage_key"]) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1000)
    assert all((media_root / row["storage_key"]).is_file() for row in rows)

    references = json.loads((result.target_db.parent.parent / "media-references.json").read_text())[
        "sevadar_photo"
    ]
    migrated = next(item for item in references if item["source_primary_key"] == 600)
    assert migrated["sha256"] == hashlib.sha256(source_photo.read_bytes()).hexdigest()
    assert migrated["size"] == source_photo.stat().st_size
    assert migrated["stored_sha256"] == master["checksum"]
    assert migrated["stored_size"] == master["size_bytes"]
    assert migrated["transformed"] is True
    blob_digests = {
        json.loads(line)["sha256"]
        for line in (result.target_db.parent.parent / "media-ledger.jsonl").read_text().splitlines()
        if line and '"source_kind":"blob"' in line
    }
    assert {row["checksum"] for row in rows} <= blob_digests


def test_animated_profile_photo_is_reported_as_reviewable(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    output = io.BytesIO()
    first = Image.new("RGB", (800, 1000), (120, 80, 40))
    second = Image.new("RGB", (800, 1000), (40, 80, 120))
    first.save(output, format="GIF", save_all=True, append_images=[second], loop=0)
    (fixture.media_root / "photos" / "600.bin").write_bytes(output.getvalue())

    with _connection(fixture.database_path) as connection:
        bundle = MappingBundle.load(source_connection=connection)
        issues = sevadars_decision_issues(connection, bundle, fixture.media_root)

    issue = next(
        item
        for item in issues
        if item.source.source_primary_key == 600 and item.kind == "PHOTO_MEDIA_INVALID"
    )
    assert issue.kind == "PHOTO_MEDIA_INVALID"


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

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    with _connection(result.target_db) as connection:
        codes = connection.execute(
            "SELECT language.code FROM sevadar_language "
            "JOIN sevadar ON sevadar.id = sevadar_language.sevadar_id "
            "JOIN language ON language.id = sevadar_language.language_id "
            "WHERE sevadar.simsv1_sevadar_id = ? ORDER BY language.code",
            (600,),
        ).fetchall()
    assert [row[0] for row in codes] == ["hindi", "spanish", "swahili"]


def test_sevadars_import_card_qr_language_and_contact_projections(
    tmp_path: Path,
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    with _connection(result.target_db) as connection:
        sevadars = connection.execute(
            "SELECT simsv1_sevadar_id, card_id FROM sevadar ORDER BY simsv1_sevadar_id"
        ).fetchall()
        assert [(row[0], row[1]) for row in sevadars] == [(600, "3600"), (601, "3601")]

        qr_rows = connection.execute(
            "SELECT id_qr_code, kind, status FROM qr_credential ORDER BY id_qr_code"
        ).fetchall()
        assert {row[0] for row in qr_rows} == {
            "synthetic-card-600",
            "synthetic-card-601",
        }
        assert {(row[1], row[2]) for row in qr_rows} == {("LEGACY", "ACTIVE")}

        assert (
            connection.execute("SELECT COUNT(*) FROM language WHERE code = 'hindi'").fetchone()[0]
            == 1
        )
        contact = connection.execute("SELECT name, phone FROM emergency_contact").fetchone()
        assert tuple(contact) == ("Synthetic Contact", "0400000001")
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM external_identifier_alias "
                "WHERE entity_type = 'sevadar' AND identifier_type = 'LEGACY'"
            ).fetchone()[0]
            == 0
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
    assert sum(record["source_kind"] == "unreferenced" for record in media_records) == 1


def test_sevadar_projection_ids_and_raw_qr_tokens_are_deterministic(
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
    with _connection(fixture.database_path) as source:
        source_tokens = {
            row[0]: row[1]
            for row in source.execute(
                "SELECT id, qr_code FROM sevamgmt_sevadar "
                "WHERE qr_code IS NOT NULL AND TRIM(qr_code) <> '' ORDER BY id"
            )
        }
    with _connection(first.target_db) as left, _connection(second.target_db) as right:
        left_rows = left.execute(
            "SELECT sevadar.id, sevadar.simsv1_sevadar_id, card_id, id_qr_code "
            "FROM sevadar JOIN qr_credential ON qr_credential.sevadar_id = sevadar.id "
            "ORDER BY card_id"
        ).fetchall()
        right_rows = right.execute(
            "SELECT sevadar.id, sevadar.simsv1_sevadar_id, card_id, id_qr_code "
            "FROM sevadar JOIN qr_credential ON qr_credential.sevadar_id = sevadar.id "
            "ORDER BY card_id"
        ).fetchall()
        assert [tuple(row) for row in left_rows] == [tuple(row) for row in right_rows]
        target_tokens = {row[1]: row[3] for row in left_rows}
        assert target_tokens == {
            source_id: token
            for source_id, token in source_tokens.items()
            if source_id in target_tokens
        }


def test_qr_token_collision_is_quarantined_before_import(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute(
            "UPDATE sevamgmt_sevadar SET qr_code = ? WHERE id = 601",
            ("synthetic-card-600",),
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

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
        database_centre_code="EC",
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


def _listed_languages() -> list[tuple[str, str]]:
    rows = json.loads(_LANGUAGE_LIST.read_text(encoding="utf-8"))["languages"]
    return sorted((row["code"], row["name"]) for row in rows)


def _target_languages(target_db: Path) -> list[tuple[str, str]]:
    with _connection(target_db) as connection:
        rows = connection.execute("SELECT code, name FROM language ORDER BY code").fetchall()
    return [(row["code"], row["name"]) for row in rows]


def test_every_listed_language_is_loaded_and_links_use_list_names(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute(
            "INSERT INTO configmgmt_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "system",
                "2024-01-01T00:00:00",
                "system",
                "2024-01-01T00:00:00",
                "Language",
                "ENG",
                90,
                "2024-01-01",
                "A",
                "english",
                "english",
            ),
        )
        connection.execute("DELETE FROM sevamgmt_sevadar_languages")
        connection.execute(
            "INSERT INTO sevamgmt_sevadar_languages(id, sevadar_id, codes_id) VALUES (?, ?, ?)",
            (1102, 600, "ENG"),
        )
        connection.execute(
            "UPDATE sevamgmt_sevadar SET other_languages = ? WHERE id = ?",
            ("RUSSIAN (BEGINNER)", 600),
        )
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    listed = _listed_languages()
    assert len(listed) == 43
    assert _target_languages(result.target_db) == listed
    with _connection(result.target_db) as connection:
        linked = connection.execute(_LINKED_LANGUAGES, (600,)).fetchall()
        rows = connection.execute("SELECT id, code, is_active FROM language").fetchall()
    assert [tuple(row) for row in linked] == [("english", "English"), ("russian", "Russian")]
    assert all(row["is_active"] == 1 for row in rows)
    assert all(
        row["id"] == str(source_to_target_id("legacy-django", "language", row["code"]))
        for row in rows
    )


def test_target_without_v1_languages_still_has_every_listed_language(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute("DELETE FROM sevamgmt_sevadar_languages")
        connection.execute("UPDATE sevamgmt_sevadar SET other_languages = NULL")
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    sevadar_stage = next(stage for stage in result.stages if stage.stage == "sevadars")
    assert sevadar_stage.status is not RunStatus.FAILED
    assert _target_languages(result.target_db) == _listed_languages()
    with _connection(result.target_db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sevadar_language").fetchone()[0] == 0


def test_language_link_outside_the_list_is_refused_as_an_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shipped_code = MappingBundle.code

    def code_outside_list(
        bundle: MappingBundle,
        source_field: str,
        source_value: str,
        target_table: str | None = None,
        target_column: str | None = None,
    ) -> str:
        if (source_field, source_value) == ("Language", "HIN"):
            return "elvish"
        return shipped_code(bundle, source_field, source_value, target_table, target_column)

    monkeypatch.setattr(MappingBundle, "code", code_outside_list)
    fixture = build_legacy_database(tmp_path / "source")
    with _connection(fixture.database_path) as connection:
        connection.execute("UPDATE sevamgmt_sevadar SET other_languages = NULL")
        connection.commit()

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.BLOCKED
    assert _target_languages(result.target_db) == _listed_languages()
    with _connection(result.target_db) as connection:
        assert connection.execute(_LINKED_LANGUAGES, (600,)).fetchall() == []
    details = [
        json.loads(line)
        for line in (result.target_db.parent.parent / "issue-details.jsonl")
        .read_text()
        .splitlines()
    ]
    issue = next(
        item
        for item in details
        if item["source_table"] == "sevamgmt_sevadar_languages"
        and item["source_primary_key"] == 1100
    )
    assert issue["kind"] == "LANGUAGE_MAPPING_INVALID"
    assert "elvish" in issue["summary"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "language reference list is missing"),
        (
            '{"languages": [{"code": "elvish", "name": "Elvish"},'
            ' {"code": "elvish", "name": "Elvish"}]}',
            "language reference list repeats code 'elvish'",
        ),
        (
            '{"languages": [{"code": "elvish", "name": " "}]}',
            "language reference list has no name for code 'elvish'",
        ),
    ],
)
def test_language_list_is_validated_before_use(
    tmp_path: Path, content: str | None, message: str
) -> None:
    path = tmp_path / "languages.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    with pytest.raises(MappingError, match=message):
        sevadars_stage._reference_languages(path)


def test_broken_language_list_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sevadars_stage, "_LANGUAGE_LIST", tmp_path / "missing.json")
    fixture = build_legacy_database(tmp_path / "source")

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
    )

    assert result.status is RunStatus.FAILED
    sevadar_stage = next(stage for stage in result.stages if stage.stage == "sevadars")
    assert sevadar_stage.status is RunStatus.FAILED
    assert "language reference list is missing" in (sevadar_stage.error or "")
    later_stages = {"cards", "evidence", "operations", "attendance", "admin_log"}
    assert later_stages.isdisjoint(stage.stage for stage in result.stages)
