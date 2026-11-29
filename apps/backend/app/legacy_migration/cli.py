"""Explicit, operator-facing commands for per-centre legacy migration."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NoReturn

from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.reconcile import (
    compare_source_target,
    export_run,
    import_run,
    reconciliation_payload_digest,
    safe_path,
    validate_stage_registry,
)
from app.legacy_migration.reports import (
    outcome_text,
    publish_check,
    read_final_report,
    run_summary_lines,
    stage_status_text,
)
from app.legacy_migration.source import SourceConfig, build_source_manifest
from app.legacy_migration.types import RunStatus, StageResult
from app.services.card_messages import refusal

_ACTIONS = {
    "inspect": "Inspect the v1 database",
    "snapshot": "Take a snapshot",
    "rehearse": "Rehearse the migration",
    "export": "Export the run",
    "import": "Import the run",
    "compare": "Compare the databases",
    "report": "Show the run report",
    "publish-check": "Check the run for publishing",
}
_TOOL_ACTION = "Run the migration tool"
_COMMAND_NAMES = "inspect, snapshot, rehearse, export, import, compare, report or publish-check"
_GENERAL_FIX = "Correct the cause named in this message, then run the command again."
_PATH_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "inspect": (("--source-db", "file"), ("--source-media", "folder")),
    "snapshot": (("--source-db", "file"), ("--source-media", "folder"), ("--run-path", "output")),
    "rehearse": (
        ("--source-db", "file"),
        ("--source-media", "folder"),
        ("--run-path", "output"),
        ("--destination-db", "output"),
        ("--decisions", "file"),
        ("--archive", "output"),
        ("--passphrase-file", "file"),
    ),
    "export": (
        ("--run-path", "folder"),
        ("--output", "unused output"),
        ("--passphrase-file", "file"),
    ),
    "import": (
        ("--bundle", "file"),
        ("--run-path", "unused output"),
        ("--passphrase-file", "file"),
    ),
    "compare": (
        ("--source-db", "file"),
        ("--destination-db", "file"),
        ("--source-projection", "file"),
        ("--target-projection", "file"),
    ),
    "report": (("--run-path", "folder"),),
    "publish-check": (
        ("--run", "folder"),
        ("--destination-db", "output"),
        ("--receipt", "unused output"),
        ("--passphrase-file", "file"),
    ),
}


class CommandRefusal(ValueError):
    """A check stopped the command; main puts the command's action in front of the reason."""

    def __init__(self, reason: str, fix: str) -> None:
        super().__init__(f"{reason}. {fix}")
        self.reason = reason
        self.fix = fix


def _run_folder_exists(run_path: Path) -> CommandRefusal:
    return CommandRefusal(
        f"the run folder {run_path} already exists",
        "Choose a new --run-path, or move the old folder away, then run the command again.",
    )


def _run_folder_overlaps_media(run_path: Path, source_media: Path) -> CommandRefusal:
    return CommandRefusal(
        f"the run folder {run_path} overlaps the source media folder {source_media}",
        "Choose a --run-path that is outside the source media folder and does not hold it, "
        "then run the command again.",
    )


def _overlaps(first: Path, second: Path) -> bool:
    return first == second or first in second.parents or second in first.parents


def _plain_cause(error: OSError) -> str:
    text = error.strerror or "the system refused access"
    return text[:1].lower() + text[1:]


def _unreadable(option: str, path: Path, kind: str, error: OSError) -> CommandRefusal:
    return CommandRefusal(
        f"the {kind} {path} given with {option} cannot be read: {_plain_cause(error)}",
        f"Give your user read access to the {kind}, then run the command again.",
    )


def _symbolic_link(path: Path) -> Path | None:
    return next((item for item in (path, *path.parents) if item.is_symlink()), None)


