"""Focused tests for reviewed legacy mapping contracts."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from uuid import UUID

import pytest

from app.legacy_migration.context import (
    LEGACY_MIGRATION_NAMESPACE,
    MigrationContext,
    source_to_target_id,
)
from app.legacy_migration.mappings import (
    CLOSED_ROLE_POLICY,
    MappingError,
    SourceIdentity,
    load_mapping_bundle,
    validate_decisions,
)
from app.legacy_migration.source import REQUIRED_SOURCE_COLUMNS, SOURCE_TABLES
from app.legacy_migration.types import MigrationIssue, SourceRef
from app.services.centre_codes import SATELLITE_PARENT_NAMES, allocate_centre_code

pytestmark = [pytest.mark.unit, pytest.mark.migration]


ROOT = Path(__file__).parents[1] / "app" / "legacy_migration" / "mappings"


def test_source_ids_are_uuid5_stable_and_table_separated() -> None:
    first = source_to_target_id("legacy", "sangat_person", 100)
    assert first == source_to_target_id("legacy", "sangat_person", 100)
    assert first != source_to_target_id("legacy", "sevamgmt_sevadar", 100)
    assert first == UUID(first.hex)
    assert UUID(str(first)).version == 5
    assert LEGACY_MIGRATION_NAMESPACE.version == 5


def test_source_identity_copies_digest_sequence() -> None:
    digests = ["a" * 64]
    identity = SourceIdentity("schema", "media", digests)
    digests.append("b" * 64)
    assert identity.ordered_row_digests == ("a" * 64,)


def test_context_owns_ids_session_staging_ledger_and_issues(tmp_path: Path) -> None:
    ledger = object()
    issues: list[object] = []
    session = object()
    context = MigrationContext("legacy", session, tmp_path, ledger, issues)
    assert context.target_id("sangat_person", 100) == source_to_target_id(
        "legacy", "sangat_person", 100
    )
    assert context.target_session is session
    assert context.media_staging_root == tmp_path
    assert context.ledger is ledger
    assert context.issues is issues


def test_reviewed_bundle_covers_exact_tables_and_all_fixture_columns(tmp_path: Path) -> None:
    bundle = load_mapping_bundle(ROOT)
    assert bundle.table_names == SOURCE_TABLES
    assert bundle.tables["sangat_person"].target_table == "sangat"
    assert bundle.fields["sevamgmt_sevadar"]["verified"].action == "archive"
    assert bundle.fields["sevamgmt_sevadar"]["last_verify_date"].action == "archive"
    assert set(bundle.field_contract) == set(REQUIRED_SOURCE_COLUMNS)
    assert all(
        set(REQUIRED_SOURCE_COLUMNS[name]) == set(bundle.field_contract[name])
        for name in SOURCE_TABLES
    )
    assert bundle.tables["configmgmt_sotsuser_groups"].stable_order == (
        "sotsuser_id",
        "group_id",
        "id",
    )
    destination = bundle.copy_to(tmp_path)
    original = (ROOT / "tables.v1.json").read_bytes()
    (ROOT / "tables.v1.json").write_bytes(b'{"broken":true}')
    try:
        assert (destination / "tables.v1.json").read_bytes() == original
    finally:
        (ROOT / "tables.v1.json").write_bytes(original)


def test_closed_role_policy_matches_approved_permissions() -> None:
    assert CLOSED_ROLE_POLICY["Admin"].role == "CENTRE_ADMIN"
    assert CLOSED_ROLE_POLICY["Data Entry"].permissions == (
        "centre.read",
        "sangat.read",
        "sangat.write",
        "sevadar.read",
        "sevadar.write",
        "attendance.read",
        "attendance.qr",
        "attendance.manual",
        "sangat_attendance.read",
        "sangat_attendance.write",
        "event.read",
    )


def test_source_gender_and_title_values_match_target_enums() -> None:
    bundle = load_mapping_bundle(ROOT)
    assert bundle.code("Gender", "MALE", "sangat", "gender") == "MALE"
    assert bundle.code("Gender", "FEMALE", "sangat", "gender") == "FEMALE"
    assert bundle.code("Title", "MR", "sangat", "title") == "MR"
    assert bundle.code("Title", "MRS", "sangat", "title") == "MRS"
    assert bundle.code("Title", "MS", "sangat", "title") == "MS"
    assert bundle.code("Title", "OTHER", "sangat", "title") == "OTHER"


def test_approved_source_sangat_status_values_map_to_target_enum() -> None:
    bundle = load_mapping_bundle(ROOT)
    mappings = {
        "NOTREAC": "UNREACHABLE_BY_PHONE",
        "MOVEINT": "MOVED_INTERSTATE",
        "OPTOUT": "OPTOUT",
        "LEFTCO": "LEFT_COUNTRY",
    }
    assert all(
        bundle.code("Status", source, "sangat", "status") == target
        for source, target in mappings.items()
    )


def test_clear_free_text_languages_are_normalised() -> None:
    bundle = load_mapping_bundle(ROOT)
    mappings = {
        "SINDHI": "sindhi",
        "GUJARATI": "gujarati",
        "GUJRATI": "gujarati",
        "MARATHI": "marathi",
        "TAGALOG": "tagalog",
        "URDU": "urdu",
        "GERMAN": "german",
        "TAMIL": "tamil",
        "HARYANVI": "haryanvi",
        "MALAY": "malay",
        "MALAYSIAN": "malay",
        "INDONESIAN": "indonesian",
        "JAPANESE": "japanese",
        "TELUGU": "telugu",
        "TELEGU": "telugu",
        "TELAGU": "telugu",
        "NEPALI": "nepali",
        "NEPALESE": "nepali",
        "BENGALI": "bengali",
        "DOGRI": "dogri",
        "ARABIC": "arabic",
        "SANSKRIT": "sanskrit",
        "ODIYA": "odia",
        "MACEDONIAN": "macedonian",
        "CEBUANO": "cebuano",
        "SWAHILI": "swahili",
        "SWAHERI": "swahili",
        "BHOJPURI": "bhojpuri",
        "GREEK": "greek",
        "SPANISH": "spanish",
        "LEARNING SPANISH": "spanish",
        "FRENCH (BASIC)": "french",
        "CONVERSATIONAL FRENCH": "french",
        "A BIT OF SPANISH": "spanish",
        "CAN UNDERSTAND ENGLISH": "english",
        "KOREAN": "korean",
        "MARWADI": "marwari",
        "FILIPINO": "tagalog",
        "PHILLIPINES": "tagalog",
        "ITALIAN": "italian",
        "ZULU": "zulu",
        "BANGLA": "bengali",
        "HIMACHALI": "pahari",
        "HIMACHALI (MANDYALI)": "pahari",
        "PAHARI (HIMACHAL)": "pahari",
        "AFRICAN": "swahili",
        "POLISH": "polish",
        "CHINESE": "chinese",
        "BAHASA INDONESIA": "indonesian",
        "BHASA MALAY": "malay",
    }
    assert all(
        bundle.code("Language", source, "language", "code") == target
        for source, target in mappings.items()
    )


def test_unknown_source_code_is_blocked() -> None:
    bundle = load_mapping_bundle(ROOT)
    with pytest.raises(MappingError, match="unknown source code"):
        bundle.code("Gender", "UNKNOWN")


def test_operations_catalogue_codes_match_legacy_reference_domains() -> None:
    bundle = load_mapping_bundle(ROOT)
    roles = {
        "HSEVADR": "HEAD_SEVADAR",
        "2ND_INC": "SECOND_INCHARGE",
        "3rd_INC": "THIRD_INCHARGE",
        "RELISVDR": "RELIEF_SEVADAR",
        "ASSI": "ASSISTANT_SECRETARY",
        "TREA": "TREASURER",
        "CONV": "CONVENOR",
        "SECR": "SECRETARY",
        "NATITRS": "NATIONAL_TREASURER",
        "CHAIR": "CHAIRMAN",
        "REPR": "REPRESENTATIVE",
        "SECSEV": "SECONDARY",
        "SECSEVB": "SECONDARY_BEFORE",
        "SECSEVA": "SECONDARY_AFTER",
    }
    assert all(
        bundle.code("Role", source, "seva", "role") == target for source, target in roles.items()
    )
    assert bundle.code("Status", "CLOSD", "seva", "status") == "CLOSED"
    assert bundle.code("Status", "INACTV", "seva", "status") == "INACTIVE"
    assert bundle.code("Status", "INACTIV", "sevadar", "status") == "Cancelled"
    assert bundle.code("Status", "P2014", "seva", "status") == "INACTIVE"
    assert bundle.code("Transport", "TRAIN", "waitlist_entry", "transport_mode") == "PUBLIC"
    waitlist = {
        "INTRSTD": "WAITING",
        "COMMINT": "CONTACTED",
        "REDYALC": "WAITING",
        "ALLOCTD": "ACCEPTED",
        "RELISTD": "WAITING",
        "CANCLD": "DECLINED",
    }
    assert all(
        bundle.code("Waitlist Status", source, "waitlist_entry", "status") == target
        for source, target in waitlist.items()
    )


def test_role_policy_blocks_unsafe_combinations_and_preserves_superuser_precedence() -> None:
    from app.legacy_migration.mappings import resolve_role

    refs = {
        ("group", "Admin"): SourceRef("configmgmt_sotsuser_groups", 1, "a" * 64),
        ("direct_permission", "x"): SourceRef("configmgmt_sotsuser_user_permissions", 2, "b" * 64),
    }
    blocked = resolve_role(
        is_superuser=False,
        is_active=True,
        centre_id=10,
        groups=("Admin", "ViewOnly"),
        relationship_refs={
            **refs,
            ("group", "ViewOnly"): SourceRef("configmgmt_sotsuser_groups", 3, "c" * 64),
        },
    )
    assert blocked.blocked_reason is not None
    superuser = resolve_role(
        is_superuser=True,
        is_active=True,
        centre_id=None,
        groups=("Admin",),
        direct_permissions=("x",),
        relationship_refs=refs,
    )
    assert superuser.role == "NATIONAL_ADMIN"
    assert len(superuser.transformed_relationships) == 2


def test_bundle_rejects_unknown_table_code_and_privilege_expansion(tmp_path: Path) -> None:
    for name in ("tables.v1.json", "codes.v1.json", "roles.v1.json", "fields.v1.json"):
        target = tmp_path / name
        target.write_bytes((ROOT / name).read_bytes())
    (tmp_path / "decisions.schema.json").write_bytes((ROOT / "decisions.schema.json").read_bytes())
    tables = json.loads((tmp_path / "tables.v1.json").read_text())
    tables["tables"].append(
        {
            "source_table": "not_a_table",
            "target_table": "x",
            "primary_key": "id",
            "stable_order": ["id"],
        }
    )
    (tmp_path / "tables.v1.json").write_text(json.dumps(tables))
    with pytest.raises(MappingError, match="unknown source table"):
        load_mapping_bundle(tmp_path)

    tables["tables"] = [item for item in tables["tables"] if item["source_table"] != "not_a_table"]
    (tmp_path / "tables.v1.json").write_text(json.dumps(tables))
    roles = json.loads((ROOT / "roles.v1.json").read_text())
    roles["roles"][0]["permissions"].append("not.a.permission")
    (tmp_path / "roles.v1.json").write_text(json.dumps(roles))
    with pytest.raises(MappingError, match="permission"):
        load_mapping_bundle(tmp_path)


def test_decisions_require_known_issue_ids_and_current_source_identity() -> None:
    identity = SourceIdentity("schema", "media", ("a" * 64,))
    with pytest.raises(MappingError, match="canonical source identity"):
        validate_decisions(
            [
                {
                    "issue_id": "issue_missing",
                    "resolution": "SKIP",
                    "source_identity_digest": "b" * 64,
                }
            ],
            identity,
            set(),
        )


def test_changed_source_identity_invalidates_reviewed_decision() -> None:
    identity = SourceIdentity("schema", "media", ("a" * 64,))
    issue = MigrationIssue("unknown_code", SourceRef("sangat_person", 1, "b" * 64))
    decision = {
        "issue_id": issue.issue_id,
        "resolution": "SKIP",
        "source_identity_digest": identity.digest,
    }
    assert validate_decisions([decision], identity, [issue]) == (decision,)
    changed = SourceIdentity("schema", "media", ("c" * 64,))
    assert SourceIdentity("schema", "media", ("a" * 64,)).digest == identity.digest
    with pytest.raises(MappingError, match="canonical source identity"):
        validate_decisions([decision], changed, [issue])


def test_dependent_exception_must_match_issue_evidence() -> None:
    identity = SourceIdentity("schema", "media", ("a" * 64,))
    issue = MigrationIssue(
        "role_conflict",
        SourceRef("configmgmt_sotsuser", 1, "b" * 64),
        dependent_row_ids=(2,),
        dependent_row_hashes=("c" * 64,),
    )
    decision = {
        "issue_id": issue.issue_id,
        "resolution": "ARCHIVE",
        "source_identity_digest": identity.digest,
        "dependent_row_ids": [2],
        "dependent_row_hashes": ["c" * 64],
    }
    validated = validate_decisions([decision], identity, [issue])
    assert validated[0]["dependent_row_ids"] == (2,)
    assert validated[0]["dependent_row_hashes"] == ("c" * 64,)
    decision["dependent_row_ids"] = [3]
    with pytest.raises(MappingError, match="affected row evidence"):
        validate_decisions([decision], identity, [issue])


def test_attendance_fold_decision_without_issue_is_ignored() -> None:
    identity = SourceIdentity("schema", "media", ("a" * 64,))
    fold_decision = {
        "issue_id": "issue_" + "c" * 64,
        "resolution": "MIGRATE",
        "source_identity_digest": identity.digest,
        "fold": 0,
        "timestamp_field": "start_time",
    }
    assert validate_decisions([fold_decision], identity, []) == ()
    with pytest.raises(MappingError, match="unknown issue ID"):
        validate_decisions([dict(fold_decision, resolution="ARCHIVE")], identity, [])
    without_fold = {
        key: value for key, value in fold_decision.items() if key not in {"fold", "timestamp_field"}
    }
    with pytest.raises(MappingError, match="unknown issue ID"):
        validate_decisions([without_fold], identity, [])
    with pytest.raises(MappingError, match="canonical source identity"):
        validate_decisions([dict(fold_decision, source_identity_digest="d" * 64)], identity, [])


def test_fixture_column_addition_blocks_field_inspection(tmp_path: Path) -> None:
    import sqlite3

    from tests.helpers.legacy_database import build_legacy_database

    fixture = build_legacy_database(tmp_path)
    source_connection = sqlite3.connect(fixture.database_path)
    try:
        source_connection.execute("ALTER TABLE sangat_person ADD COLUMN review_probe TEXT")
        source_connection.commit()
        with pytest.raises(MappingError, match="review_probe"):
            load_mapping_bundle(ROOT, source_connection=source_connection)
    finally:
        source_connection.close()


def test_canonical_centre_codes_and_satellite_mapping_are_stable() -> None:
    used: set[str] = set()

    assert allocate_centre_code("Melbourne", used) == "MEL"
    assert allocate_centre_code("Sydney", used) == "SYD"
    assert allocate_centre_code("Perth", used) == "PER"
    assert SATELLITE_PARENT_NAMES == {
        "Launceston": "Melbourne",
        "Hobart": "Melbourne",
    }


def test_canonical_topology_skips_absent_satellites_and_rejects_orphans() -> None:
    migration = importlib.import_module("app.alembic.versions.0131_canonical_centre_codes")
    assert (
        migration._resolve_satellite_pairs(
            None,
            [{"id": "per", "name": "Perth"}],
        )
        == []
    )
    # Parent-only databases (e.g. Sydney with Melbourne row, no TAS satellites)
    # must not block the migration.
    assert (
        migration._resolve_satellite_pairs(
            None,
            [{"id": "mel", "name": "Melbourne"}],
        )
        == []
    )
    with pytest.raises(RuntimeError, match="exactly one"):
        migration._resolve_satellite_pairs(
            None,
            [{"id": "lst", "name": "Launceston"}],
        )
    pairs = migration._resolve_satellite_pairs(
        None,
        [
            {"id": "mel", "name": "Melbourne"},
            {"id": "lst", "name": "Launceston"},
            {"id": "hba", "name": "Hobart"},
        ],
    )
    assert [(s["id"], p["id"]) for s, p in pairs] == [("lst", "mel"), ("hba", "mel")]


def test_language_map_covers_reviewed_spellings() -> None:
    bundle = load_mapping_bundle(ROOT)
    mappings = {
        "LITTLE ENGLISH": "english",
        "BASIC SPANISH": "spanish",
        "FRENCH": "french",
        "GUJURATI": "gujarati",
        "HARYANWI": "haryanvi",
        "HARIYANVI": "haryanvi",
        "JAPANEESE": "japanese",
        "KISWAHILI": "swahili",
        "PAHADI": "pahari",
        "KANGRI (HIMACHALI)": "pahari",
        "TAGLO": "tagalog",
        "KANNADA": "kannada",
        "RUSSIAN": "russian",
        "RUSSIAN (BEGINNER)": "russian",
        "CZECH": "czech",
        "SLOVAK": "slovak",
        "DUTCH": "dutch",
        "FINNISH": "finnish",
        "TURKISH": "turkish",
        "MALYALAM": "malayalam",
    }
    for source, target in mappings.items():
        assert bundle.code("Language", source, "language", "code") == target


def test_language_targets_exist_in_reference_list() -> None:
    bundle = load_mapping_bundle(ROOT)
    reference = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "reference" / "languages.json").read_text(
            encoding="utf-8"
        )
    )
    codes = {row["code"] for row in reference["languages"]}
    targets = {
        target
        for (field, _), row in bundle.codes.items()
        if field == "Language"
        for target in [bundle.code(field, _, "language", "code")]
    }
    assert targets <= codes
    assert {
        "kannada",
        "russian",
        "czech",
        "slovak",
        "dutch",
        "finnish",
        "turkish",
        "malayalam",
    } <= codes
