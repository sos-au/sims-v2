"""Explicit, operator-facing commands for per-centre legacy migration."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.reconcile import (
    compare_source_target,
    export_run,
    import_run,
    reconciliation_payload_digest,
    safe_path,
    validate_stage_registry,
)
from app.legacy_migration.reports import publish_check, read_final_report
from app.legacy_migration.source import SourceConfig, build_source_manifest


def _path(value: str) -> Path:
    path = Path(value).expanduser()
    if not str(path).strip() or "\x00" in str(path):
        raise argparse.ArgumentTypeError("path is required")
    return path


def _database_centre_code(value: str) -> str:
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError("database centre code is required")
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", code):
        raise argparse.ArgumentTypeError("database centre code must be 1-10 letters or numbers")
    return code


def _required(parser: argparse.ArgumentParser, name: str, **kwargs: Any) -> None:
    parser.add_argument(name, type=_path, required=True, **kwargs)


def _common_source(parser: argparse.ArgumentParser) -> None:
    _required(parser, "--source-db", help="explicit source SQLite database")
    _required(parser, "--source-media", help="explicit source media directory")
    _required(parser, "--run-path", help="explicit protected run directory")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.legacy_migration", description="Controlled per-centre legacy migration"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="inspect an immutable source")
    _required(inspect, "--source-db")
    _required(inspect, "--source-media")
    snapshot = commands.add_parser("snapshot", help="write an immutable source snapshot")
    _common_source(snapshot)
    rehearse = commands.add_parser("rehearse", help="run a disposable fresh-target rehearsal")
    _common_source(rehearse)
    rehearse.add_argument("--database-centre", type=_database_centre_code, required=True)
    _required(rehearse, "--destination-db", help="new disposable target database")
    rehearse.add_argument("--source-system", default="legacy-django")
    rehearse.add_argument("--application-revision", default=os.getenv("APP_REVISION"))
    rehearse.add_argument("--decisions", type=_path)
    rehearse.add_argument("--archive", type=_path)
    rehearse.add_argument("--passphrase-file", type=_path)
    export = commands.add_parser("export", help="export sealed run evidence")
    _required(export, "--run-path")
    _required(export, "--output")
    export.add_argument("--passphrase-file", type=_path)
    importing = commands.add_parser("import", help="verify and import sealed run evidence")
    _required(importing, "--bundle")
    _required(importing, "--run-path")
    importing.add_argument("--passphrase-file", type=_path)
    compare = commands.add_parser("compare", help="compare explicit source and target projections")
    _required(compare, "--source-db")
    _required(compare, "--destination-db")
    compare.add_argument("--source-projection", type=_path)
    compare.add_argument("--target-projection", type=_path)
    report = commands.add_parser("report", help="read a protected final report")
    _required(report, "--run-path")
    publish = commands.add_parser("publish-check", help="check approval without promotion")
    _required(publish, "--run", help="sealed run directory")
    publish.add_argument("--approve", required=True, help="candidate digest approval")
    _required(publish, "--destination-db", help="fresh destination database path")
    publish.add_argument("--receipt", type=_path, required=True, help="external receipt path")
    publish.add_argument("--passphrase-file", type=_path)
    publish.add_argument("--qr-key-fingerprint", help="destination SECRET_KEY fingerprint")
    return parser


def _manifest_payload(source_db: Path, source_media: Path) -> tuple[dict[str, Any], str]:
    source_db = safe_path(source_db, must_exist=True)
    source_media = safe_path(source_media, must_exist=True, directory=True)
    media = build_media_manifest(source_media)
    media_digest = media_manifest_digest(media)
    manifest = build_source_manifest(
        source_db, config=SourceConfig(), media_manifest_digest=media_digest
    )
    payload = dataclasses.asdict(manifest)
    payload["source_path"] = str(source_db)
    payload["media_manifest_digest"] = media_digest
    return payload, media_digest


def _read_bounded_json(path: Path) -> Any:
    safe_file = safe_path(path, must_exist=True)
    raw = safe_file.read_bytes()
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("JSON input file is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("JSON input file must be UTF-8") from error
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > 32:
                raise ValueError("JSON input nesting is too deep")
        elif character in "]}":
            depth -= 1
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError("JSON input is invalid") from error


def _read_projection(path: Path) -> dict[str, Any]:
    projection = _read_bounded_json(path)
    if not isinstance(projection, dict) or len(projection) > 10_000:
        raise ValueError("projection must be a bounded JSON object")
    return projection


def _read_decisions(path: Path) -> tuple[dict[str, Any], ...]:
    values = _read_bounded_json(path)
    if isinstance(values, dict):
        values = values.get("decisions")
    if (
        not isinstance(values, list)
        or len(values) > 10_000
        or not all(isinstance(value, dict) for value in values)
    ):
        raise ValueError("decisions must be a bounded JSON list or object")
    return tuple(values)


def _write_snapshot(source_db: Path, source_media: Path, run_path: Path) -> dict[str, Any]:
    run_root = safe_path(run_path)
    if os.path.lexists(run_root):
        raise ValueError("run path already exists")
    try:
        return _write_snapshot_unchecked(source_db, source_media, run_root)
    except BaseException:
        if os.path.lexists(run_root):
            shutil.rmtree(run_root, ignore_errors=True)
        raise


def _write_snapshot_unchecked(
    source_db: Path, source_media: Path, run_path: Path
) -> dict[str, Any]:
    source_db = safe_path(source_db, must_exist=True)
    source_media = safe_path(source_media, must_exist=True, directory=True)
    run_path = safe_path(run_path)
    if (
        source_media == run_path
        or source_media in run_path.parents
        or run_path in source_media.parents
    ):
        raise ValueError("snapshot run path must be outside source media")
    if os.path.lexists(run_path):
        raise ValueError("run path already exists")
    payload, media_digest = _manifest_payload(source_db, source_media)
    run_path.mkdir(parents=True, mode=0o700)
    shutil.copy2(source_db, run_path / "source.sqlite")
    media_manifest = []
    media_target = run_path / "source-media"
    media_target.mkdir(parents=True, exist_ok=True)
    for item in sorted(source_media.rglob("*")):
        relative = item.relative_to(source_media)
        if item.is_symlink():
            shutil.rmtree(run_path, ignore_errors=True)
            raise ValueError("source media must not contain symlinks")
        if item.is_dir():
            (media_target / relative).mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target = media_target / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            media_manifest.append(
                {
                    "relative_path": relative.as_posix(),
                    "sha256": hashlib.sha256(item.read_bytes()).hexdigest(),
                    "size": item.stat().st_size,
                }
            )
    copied_sha256 = hashlib.sha256((run_path / "source.sqlite").read_bytes()).hexdigest()
    if copied_sha256 != payload["source_sha256"]:
        shutil.rmtree(run_path)
        raise ValueError("source changed while snapshot was copied")
    copied_media_digest = media_manifest_digest(build_media_manifest(media_target))
    if copied_media_digest != media_digest:
        shutil.rmtree(run_path)
        raise ValueError("source media changed while snapshot was copied")
    (run_path / "source-manifest.json").write_text(
        json.dumps(payload, default=str, sort_keys=True) + "\n", encoding="utf-8"
    )
    (run_path / "media-manifest.json").write_text(
        json.dumps(media_manifest, sort_keys=True) + "\n", encoding="utf-8"
    )
    for item in sorted(run_path.rglob("*"), key=lambda path: len(path.parts), reverse=True):
        if item.is_file():
            item.chmod(0o400)
        elif item.is_dir():
            item.chmod(0o500)
    run_path.chmod(0o500)
    return {
        "source_digest": payload["source_sha256"],
        "media_digest": media_digest,
        "tables": len(payload["tables"]),
    }


def _summary(payload: dict[str, Any]) -> None:
    safe = {
        key: value
        for key, value in payload.items()
        if key
        in {
            "status",
            "source_digest",
            "media_digest",
            "reconciliation_digest",
            "candidate_digest",
            "tables",
            "accepted",
            "counts",
            "receipt",
            "source_db_sha256",
            "target_db_sha256",
            "source_canonical_sha256",
            "target_canonical_sha256",
        }
    }
    print(json.dumps(safe, sort_keys=True, separators=(",", ":")))


def _retain_rehearsal_evidence(result: Any, run_path: Path) -> None:
    run_path = safe_path(run_path)
    if os.path.lexists(run_path):
        raise ValueError("run path already exists")
    source = (
        result.candidate_manifest.parent
        if result.candidate_manifest is not None
        else result.target_db.parent.parent
    )
    if not source.is_dir():
        raise ValueError("migration did not produce a run evidence directory")
    shutil.copytree(source, run_path)
    for item in sorted(source.rglob("*"), key=lambda path: len(path.parts)):
        item.chmod(0o600 if item.is_file() else 0o700)
    source.chmod(0o700)
    shutil.rmtree(source)
    if source.exists():
        raise RuntimeError("failed to remove rehearsal staging evidence")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        validate_stage_registry()
        if args.command == "inspect":
            payload, media_digest = _manifest_payload(args.source_db, args.source_media)
            _summary(
                {
                    "source_digest": payload["source_sha256"],
                    "media_digest": media_digest,
                    "tables": len(payload["tables"]),
                }
            )
            return 0
        if args.command == "snapshot":
            _summary(_write_snapshot(args.source_db, args.source_media, args.run_path))
            return 0
        if args.command == "rehearse":
            rehearsal_destination = safe_path(args.destination_db)
            if os.path.lexists(rehearsal_destination):
                raise ValueError("rehearsal destination already exists")
            source_media = safe_path(args.source_media, must_exist=True, directory=True)
            rehearsal_run_path = safe_path(args.run_path)
            if (
                source_media == rehearsal_run_path
                or source_media in rehearsal_run_path.parents
                or rehearsal_run_path in source_media.parents
            ):
                raise ValueError("rehearsal run path must be outside source media")
            if (
                rehearsal_destination == rehearsal_run_path
                or rehearsal_destination in rehearsal_run_path.parents
                or rehearsal_run_path in rehearsal_destination.parents
            ):
                raise ValueError("rehearsal destination and run path must be separate")
            decisions: tuple[dict[str, Any], ...] = ()
            if args.decisions:
                decisions = _read_decisions(args.decisions)
            if not args.application_revision:
                raise ValueError("--application-revision is required")
            from app.legacy_migration.runner import run_migration

            rehearsal_destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix="legacy-rehearsal-",
                dir=rehearsal_destination.parent,
            ) as temporary:
                rehearsal_archive = (
                    Path(temporary) / "retired-archive.zip" if args.archive else None
                )
                result = run_migration(
                    args.source_db,
                    source_media,
                    rehearsal_destination,
                    database_centre_code=args.database_centre,
                    source_system=args.source_system,
                    application_revision=args.application_revision,
                    decisions=decisions,
                    archive_destination=rehearsal_archive,
                    passphrase_file=args.passphrase_file,
                    publish=False,
                )
                _retain_rehearsal_evidence(result, rehearsal_run_path)
            if args.archive and result.status.value in {"SEALED", "SUCCEEDED"}:
                archive_output = safe_path(args.archive)
                if archive_output == source_media or source_media in archive_output.parents:
                    raise ValueError("archive output must be outside source media")
                if os.path.lexists(archive_output):
                    raise ValueError("archive output already exists")
                if (
                    archive_output == rehearsal_run_path
                    or rehearsal_run_path in archive_output.parents
                ):
                    raise ValueError("archive output must be outside run path")
                staged_archive = rehearsal_run_path / "retired-archive.zip"
                if not staged_archive.is_file():
                    raise ValueError("rehearsal did not produce requested archive")
                shutil.copy2(staged_archive, archive_output)
                archive_output.chmod(0o400)
            report = read_final_report(rehearsal_run_path)
            candidate = (
                json.loads(
                    (rehearsal_run_path / "candidate-manifest.json").read_text(encoding="utf-8")
                )
                if (rehearsal_run_path / "candidate-manifest.json").is_file()
                else {}
            )
            payload = {
                "status": result.status.value,
                "reconciliation_digest": report.get("reconciliation_digest"),
                "candidate_digest": candidate.get("candidate_digest"),
                "stages": len(result.stages),
            }
            _summary(payload)
            return 0 if result.status.value in {"SEALED", "SUCCEEDED"} else 2
        if args.command == "export":
            output = export_run(args.run_path, args.output, passphrase_file=args.passphrase_file)
            manifest = json.loads(
                (args.run_path / "candidate-manifest.json").read_text(encoding="utf-8")
            )
            _summary({"status": "SUCCESS", "candidate_digest": manifest.get("candidate_digest")})
            return 0
        if args.command == "import":
            output = import_run(args.bundle, args.run_path, passphrase_file=args.passphrase_file)
            _summary({"status": "SUCCESS", "run_path": str(output)})
            return 0
        if args.command == "compare":
            for database in (args.source_db, args.destination_db):
                if database.is_symlink() or not database.is_file():
                    raise ValueError("compare databases must be existing regular files")
            if (args.source_projection is None) != (args.target_projection is None):
                raise ValueError("source and target projections must be supplied together")
            source_projection = (
                _read_projection(args.source_projection) if args.source_projection else None
            )
            target_projection = (
                _read_projection(args.target_projection) if args.target_projection else None
            )
            comparison = compare_source_target(
                args.source_db,
                args.destination_db,
                source_projection=source_projection,
                target_projection=target_projection,
            )
            status = "SUCCESS" if comparison["ok"] else "BLOCKED"
            comparison_payload = {
                "source": {
                    "counts": comparison["source_counts"],
                    "canonical_sha256": comparison["source_canonical_sha256"],
                    "database_sha256": comparison["source_db_sha256"],
                },
                "target": {
                    "counts": comparison["target_counts"],
                    "canonical_sha256": comparison["target_canonical_sha256"],
                    "database_sha256": comparison["target_db_sha256"],
                },
            }
            summary_digest = reconciliation_payload_digest(comparison_payload)
            _summary(
                {
                    "status": status,
                    "counts": {
                        "source": sum(comparison["source_counts"].values()),
                        "target": sum(comparison["target_counts"].values()),
                    },
                    "source_db_sha256": comparison["source_db_sha256"],
                    "target_db_sha256": comparison["target_db_sha256"],
                    "source_canonical_sha256": comparison["source_canonical_sha256"],
                    "target_canonical_sha256": comparison["target_canonical_sha256"],
                    "reconciliation_digest": summary_digest,
                }
            )
            return 0 if comparison["ok"] else 2
        if args.command == "report":
            report = read_final_report(args.run_path)
            _summary(
                {
                    "status": report["status"],
                    "counts": report.get("counts", {}),
                    "reconciliation_digest": report.get("reconciliation_digest"),
                }
            )
            return 0 if report["status"] == "SUCCESS" else 2 if report["status"] == "BLOCKED" else 1
        if args.command == "publish-check":
            publish_result = publish_check(
                args.run,
                approve=args.approve,
                destination=args.destination_db,
                receipt=args.receipt,
                destination_qr_digest_key_fingerprint=args.qr_fingerprint,
                passphrase_file=args.passphrase_file,
            )
            _summary(
                {
                    "status": publish_result["status"],
                    "accepted": publish_result["status"] == "SUCCESS",
                    "candidate_digest": publish_result["candidate_digest"],
                    "receipt": publish_result["receipt"],
                }
            )
            return 0 if publish_result["status"] == "SUCCESS" else 2
    except Exception as error:
        print(
            json.dumps(
                {"status": "FAILED", "error": type(error).__name__},
                sort_keys=True,
                separators=(",", ":"),
            ),
            file=sys.stderr,
        )
        return 1
    return 1


__all__ = ["build_parser", "main"]