def _check_path(option: str, value: Path, kind: str) -> None:
    path = Path(os.path.abspath(value))
    link = _symbolic_link(path)
    if link is not None:
        raise CommandRefusal(
            f"the path {path} given with {option} uses the symbolic link {link}",
            f"Give the real path with {option}, without symbolic links, "
            "then run the command again.",
        )
    if kind == "unused output" and os.path.lexists(path):
        raise CommandRefusal(
            f"the path {path} given with {option} already exists",
            f"Choose a new path for {option}, or move the old one away, "
            "then run the command again.",
        )
    if kind not in {"file", "folder"}:
        return
    try:
        mode = path.stat().st_mode
    except FileNotFoundError as error:
        raise CommandRefusal(
            f"the {kind} {path} given with {option} does not exist",
            f"Check the path given with {option}, then run the command again.",
        ) from error
    except OSError as error:
        raise _unreadable(option, path, kind, error) from error
    if not (stat.S_ISDIR(mode) if kind == "folder" else stat.S_ISREG(mode)):
        raise CommandRefusal(
            f"the path {path} given with {option} is not a {kind}",
            f"Give the path of a {kind} with {option}, then run the command again.",
        )
    try:
        if kind == "folder":
            os.scandir(path).close()
        else:
            path.open("rb").close()
    except OSError as error:
        raise _unreadable(option, path, kind, error) from error


def _check_path_options(args: argparse.Namespace) -> None:
    """Check every path the operator gave before another module sees it."""
    for option, kind in _PATH_OPTIONS[args.command]:
        value = getattr(args, option.removeprefix("--").replace("-", "_"))
        if value is not None:
            _check_path(option, value, kind)


def _check_archive_options(args: argparse.Namespace) -> None:
    if args.archive is not None and args.passphrase_file is None:
        raise CommandRefusal(
            "the option --archive is given without --passphrase-file",
            "Add --passphrase-file with the file that holds the archive passphrase, "
            "or leave out --archive, then run the command again.",
        )
    if args.passphrase_file is not None and args.archive is None:
        raise CommandRefusal(
            "the option --passphrase-file is given without --archive",
            "Add --archive with the path for the new archive file, "
            "or leave out --passphrase-file, then run the command again.",
        )


def _general_reason(error: Exception) -> str:
    if isinstance(error, OSError):
        where = f"the path {error.filename}" if error.filename else "a file or folder"
        return f"{where} could not be used: {_plain_cause(error)}"
    return " ".join(str(error).split()).rstrip(".") or "the tool stopped without a message"


def _parse_refusal(message: str) -> tuple[str, str]:
    """Give an argparse message as a plain reason and fix."""
    required = "the following arguments are required: "
    unknown = "unrecognized arguments: "
    use_a_command = f"Use one of the commands {_COMMAND_NAMES}, then run the tool again."
    if message == f"{required}command":
        return "no command is given", use_a_command
    if message.startswith("argument command: "):
        return "the command is not one the tool knows", use_a_command
    if message.startswith(required):
        names = message.removeprefix(required)
        if "," in names:
            return (
                f"the options {names} are missing",
                f"Add {names}, each with a value, then run the command again.",
            )
        return (
            f"the option {names} is missing",
            f"Add {names} with a value, then run the command again.",
        )
    if message.startswith("argument "):
        option, _, detail = message.removeprefix("argument ").partition(": ")
        if detail == "expected one argument":
            return (
                f"the option {option} has no value",
                f"Add a value after {option}, then run the command again.",
            )
        return (
            f"the value given with {option} is not valid: {detail}",
            f"Correct the value given with {option}, then run the command again.",
        )
    if message.startswith(unknown):
        return (
            f"the tool does not know {message.removeprefix(unknown)}",
            "Remove what the tool does not know, then run the command again.",
        )
    return message, "Correct the command line, then run the command again."


class _RefusalParser(argparse.ArgumentParser):
    """Print command-line errors in the refusal pattern; the exit code stays 2."""

    refusal_action = _TOOL_ACTION

    def error(self, message: str) -> NoReturn:
        reason, fix = _parse_refusal(" ".join(message.split()))
        self.exit(2, refusal(self.refusal_action, reason, fix) + "\n")


def _path(value: str) -> Path:
    path = Path(value).expanduser()
    if not str(path).strip() or "\x00" in str(path):
        raise argparse.ArgumentTypeError("the path is empty or holds a null character")
    return path


def _database_centre_code(value: str) -> str:
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError("the value is not text")
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", code):
        raise argparse.ArgumentTypeError(
            f"'{value.strip()}' is not 1 to 10 letters, numbers, hyphens or underscores"
        )
    return code


def _required(parser: argparse.ArgumentParser, name: str, **kwargs: Any) -> None:
    parser.add_argument(name, type=_path, required=True, **kwargs)


def _common_source(parser: argparse.ArgumentParser) -> None:
    _required(parser, "--source-db", help="explicit source SQLite database")
    _required(parser, "--source-media", help="explicit source media directory")
    _required(parser, "--run-path", help="explicit protected run directory")


