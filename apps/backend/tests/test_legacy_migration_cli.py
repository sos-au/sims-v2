"""Focused contracts for migration reconciliation and the operator CLI."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

import app.legacy_migration.cli as cli_module
import app.legacy_migration.reconcile as reconcile_module
import app.legacy_migration.reports as reports_module
from app.legacy_migration.cli import _manifest_payload, build_parser, main
from app.legacy_migration.reconcile import (
    CANONICAL_MAPPING_FILES,
    FIXED_STAGE_REGISTRY,
    StageSpec,
    compare_source_target,
    create_candidate_manifest,
    export_run,
    import_run,
    reconcile_ledgers,
    reconciliation_payload,
    reconciliation_payload_digest,
    run_target_checks,
    safe_path,
    validate_stage_registry,
    verify_candidate_manifest,
)
from app.legacy_migration.reports import (
    ReportStatus,
    final_report_payload_digest,
    publish_check,
    read_final_report,
    write_final_report,
)
from app.legacy_migration.schema import current_alembic_head
from app.legacy_migration.source import SourceManifest
from tests.helpers.legacy_database import LegacyDatabaseFixture, build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_current_alembic_head_matches_repository_scripts() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "app" / "alembic"))
    heads = ScriptDirectory.from_config(config).get_heads()

    assert len(heads) == 1
    assert current_alembic_head() == heads[0]


def _write_valid_mapping_bundle(run: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "app" / "legacy_migration" / "mappings"
    bundle = run / "mapping-bundle"
    bundle.mkdir()
    for name in CANONICAL_MAPPING_FILES:
        (bundle / name).write_bytes((source / name).read_bytes())


def _line_value(output: str, label: str) -> str:
    """Return the text after "<label>: " on the one line that starts with the label."""
    values = [
        line.removeprefix(f"{label}: ")
        for line in output.splitlines()
        if line.startswith(f"{label}: ")
    ]
    assert len(values) == 1, output
    return values[0]


def _section(lines: list[str], heading: str) -> list[str]:
    """Return the indented lines under one summary heading."""
    start = lines.index(heading) + 1
    end = start
    while end < len(lines) and lines[end].startswith("  "):
        end += 1
    return lines[start:end]


def _rehearse_args(fixture: LegacyDatabaseFixture, root: Path) -> list[str]:
    return [
        "rehearse",
        "--source-db",
        str(fixture.database_path),
        "--source-media",
        str(fixture.media_root),
        "--run-path",
        str(root / "run"),
        "--database-centre",
        "EC",
        "--destination-db",
        str(root / "out" / "target.sqlite"),
        "--application-revision",
        "rev-invented-1",
    ]


def test_cli_exposes_all_controlled_commands() -> None:
    parser = build_parser()
    for command in (
        "inspect",
        "snapshot",
        "rehearse",
        "export",
        "import",
        "compare",
        "report",
        "publish-check",
    ):
        assert any(
            (getattr(action, "choices", None) or {}).get(command) for action in parser._actions
        )


def test_rehearse_requires_database_centre_code() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "rehearse",
            "--source-db",
            "source.sqlite",
            "--source-media",
            "media",
            "--run-path",
            "run",
            "--destination-db",
            "target.sqlite",
            "--database-centre",
            " ec ",
        ]
    )
    assert args.database_centre == "EC"
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "rehearse",
                "--source-db",
                "source.sqlite",
                "--source-media",
                "media",
                "--run-path",
                "run",
                "--destination-db",
                "target.sqlite",
            ]
        )


def test_import_rejects_noncanonical_zip_member(tmp_path: Path) -> None:
    bundle = tmp_path / "alias.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("foo//bar", b"alias")
    with pytest.raises(ValueError, match="unsafe export member"):
        import_run(bundle, tmp_path / "imported")


def test_import_rejects_sqlite_sidecar_member(tmp_path: Path) -> None:
    bundle = tmp_path / "sidecar.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("target/target.sqlite-wal", b"stale")
    with pytest.raises(ValueError, match="SQLite sidecar"):
        import_run(bundle, tmp_path / "imported")


def test_compare_cli_digest_binds_database_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database, value in ((source, "one"), (target, "two")):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample VALUES (?)", (value,))
        connection.commit()
        connection.close()
    assert main(["compare", "--source-db", str(source), "--destination-db", str(target)]) == 2
    output = capsys.readouterr().out
    assert output.splitlines()[0] == "Comparison result: the comparison did not pass (BLOCKED)."
    assert _line_value(output, "Source database digest") != _line_value(
        output, "Target database digest"
    )
    assert _line_value(output, "Source content digest") != _line_value(
        output, "Target content digest"
    )
    assert len(_line_value(output, "Comparison digest")) == 64
    assert "{" not in output


def test_compare_cli_rejects_oversized_projection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
        connection.close()
    projection = tmp_path / "projection.json"
    projection.write_text(
        json.dumps({"database_sha256": "a" * 64, "rows": "x" * (8 * 1024 * 1024)}), encoding="utf-8"
    )
    assert (
        main(
            [
                "compare",
                "--source-db",
                str(source),
                "--destination-db",
                str(target),
                "--source-projection",
                str(projection),
                "--target-projection",
                str(projection),
            ]
        )
        == 1
    )
    error = capsys.readouterr().err
    assert error.strip() == (
        f"Compare the databases cannot be completed because the file {projection} is too "
        "large: the limit is 8 MB. Use a smaller file, then run the command again."
    )
    assert "ValueError" not in error


def test_cli_json_inputs_reject_symlinks_and_oversized_decisions(tmp_path: Path) -> None:
    decisions = tmp_path / "decisions.json"
    decisions.write_text(" " * (8 * 1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="too large"):
        cli_module._read_decisions(decisions)
    real = tmp_path / "real-projection.json"
    real.write_text("{}", encoding="utf-8")
    link = tmp_path / "decisions-link.json"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="symlink"):
        cli_module._read_projection(link)
    with pytest.raises(ValueError, match="symlink"):
        cli_module._read_decisions(link)


def test_publish_fresh_target_rejects_sqlite_sidecars(tmp_path: Path) -> None:
    destination = tmp_path / "new.sqlite"
    Path(f"{destination}-wal").write_bytes(b"stale")
    assert reports_module._fresh_destination(destination) is False
    assert reports_module._fresh_destination(tmp_path / "missing" / "new.sqlite") is False
    (tmp_path / "file-parent").write_bytes(b"not-a-directory")
    assert reports_module._fresh_destination(tmp_path / "file-parent" / "new.sqlite") is False


def test_report_and_candidate_json_inputs_are_bounded(tmp_path: Path) -> None:
    report_run = tmp_path / "report"
    report_run.mkdir()
    (report_run / "final-report.json").write_text(" " * (8 * 1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="too large"):
        read_final_report(report_run)
    candidate_run = tmp_path / "candidate"
    candidate_run.mkdir()
    (candidate_run / "candidate-manifest.json").write_text(
        " " * (8 * 1024 * 1024 + 1), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="too large"):
        verify_candidate_manifest(candidate_run / "candidate-manifest.json")
    bundle = tmp_path / "oversized-candidate.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("candidate-manifest.json", " " * (8 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="candidate manifest is too large"):
        import_run(bundle, tmp_path / "imported-candidate")


def test_read_final_report_rejects_invalid_counts_and_issue_count(tmp_path: Path) -> None:
    for index, (issue_count, counts) in enumerate(
        ((-1, {"issues": 0}), (0, {"issues": -1}), (0, {"issues": "0"}))
    ):
        run = tmp_path / f"report-{index}"
        run.mkdir()
        payload: dict[str, object] = {
            "format": "legacy-final-report-v2",
            "status": "FAILED",
            "stages": [],
            "issue_count": issue_count,
            "counts": counts,
            "reconciliation": {},
            "reconciliation_digest": reconciliation_payload_digest({}),
            "error": "synthetic",
        }

        payload["report_digest"] = final_report_payload_digest(payload)
        (run / "final-report.json").write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match="schema"):
            read_final_report(run)


def test_read_final_report_rejects_contradictory_signed_counts(tmp_path: Path) -> None:
    run = tmp_path / "contradictory"
    run.mkdir()
    payload: dict[str, object] = {
        "format": "legacy-final-report-v2",
        "status": "FAILED",
        "stages": [
            {
                "stage": "people",
                "status": "SUCCEEDED",
                "processed": 1,
                "issue_count": 0,
                "error": None,
            }
        ],
        "issue_count": 0,
        "counts": {"issues": 1, "stage:people:processed": 2, "stage:people:issues": 0},
        "reconciliation": {},
        "reconciliation_digest": reconciliation_payload_digest({}),
        "error": "synthetic",
    }
    payload["report_digest"] = final_report_payload_digest(payload)
    (run / "final-report.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="contradict"):
        read_final_report(run)


def test_read_final_report_preserves_verified_status_digest(tmp_path: Path) -> None:
    run = tmp_path / "sealed"
    run.mkdir()
    path = write_final_report(
        run,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["status"] = "SEALED"
    payload["report_digest"] = final_report_payload_digest(payload)
    path.chmod(0o600)
    path.write_text(json.dumps(payload), encoding="utf-8")
    verified = read_final_report(run)
    assert verified["status"] == "SEALED"
    assert verified["report_digest"] == final_report_payload_digest(verified)


def test_compare_rejects_sqlite_sidecar(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
        connection.close()
    (source.parent / f"{source.name}-wal").write_bytes(b"sidecar")
    with pytest.raises(ValueError, match="sidecar"):
        compare_source_target(source, target)


def test_stage_contract_rejects_missing_boundary() -> None:
    with pytest.raises(ValueError, match="source tables"):
        StageSpec("bad", ())
    with pytest.raises(ValueError, match="target models"):
        StageSpec("bad", ("source",))
    assert validate_stage_registry()


def test_semantic_payload_digest_excludes_operational_values() -> None:
    first = reconciliation_payload(
        source={"rows": 2, "run_id": "one", "created_at": "a"}, target={"rows": 2}
    )
    second = reconciliation_payload(
        source={"rows": 2, "run_id": "two", "created_at": "b"}, target={"rows": 2}
    )
    assert reconciliation_payload_digest(first) == reconciliation_payload_digest(second)


def test_manifest_identity_includes_media_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    source.write_bytes(b"source")
    media = tmp_path / "media"
    media.mkdir()
    media_file = media / "one.bin"
    media_file.write_bytes(b"one")
    captured: list[str] = []

    def fake_build_source_manifest(
        path: Path, *, config: object, media_manifest_digest: str
    ) -> SourceManifest:
        captured.append(media_manifest_digest)
        return SourceManifest(path, "db", "schema", (), (), media_manifest_digest)

    monkeypatch.setattr(cli_module, "build_source_manifest", fake_build_source_manifest)
    first, first_media_digest = _manifest_payload(source, media)
    media_file.write_bytes(b"two")
    second, second_media_digest = _manifest_payload(source, media)
    assert first_media_digest != second_media_digest
    assert first["source_identity_digest"] != second["source_identity_digest"]
    assert captured == [first_media_digest, second_media_digest]


def test_compare_projection_is_bound_to_database_bytes(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
        connection.close()
    with pytest.raises(ValueError, match="bound"):
        compare_source_target(
            source,
            target,
            source_projection={"database_sha256": "wrong"},
            target_projection={"database_sha256": "wrong"},
        )


def test_compare_rejects_empty_projection_content(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
        connection.close()
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    target_digest = hashlib.sha256(target.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="canonical schema"):
        compare_source_target(
            source,
            target,
            source_projection={"database_sha256": source_digest},
            target_projection={"database_sha256": target_digest},
        )


def test_compare_reuses_projection_binding_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
        connection.close()
    source_digest = reconcile_module._sha256(source)
    target_digest = reconcile_module._sha256(target)
    source_counts, source_canonical = reconcile_module._canonical_db_digest(source)
    target_counts, target_canonical = reconcile_module._canonical_db_digest(target)
    source_projection = {
        "database_sha256": source_digest,
        "canonical_sha256": reconciliation_payload_digest({"counts": source_counts, "rows": []}),
        "database_canonical_sha256": source_canonical,
        "counts": source_counts,
        "rows": [],
    }
    target_projection = {
        "database_sha256": target_digest,
        "canonical_sha256": reconciliation_payload_digest({"counts": target_counts, "rows": []}),
        "database_canonical_sha256": target_canonical,
        "counts": target_counts,
        "rows": [],
    }
    original_sha256 = reconcile_module._sha256
    mutated = False

    def mutate_target(path: Path) -> str:
        nonlocal mutated
        digest = original_sha256(path)
        if path == target and not mutated:
            target.write_bytes(target.read_bytes() + b"mutation")
            mutated = True
        return digest

    monkeypatch.setattr(reconcile_module, "_sha256", mutate_target)
    with pytest.raises(ValueError, match="changed during reconciliation"):
        compare_source_target(
            source,
            target,
            source_projection=source_projection,
            target_projection=target_projection,
        )


def test_compare_rejects_forged_projection_rows(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO sample VALUES (1, 'ok')")
        connection.commit()
        connection.close()

    def projection(database: Path) -> dict[str, object]:
        counts, database_canonical = reconcile_module._canonical_db_digest(database)
        rows = reconcile_module._database_projection_rows(database)
        return {
            "database_sha256": reconcile_module._sha256(database),
            "canonical_sha256": reconciliation_payload_digest({"counts": counts, "rows": rows}),
            "database_canonical_sha256": database_canonical,
            "counts": counts,
            "rows": rows,
        }

    source_projection = projection(source)
    target_projection = projection(target)
    forged_rows = [dict(row) for row in target_projection["rows"]]  # type: ignore[index]
    forged_rows[0]["key"] = "forged"
    forged_rows[0]["digest"] = hashlib.sha256(b"forged").hexdigest()
    target_projection["rows"] = forged_rows
    target_projection["canonical_sha256"] = reconciliation_payload_digest(
        {"counts": target_projection["counts"], "rows": forged_rows}
    )
    with pytest.raises(ValueError, match="projection content"):
        compare_source_target(
            source, target, source_projection=source_projection, target_projection=target_projection
        )


def test_compare_does_not_mutate_source_database(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target.sqlite"
    for database in (source, target):
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE sample (value BLOB)")
        connection.commit()
        connection.close()
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    compare_source_target(source, target)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_target_checks_accept_sealed_readonly_database(tmp_path: Path) -> None:
    target = tmp_path / "target.sqlite"
    head = current_alembic_head()
    connection = sqlite3.connect(target)
    try:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (head,))
        connection.commit()
    finally:
        connection.close()
    target.chmod(0o400)
    checks = run_target_checks(
        target,
        expected_alembic_head=head,
        uniqueness=(("alembic_version", ("version_num",)),),
    )
    assert checks["ok"] is True


def test_target_checks_and_candidate_publish_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = current_alembic_head()
    target = tmp_path / "target.sqlite"
    connection = sqlite3.connect(target)
    try:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (head,))
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT UNIQUE)")
        connection.execute("INSERT INTO sample VALUES (1, 'ok')")
        connection.commit()
    finally:
        connection.close()
    checks = run_target_checks(target, uniqueness=(("sample", ("value",)),))
    assert checks["ok"] is True
    publication_checks = run_target_checks(
        target,
        expected_alembic_head=head,
        uniqueness=(("alembic_version", ("version_num",)),),
        invariants=(
            ("alembic_head_present", "SELECT 1 WHERE (SELECT count(*) FROM alembic_version) < 1"),
        ),
    )
    assert publication_checks["ok"] is True
    assert run_target_checks(target, expected_alembic_head="wrong")["ok"] is False
    run = tmp_path / "run"
    (run / "target").mkdir(parents=True)
    (run / "target" / "target").write_bytes(target.read_bytes())
    _write_valid_mapping_bundle(run)
    missing_mapping = run / "mapping-bundle" / CANONICAL_MAPPING_FILES[-1]
    missing_mapping.unlink()
    with pytest.raises(ValueError, match="exact canonical files"):
        create_candidate_manifest(run, run_id="incomplete")
    missing_mapping.write_bytes(
        (
            Path(__file__).resolve().parents[1]
            / "app"
            / "legacy_migration"
            / "mappings"
            / CANONICAL_MAPPING_FILES[-1]
        ).read_bytes()
    )
    reconciliation = {
        "source_comparison": {"ok": True},
        "ledger": {"publishable": True},
    }
    write_final_report(
        run,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
        reconciliation=reconciliation,
    )
    candidate = create_candidate_manifest(run, run_id="run-id", reconciliation=reconciliation)
    manifest = verify_candidate_manifest(candidate)
    assert "mapping-bundle/tables.v1.json" in manifest["artefacts"]
    monkeypatch.setattr(reports_module, "MAX_EXPORT_TOTAL_BYTES", 1)
    with pytest.raises(ValueError, match="run evidence is too large"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=tmp_path / "bounded.sqlite",
            receipt=tmp_path / "bounded-receipt.json",
        )
    monkeypatch.setattr(reports_module, "MAX_EXPORT_TOTAL_BYTES", 512 * 1024 * 1024)
    monkeypatch.setattr(reconcile_module, "MAX_EXPORT_MEMBER_BYTES", 1)
    with pytest.raises(ValueError, match="export member is too large"):
        export_run(run, tmp_path / "oversized-export.zip")
    monkeypatch.setattr(reconcile_module, "MAX_EXPORT_MEMBER_BYTES", 100 * 1024 * 1024)
    export_run(run, tmp_path / "run-export.zip")
    for item in sorted(run.rglob("*"), key=lambda path: len(path.parts), reverse=True):
        item.chmod(0o400 if item.is_file() else 0o500)
    run.chmod(0o500)
    receipt = tmp_path / "receipt.json"
    result = publish_check(
        run,
        approve=manifest["candidate_digest"],
        destination=tmp_path / "fresh.sqlite",
        receipt=receipt,
    )
    assert result["status"] == "SUCCESS"
    with pytest.raises(ValueError, match="outside run"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=run / "inside.sqlite",
            receipt=tmp_path / "inside-receipt.json",
        )
    for item in run.rglob("*"):
        item.chmod(0o600 if item.is_file() else 0o700)
    run.chmod(0o700)
    target_copy = run / "target" / "target"
    run.chmod(0o700)
    target_copy.chmod(0o600)
    original_target_bytes = target_copy.read_bytes()
    connection = sqlite3.connect(target_copy)
    try:
        connection.execute("UPDATE alembic_version SET version_num = 'wrong'")
        connection.commit()
    finally:
        connection.close()
    (run / "candidate-manifest.json").unlink()
    wrong_candidate = create_candidate_manifest(
        run, run_id="wrong-head", reconciliation=reconciliation
    )
    wrong_manifest = verify_candidate_manifest(wrong_candidate)
    wrong_result = publish_check(
        run,
        approve=wrong_manifest["candidate_digest"],
        destination=tmp_path / "wrong-head.sqlite",
        receipt=tmp_path / "wrong-head-receipt.json",
    )
    assert wrong_result["status"] == "BLOCKED"
    assert wrong_result["checks"]["target_integrity"] is False
    target_copy.write_bytes(original_target_bytes)
    (run / "candidate-manifest.json").unlink()
    candidate = create_candidate_manifest(
        run, run_id="run-id-restored", reconciliation=reconciliation
    )
    manifest = verify_candidate_manifest(candidate)
    (run / "unlisted.json").write_text("unbound", encoding="utf-8")
    with pytest.raises(ValueError, match="unlisted"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=tmp_path / "unlisted-target.sqlite",
            receipt=tmp_path / "unlisted-receipt.json",
        )
    (run / "unlisted.json").unlink()
    default_receipt = tmp_path / "run.publish-receipt.json"
    with pytest.raises(ValueError, match="must not equal destination"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=default_receipt,
        )
    with pytest.raises(ValueError, match="must not equal destination"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=tmp_path / "collision.sqlite",
            receipt=tmp_path / "collision.sqlite",
        )
    sentinel = tmp_path / "sentinel"
    (sentinel / "target").mkdir(parents=True)
    (sentinel / "target" / "target.sqlite").write_bytes(target.read_bytes())
    _write_valid_mapping_bundle(sentinel)
    sentinel_reconciliation = {
        "source_comparison": {"ok": False},
        "source_comparison_ok": True,
        "ledger": {"publishable": True},
    }
    write_final_report(
        sentinel,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
        reconciliation=sentinel_reconciliation,
    )
    sentinel_candidate = create_candidate_manifest(
        sentinel,
        run_id="sentinel",
        reconciliation={"rows": 1},
    )
    for item in sorted(sentinel.rglob("*"), key=lambda path: len(path.parts), reverse=True):
        item.chmod(0o400 if item.is_file() else 0o500)
    blocked = publish_check(
        sentinel,
        approve=json.loads(sentinel_candidate.read_text())["candidate_digest"],
        destination=tmp_path / "other.sqlite",
        receipt=tmp_path / "sentinel-receipt.json",
    )
    alias = tmp_path / "run-alias"
    alias.symlink_to(run, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        verify_candidate_manifest(alias / "candidate-manifest.json")
    assert blocked["status"] == "BLOCKED"
    assert blocked["checks"]["reconciliation_binding"] is False
    assert blocked["checks"]["source_comparison_ok"] is False


def test_publish_rechecks_target_digest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "target.sqlite"
    connection = sqlite3.connect(target)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()
    run = tmp_path / "run"
    target_copy = run / "target"
    target_copy.mkdir(parents=True)
    target_copy = target_copy / "target.sqlite"
    target_copy.write_bytes(target.read_bytes())
    _write_valid_mapping_bundle(run)
    reconciliation = {
        "source_comparison": {"ok": True},
        "ledger": {"publishable": True},
    }
    write_final_report(
        run,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
        reconciliation=reconciliation,
    )
    candidate = create_candidate_manifest(run, run_id="run-id", reconciliation=reconciliation)
    manifest = verify_candidate_manifest(candidate)
    original_sha256 = reports_module._sha256
    mutated = False

    def mutate_after_binding(path: Path) -> str:
        nonlocal mutated
        digest = original_sha256(path)
        if path == target_copy and not mutated:
            target_copy.write_bytes(target_copy.read_bytes() + b"mutation")
            mutated = True
        return digest

    monkeypatch.setattr(reports_module, "_sha256", mutate_after_binding)
    result = publish_check(
        run,
        approve=manifest["candidate_digest"],
        destination=tmp_path / "fresh.sqlite",
        receipt=tmp_path / "receipt.json",
    )
    assert result["status"] == "BLOCKED"
    assert result["checks"]["target_integrity"] is False


def test_publish_rejects_malformed_retired_archive(tmp_path: Path) -> None:
    target = tmp_path / "target.sqlite"
    connection = sqlite3.connect(target)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()
    run = tmp_path / "run"
    (run / "target").mkdir(parents=True)
    (run / "target" / "target.sqlite").write_bytes(target.read_bytes())
    _write_valid_mapping_bundle(run)
    (run / "retired-archive.zip").write_bytes(b"not-an-encrypted-archive")
    reconciliation = {
        "source_comparison": {"ok": True},
        "ledger": {"publishable": True},
    }
    write_final_report(
        run,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
        reconciliation=reconciliation,
    )
    candidate = create_candidate_manifest(
        run,
        run_id="run-id",
        reconciliation=reconciliation,
        archive_path=run / "retired-archive.zip",
    )
    manifest = verify_candidate_manifest(candidate)
    passphrase = tmp_path / "passphrase"
    passphrase.write_text("secret\n", encoding="utf-8")
    with pytest.raises(ValueError, match="retired archive verification failed"):
        publish_check(
            run,
            approve=manifest["candidate_digest"],
            destination=tmp_path / "fresh.sqlite",
            receipt=tmp_path / "receipt.json",
            passphrase_file=passphrase,
        )


def test_publish_blocks_nonempty_issue_evidence(tmp_path: Path) -> None:
    target = tmp_path / "target.sqlite"
    connection = sqlite3.connect(target)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()
    run = tmp_path / "run"
    (run / "target").mkdir(parents=True)
    (run / "target" / "target.sqlite").write_bytes(target.read_bytes())
    _write_valid_mapping_bundle(run)
    (run / "issues.json").write_text('[{"issue_id":"issue-1"}]\n', encoding="utf-8")
    (run / "issue-details.jsonl").write_text('{"issue_id":"issue-1"}\n', encoding="utf-8")
    reconciliation = {
        "source_comparison": {"ok": True},
        "ledger": {"publishable": True},
    }
    write_final_report(
        run,
        status=ReportStatus.SUCCESS,
        stages=tuple(
            {"stage": stage.name, "status": "SUCCEEDED"}
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ),
        reconciliation=reconciliation,
    )
    candidate = create_candidate_manifest(run, run_id="run-id", reconciliation=reconciliation)
    manifest = verify_candidate_manifest(candidate)
    for item in sorted(run.rglob("*"), key=lambda path: len(path.parts), reverse=True):
        item.chmod(0o400 if item.is_file() else 0o500)
    run.chmod(0o500)
    result = publish_check(
        run,
        approve=manifest["candidate_digest"],
        destination=tmp_path / "fresh.sqlite",
        receipt=tmp_path / "receipt.json",
    )
    assert result["status"] == "BLOCKED"
    assert result["checks"]["issue_evidence"] is False


def test_reconcile_ledgers_rejects_unknown_disposition() -> None:
    summary = reconcile_ledgers([{"disposition": "UNKNOWN"}])
    assert summary["invalid_dispositions"] == ["UNKNOWN"]
    assert summary["publishable"] is False


def test_safe_run_paths_reject_symlinked_parent(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        safe_path(link / "new-run")


def test_security_retired_projection_requires_exact_digests() -> None:
    summary = reconcile_ledgers(
        [
            {
                "disposition": "SECURITY_RETIRED",
                "archive_ref": "archive:django-session-sha256:abc",
                "source_row_hash": "row",
            }
        ],
        archive_projection=[{"archive_ref": "archive:django-session-sha256:abc"}],
        security_retired=[{"row_digests": ["different-row"]}],
    )
    assert "security_retired_row_hash_mismatch" in summary["archive_references_missing"]
    assert summary["publishable"] is False


def test_security_retired_projection_matches_row_and_key_digests() -> None:
    summary = reconcile_ledgers(
        [
            {
                "disposition": "SECURITY_RETIRED",
                "archive_ref": "archive:django-session-sha256:abc",
                "source_row_hash": "row",
            }
        ],
        archive_projection=[{"archive_ref": "archive:django-session-sha256:abc"}],
        security_retired=[{"sha256": "abc", "row_digests": ["row"]}],
    )
    assert summary["publishable"] is True


def test_reconcile_ledgers_rejects_unknown_media_disposition() -> None:
    summary = reconcile_ledgers([], media_projection=[{"disposition": "UNKNOWN"}])
    assert summary["invalid_media_dispositions"] == ["UNKNOWN"]
    assert summary["publishable"] is False


def test_final_report_rejects_symlinked_run_path(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        write_final_report(link, status=ReportStatus.SUCCESS)


def test_final_report_payload_digest_binds_terminal_fields(tmp_path: Path) -> None:
    run = tmp_path / "tampered"
    run.mkdir()
    report_path = write_final_report(run, status=ReportStatus.SUCCESS, counts={"people": 1})
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["counts"] == {"people": 1}
    payload["status"] = "BLOCKED"
    report_path.chmod(0o600)
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="payload digest"):
        read_final_report(run)


def test_final_report_rejects_incomplete_stage_record(tmp_path: Path) -> None:
    run = tmp_path / "incomplete-stage"
    run.mkdir()
    report_path = write_final_report(
        run, status=ReportStatus.BLOCKED, stages=({"stage": "people", "status": "SUCCEEDED"},)
    )
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    payload["stages"] = [{"stage": "people", "status": "SUCCEEDED"}]
    payload["report_digest"] = final_report_payload_digest(payload)
    report_path.chmod(0o600)
    report_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="stage record"):
        read_final_report(run)


def test_final_report_rejects_partial_success_stage_set(tmp_path: Path) -> None:
    run = tmp_path / "partial-success"
    run.mkdir()
    write_final_report(
        run, status=ReportStatus.SUCCESS, stages=({"stage": "people", "status": "SUCCEEDED"},)
    )
    with pytest.raises(ValueError, match="stages are incomplete"):
        read_final_report(run)


def test_runner_final_report_includes_required_schema_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    import app.legacy_migration.runner as runner_module
    from app.legacy_migration.types import RunStatus, StageResult

    run = tmp_path / "runner-report"
    run.mkdir()
    runner_module._write_final_report(
        run,
        RunStatus.SUCCEEDED,
        [
            StageResult(
                stage.name, RunStatus.SUCCEEDED, processed=2 if stage.name == "people" else 0
            )
            for stage in FIXED_STAGE_REGISTRY
            if stage.name != "archive"
        ],
        ["issue-1"],
        counts={"source:people": 2},
    )
    report = read_final_report(run)
    assert report["issue_count"] == 1
    assert report["counts"] == {"source:people": 2}


def test_blocked_report_is_not_publishable(tmp_path: Path) -> None:
    run = tmp_path / "blocked"
    run.mkdir()
    write_final_report(run, status=ReportStatus.BLOCKED, issues=({"issue_id": "x"},))
    with pytest.raises((FileNotFoundError, ValueError)):
        publish_check(
            run,
            approve="x",
            destination=tmp_path / "fresh.sqlite",
            receipt=tmp_path / "receipt.json",
        )


def test_rehearse_without_application_revision_prints_the_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("APP_REVISION", raising=False)
    fixture = build_legacy_database(tmp_path / "source")

    assert main(_rehearse_args(fixture, tmp_path)[:-2]) == 1

    captured = capsys.readouterr()
    assert captured.err.strip() == (
        "Rehearse the migration cannot be completed because the option "
        "--application-revision is missing. Add --application-revision with the app "
        "revision, or set APP_REVISION, then run the command again."
    )
    assert "ValueError" not in captured.err
    assert captured.out == ""
    assert not (tmp_path / "run").exists()


def test_rehearse_with_an_existing_destination_prints_its_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    destination = tmp_path / "out" / "target.sqlite"
    destination.parent.mkdir()
    destination.write_bytes(b"invented earlier target")

    assert main(_rehearse_args(fixture, tmp_path)) == 1

    assert capsys.readouterr().err.strip() == (
        "Rehearse the migration cannot be completed because the destination database "
        f"{destination} already exists. Choose a new --destination-db, or move the old "
        "file away, then run the command again."
    )


def test_rehearse_prints_the_stage_that_stopped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.legacy_migration.runner as runner_module
    from app.legacy_migration.types import RunStatus, StageResult

    def stop(_context: object) -> StageResult:
        return StageResult("references", RunStatus.FAILED, error="invented stop for this test")

    monkeypatch.setattr(runner_module, "migrate_references", stop)
    fixture = build_legacy_database(tmp_path / "source")

    assert main(_rehearse_args(fixture, tmp_path)) == 2

    captured = capsys.readouterr()
    report_path = tmp_path / "run" / "final-report.json"
    errors = captured.err.splitlines()
    assert errors[0] == (
        "Rehearse the migration cannot be completed because the references stage stopped. "
        "Correct the cause in the error below, then run the command again."
    )
    assert "Stage: references" in errors
    assert "Error: invented stop for this test" in errors
    assert f"Final report: {report_path}" in errors
    assert report_path.is_file()
    assert "Migration result: failed (FAILED)" in captured.out.splitlines()


def test_blocked_rehearsal_prints_progress_and_the_final_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    run = tmp_path / "run"

    assert main(_rehearse_args(fixture, tmp_path)) == 2

    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert lines[0] == (
        "Stage reference finished (SUCCEEDED): 23 migrated (MIGRATE), "
        "1 migrated with a recorded change (TRANSFORMED)"
    )
    assert "Stage references finished (SUCCEEDED): no v1 rows recorded" in lines
    assert "Migration result: blocked (BLOCKED)" in lines
    assert f"Source file: {fixture.database_path}" in lines
    assert "Database centre: EC" in lines
    assert f"Migrated database: {run / 'target' / 'target.sqlite'}" in lines
    assert f"Run folder: {run}" in lines
    stages = _section(lines, "Stages:")
    assert stages[0] == "  reference: finished (SUCCEEDED), 26 rows processed"
    assert "  people: blocked (BLOCKED), 5 rows processed, 1 open question" in stages
    assert len(stages) == 10
    tables = _section(lines, "Rows by v1 table:")
    assert "  sangat_person: 2 migrated (MIGRATE), 1 held for review (QUARANTINED)" in tables
    assert len(tables) < 40
    assert _section(lines, "References given:") == [
        "  sevadars: 2",
        "  sangat members: 2",
        "  families: 1",
    ]
    questions = _section(lines, "Open questions: 16")
    assert (
        "  SEVA_SCOPE_CONFLICT (2): assignment centre, event, sevadar and area scopes conflict"
        in questions
    )
    assert f"  Question list: {run / 'issues.json'}" in questions
    assert f"  Question details: {run / 'issue-details.jsonl'}" in questions
    assert lines[-1] == (
        "Next step: answer the open questions in a decisions file, then run rehearse again "
        "with --decisions FILE."
    )


def test_report_prints_the_same_summary_as_the_rehearsal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    assert main(_rehearse_args(fixture, tmp_path)) == 2
    rehearsal = capsys.readouterr().out

    assert main(["report", "--run-path", str(tmp_path / "run")]) == 2

    report = capsys.readouterr().out
    assert report.startswith("Migration result: blocked (BLOCKED)\n")
    assert rehearsal.endswith(report)


def test_inspect_and_snapshot_print_plain_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    source = ["--source-db", str(fixture.database_path), "--source-media", str(fixture.media_root)]
    tables = len(_manifest_payload(fixture.database_path, fixture.media_root)[0]["tables"])
    run = tmp_path / "snapshot"

    assert main(["inspect", *source]) == 0
    inspected = capsys.readouterr().out
    assert main(["snapshot", *source, "--run-path", str(run)]) == 0
    snapshot = capsys.readouterr().out

    assert inspected.splitlines()[0] == f"Inspection finished: {tables} v1 tables."
    assert snapshot.splitlines()[0] == f"Snapshot taken in {run}: {tables} v1 tables."
    for label in ("Source database digest", "Media digest"):
        assert _line_value(snapshot, label) == _line_value(inspected, label)
        assert len(_line_value(inspected, label)) == 64


def _assert_plain(message: str) -> None:
    for internal in ("Error", "Errno", "usage:", "archive_destination", "passphrase_file", "type:"):
        assert internal not in message, message


def test_rehearse_with_a_wrong_decisions_path_names_the_option(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    decisions = tmp_path / "missing-decisions.json"

    assert main([*_rehearse_args(fixture, tmp_path), "--decisions", str(decisions)]) == 1

    error = capsys.readouterr().err
    assert error.strip() == (
        f"Rehearse the migration cannot be completed because the file {decisions} given with "
        "--decisions does not exist. Check the path given with --decisions, then run the "
        "command again."
    )
    _assert_plain(error)


def test_rehearse_with_archive_but_no_passphrase_file_stops_before_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    archive = tmp_path / "retired.zip"

    assert main([*_rehearse_args(fixture, tmp_path), "--archive", str(archive)]) == 1

    error = capsys.readouterr().err
    assert error.strip() == (
        "Rehearse the migration cannot be completed because the option --archive is given "
        "without --passphrase-file. Add --passphrase-file with the file that holds the archive "
        "passphrase, or leave out --archive, then run the command again."
    )
    _assert_plain(error)
    assert not (tmp_path / "run").exists()
    assert not (tmp_path / "out").exists()


def test_unreadable_source_database_names_the_file_and_the_cause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    fixture.database_path.chmod(0o000)
    try:
        code = main(
            [
                "inspect",
                "--source-db",
                str(fixture.database_path),
                "--source-media",
                str(fixture.media_root),
            ]
        )
    finally:
        fixture.database_path.chmod(0o600)

    assert code == 1
    error = capsys.readouterr().err
    assert error.strip() == (
        "Inspect the v1 database cannot be completed because the file "
        f"{fixture.database_path} given with --source-db cannot be read: permission denied. "
        "Give your user read access to the file, then run the command again."
    )
    _assert_plain(error)


def test_folder_the_tool_cannot_write_gives_the_path_and_a_plain_cause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    locked = tmp_path / "locked"
    locked.mkdir()
    run = locked / "run"
    locked.chmod(0o500)
    try:
        code = main(
            [
                "snapshot",
                "--source-db",
                str(fixture.database_path),
                "--source-media",
                str(fixture.media_root),
                "--run-path",
                str(run),
            ]
        )
    finally:
        locked.chmod(0o700)

    assert code == 1
    error = capsys.readouterr().err
    assert error.strip() == (
        f"Take a snapshot cannot be completed because the path {run} could not be used: "
        "permission denied. Correct the cause named in this message, then run the command again."
    )
    _assert_plain(error)


def test_missing_required_option_prints_the_refusal_and_exits_with_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    args = _rehearse_args(fixture, tmp_path)
    centre = args.index("--database-centre")
    del args[centre : centre + 2]

    with pytest.raises(SystemExit) as stopped:
        main(args)

    assert stopped.value.code == 2
    error = capsys.readouterr().err
    assert error.strip() == (
        "Rehearse the migration cannot be completed because the option --database-centre is "
        "missing. Add --database-centre with a value, then run the command again."
    )
    _assert_plain(error)


def test_bad_database_centre_value_prints_the_refusal_and_exits_with_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    args = _rehearse_args(fixture, tmp_path)
    args[args.index("--database-centre") + 1] = "bad code!"

    with pytest.raises(SystemExit) as stopped:
        main(args)

    assert stopped.value.code == 2
    error = capsys.readouterr().err
    assert error.strip() == (
        "Rehearse the migration cannot be completed because the value given with "
        "--database-centre is not valid: 'bad code!' is not 1 to 10 letters, numbers, hyphens "
        "or underscores. Correct the value given with --database-centre, then run the command "
        "again."
    )
    _assert_plain(error)