def build_parser() -> argparse.ArgumentParser:
    parser = _RefusalParser(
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
    for name, command in commands.choices.items():
        command.refusal_action = _ACTIONS[name]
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
        raise CommandRefusal(
            f"the file {safe_file} is too large: the limit is 8 MB",
            "Use a smaller file, then run the command again.",
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CommandRefusal(
            f"the file {safe_file} is not UTF-8 text",
            "Save the file as UTF-8, then run the command again.",
        ) from error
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
                raise CommandRefusal(
                    f"the file {safe_file} has JSON nested more than 32 levels deep",
                    "Remove the extra nesting from the file, then run the command again.",
                )
        elif character in "]}":
            depth -= 1
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise CommandRefusal(
            f"the file {safe_file} is not valid JSON (line {error.lineno}, column {error.colno})",
            "Correct the JSON in the file, then run the command again.",
        ) from error


def _read_projection(path: Path) -> dict[str, Any]:
    projection = _read_bounded_json(path)
    if not isinstance(projection, dict) or len(projection) > 10_000:
        raise CommandRefusal(
            f"the projection file {path} is not a JSON object with at most 10,000 entries",
            "Correct the projection file, then run the command again.",
        )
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
        raise CommandRefusal(
            f"the decisions file {path} is not a list of at most 10,000 decision objects, "
            'or an object with such a list under "decisions"',
            "Correct the decisions file, then run the command again.",
        )
    return tuple(values)


def _write_snapshot(source_db: Path, source_media: Path, run_path: Path) -> dict[str, Any]:
    run_root = safe_path(run_path)
    if os.path.lexists(run_root):
        raise _run_folder_exists(run_root)
    try:
        return _write_snapshot_unchecked(source_db, source_media, run_root)
    except BaseException:
        if os.path.lexists(run_root):
            shutil.rmtree(run_root, ignore_errors=True)
        raise


def _copy_snapshot_media(
    source_media: Path, media_target: Path, run_path: Path
) -> list[dict[str, Any]]:
    media_manifest = []
    media_target.mkdir(parents=True, exist_ok=True)
    for item in sorted(source_media.rglob("*")):
        relative = item.relative_to(source_media)
        if item.is_symlink():
            shutil.rmtree(run_path, ignore_errors=True)
            raise CommandRefusal(
                f"the source media folder holds a symbolic link at {relative}",
                "Replace the link with the real file or folder, then run the command again.",
            )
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
    return media_manifest


def _write_snapshot_unchecked(
    source_db: Path, source_media: Path, run_path: Path
) -> dict[str, Any]:
    source_db = safe_path(source_db, must_exist=True)
    source_media = safe_path(source_media, must_exist=True, directory=True)
    run_path = safe_path(run_path)
    if _overlaps(source_media, run_path):
        raise _run_folder_overlaps_media(run_path, source_media)
    if os.path.lexists(run_path):
        raise _run_folder_exists(run_path)
    payload, media_digest = _manifest_payload(source_db, source_media)
    run_path.mkdir(parents=True, mode=0o700)
    shutil.copy2(source_db, run_path / "source.sqlite")
    media_target = run_path / "source-media"
    media_manifest = _copy_snapshot_media(source_media, media_target, run_path)
    copied_sha256 = hashlib.sha256((run_path / "source.sqlite").read_bytes()).hexdigest()
    if copied_sha256 != payload["source_sha256"]:
        shutil.rmtree(run_path)
        raise CommandRefusal(
            "the source database changed while the snapshot was copied",
            "Stop every program that writes to the source database, then run the command again.",
        )
    copied_media_digest = media_manifest_digest(build_media_manifest(media_target))
    if copied_media_digest != media_digest:
        shutil.rmtree(run_path)
        raise CommandRefusal(
            "the source media folder changed while the snapshot was copied",
            "Stop every program that writes to the source media folder, "
            "then run the command again.",
        )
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


def _print_lines(*lines: str) -> None:
    print("\n".join(lines))


def _retain_rehearsal_evidence(result: Any, run_path: Path) -> None:
    run_path = safe_path(run_path)
    if os.path.lexists(run_path):
        raise _run_folder_exists(run_path)
    source = (
        result.candidate_manifest.parent
        if result.candidate_manifest is not None
        else result.target_db.parent.parent
    )
    if not source.is_dir():
        raise CommandRefusal(
            "the migration did not write a run evidence folder",
            "Check that the folder of --destination-db is writable, then run the command again.",
        )
    shutil.copytree(source, run_path)
    for item in sorted(source.rglob("*"), key=lambda path: len(path.parts)):
        item.chmod(0o600 if item.is_file() else 0o700)
    source.chmod(0o700)
    shutil.rmtree(source)
    if source.exists():
        raise CommandRefusal(
            f"the temporary run folder {source} could not be removed after it was copied "
            f"to {run_path}",
            f"Remove {source} by hand, then use the run folder {run_path}.",
        )


def _rehearsal_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    destination = safe_path(args.destination_db)
    if os.path.lexists(destination):
        raise CommandRefusal(
            f"the destination database {destination} already exists",
            "Choose a new --destination-db, or move the old file away, then run the command again.",
        )
    source_media = safe_path(args.source_media, must_exist=True, directory=True)
    run_path = safe_path(args.run_path)
    if _overlaps(source_media, run_path):
        raise _run_folder_overlaps_media(run_path, source_media)
    if _overlaps(destination, run_path):
        raise CommandRefusal(
            f"the destination database {destination} and the run folder {run_path} overlap",
            "Choose a --destination-db and a --run-path that are not inside each other, "
            "then run the command again.",
        )
    return destination, source_media, run_path


def _copy_rehearsal_archive(archive: Path, source_media: Path, run_path: Path) -> None:
    archive_output = safe_path(archive)
    if archive_output == source_media or source_media in archive_output.parents:
        raise CommandRefusal(
            f"the archive file {archive_output} is inside the source media folder {source_media}",
            "Choose an --archive path outside the source media folder, then run the command again.",
        )
    if os.path.lexists(archive_output):
        raise CommandRefusal(
            f"the archive file {archive_output} already exists",
            "Choose a new --archive path, or move the old file away, then run the command again.",
        )
    if archive_output == run_path or run_path in archive_output.parents:
        raise CommandRefusal(
            f"the archive file {archive_output} is inside the run folder {run_path}",
            "Choose an --archive path outside the run folder, then run the command again.",
        )
    staged_archive = run_path / "retired-archive.zip"
    if not staged_archive.is_file():
        raise CommandRefusal(
            f"the run did not write the archive file {staged_archive}",
            "Read final-report.json in the run folder, correct the cause, "
            "then run the command again.",
        )
    shutil.copy2(staged_archive, archive_output)
    archive_output.chmod(0o400)


def _print_progress(result: StageResult, outcomes: Mapping[str, int]) -> None:
    status = stage_status_text(result.status.value)
    print(f"Stage {result.stage} {status}: {outcome_text(outcomes)}", flush=True)


def _print_stopped(stages: Sequence[StageResult], run_path: Path) -> None:
    stopped = [stage for stage in stages if stage.status is RunStatus.FAILED]
    reason = f"the {stopped[0].stage} stage stopped" if stopped else "the run stopped"
    lines = [
        refusal(
            _ACTIONS["rehearse"],
            reason,
            "Correct the cause in the error below, then run the command again.",
        )
    ]
    for stage in stopped:
        lines += [f"Stage: {stage.stage}", f"Error: {' '.join(str(stage.error).split())}"]
    report = run_path / "final-report.json"
    lines.append(f"Final report: {report}" if report.is_file() else "Final report: not written")
    print("\n".join(lines), file=sys.stderr)


def _rehearse(args: argparse.Namespace) -> int:
    _check_archive_options(args)
    destination, source_media, run_path = _rehearsal_paths(args)
    decisions: tuple[dict[str, Any], ...] = ()
    if args.decisions:
        decisions = _read_decisions(args.decisions)
    if not args.application_revision:
        raise CommandRefusal(
            "the option --application-revision is missing",
            "Add --application-revision with the app revision, or set APP_REVISION, "
            "then run the command again.",
        )
    from app.legacy_migration.runner import run_migration

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="legacy-rehearsal-",
        dir=destination.parent,
    ) as temporary:
        rehearsal_archive = Path(temporary) / "retired-archive.zip" if args.archive else None
        result = run_migration(
            args.source_db,
            source_media,
            destination,
            database_centre_code=args.database_centre,
            source_system=args.source_system,
            application_revision=args.application_revision,
            decisions=decisions,
            archive_destination=rehearsal_archive,
            passphrase_file=args.passphrase_file,
            publish=False,
            progress=_print_progress,
        )
        _retain_rehearsal_evidence(result, run_path)
    succeeded = result.status in {RunStatus.SEALED, RunStatus.SUCCEEDED}
    if args.archive and succeeded:
        _copy_rehearsal_archive(args.archive, source_media, run_path)
    if result.status is RunStatus.FAILED:
        _print_stopped(result.stages, run_path)
    _print_lines("", *run_summary_lines(run_path))
    return 0 if succeeded else 2


def _inspect(args: argparse.Namespace) -> int:
    payload, media_digest = _manifest_payload(args.source_db, args.source_media)
    _print_lines(
        f"Inspection finished: {len(payload['tables'])} v1 tables.",
        f"Source database digest: {payload['source_sha256']}",
        f"Media digest: {media_digest}",
    )
    return 0


def _snapshot(args: argparse.Namespace) -> int:
    snapshot = _write_snapshot(args.source_db, args.source_media, args.run_path)
    _print_lines(
        f"Snapshot taken in {safe_path(args.run_path)}: {snapshot['tables']} v1 tables.",
        f"Source database digest: {snapshot['source_digest']}",
        f"Media digest: {snapshot['media_digest']}",
    )
    return 0


def _export(args: argparse.Namespace) -> int:
    output = export_run(args.run_path, args.output, passphrase_file=args.passphrase_file)
    manifest = json.loads((args.run_path / "candidate-manifest.json").read_text(encoding="utf-8"))
    _print_lines(
        f"Run exported to {output}.", f"Candidate digest: {manifest.get('candidate_digest')}"
    )
    return 0


def _import(args: argparse.Namespace) -> int:
    output = import_run(args.bundle, args.run_path, passphrase_file=args.passphrase_file)
    _print_lines(f"Run imported into {output}.")
    return 0


def _compare(args: argparse.Namespace) -> int:
    if (args.source_projection is None) != (args.target_projection is None):
        raise CommandRefusal(
            "only one of --source-projection and --target-projection is given",
            "Give both options or neither, then run the command again.",
        )
    source_projection = _read_projection(args.source_projection) if args.source_projection else None
    target_projection = _read_projection(args.target_projection) if args.target_projection else None
    comparison = compare_source_target(
        args.source_db,
        args.destination_db,
        source_projection=source_projection,
        target_projection=target_projection,
    )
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
    result = "passed (SUCCESS)" if comparison["ok"] else "did not pass (BLOCKED)"
    _print_lines(
        f"Comparison result: the comparison {result}.",
        f"Rows: {sum(comparison['source_counts'].values())} in the source, "
        f"{sum(comparison['target_counts'].values())} in the target",
        f"Source database digest: {comparison['source_db_sha256']}",
        f"Target database digest: {comparison['target_db_sha256']}",
        f"Source content digest: {comparison['source_canonical_sha256']}",
        f"Target content digest: {comparison['target_canonical_sha256']}",
        f"Comparison digest: {reconciliation_payload_digest(comparison_payload)}",
    )
    return 0 if comparison["ok"] else 2


def _report(args: argparse.Namespace) -> int:
    status = read_final_report(args.run_path)["status"]
    _print_lines(*run_summary_lines(args.run_path))
    return 0 if status == "SUCCESS" else 2 if status == "BLOCKED" else 1


def _publish_check(args: argparse.Namespace) -> int:
    publish_result = publish_check(
        args.run,
        approve=args.approve,
        destination=args.destination_db,
        receipt=args.receipt,
        passphrase_file=args.passphrase_file,
    )
    accepted = publish_result["status"] == "SUCCESS"
    _print_lines(
        f"Publish check result: {'accepted' if accepted else 'not accepted'} "
        f"({publish_result['status']}).",
        f"Candidate digest: {publish_result['candidate_digest']}",
        f"Receipt: {publish_result['receipt']}",
    )
    return 0 if accepted else 2


_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "inspect": _inspect,
    "snapshot": _snapshot,
    "rehearse": _rehearse,
    "export": _export,
    "import": _import,
    "compare": _compare,
    "report": _report,
    "publish-check": _publish_check,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    action = _ACTIONS[args.command]
    try:
        validate_stage_registry()
        _check_path_options(args)
        return _COMMANDS[args.command](args)
    except CommandRefusal as error:
        print(refusal(action, error.reason, error.fix), file=sys.stderr)
    except Exception as error:
        print(refusal(action, _general_reason(error), _GENERAL_FIX), file=sys.stderr)
    return 1


__all__ = ["build_parser", "main"]
