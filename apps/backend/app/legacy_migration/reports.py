"""Protected final reports, plain-text run summaries and non-mutating publication checks."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.legacy_migration.archive import verify_archive
from app.legacy_migration.reconcile import (
    FIXED_STAGE_REGISTRY,
    MAX_EXPORT_MEMBER_BYTES,
    MAX_EXPORT_MEMBERS,
    MAX_EXPORT_TOTAL_BYTES,
    _read_bounded_json,
    _reject_sqlite_sidecars,
    _sha256,
    constant_time_equal,
    reconcile_ledgers,
    reconciliation_payload_digest,
    run_target_checks,
    safe_path,
    verify_candidate_manifest,
)
from app.legacy_migration.schema import current_alembic_head


class ReportStatus(StrEnum):
    SUCCESS = "SUCCESS"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


def _json_write(
    path: Path, payload: Mapping[str, Any], mode: int = 0o400, *, exclusive: bool = False
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(
                json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        if exclusive:
            os.link(temporary, path)
            os.unlink(temporary)
        else:
            os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


def _status(value: ReportStatus | str) -> ReportStatus:
    text = str(value).upper()
    if text in {"SEALED", "SUCCEEDED", "SUCCESS"}:
        return ReportStatus.SUCCESS
    if text == "BLOCKED":
        return ReportStatus.BLOCKED
    if text == "FAILED":
        return ReportStatus.FAILED
    raise ValueError(f"unknown report status: {value}")


_EXPECTED_SUCCESS_STAGES = frozenset(
    stage.name for stage in FIXED_STAGE_REGISTRY if stage.name != "archive"
)
_VALID_STAGE_STATUSES = frozenset(
    {"PENDING", "RUNNING", "BLOCKED", "FAILED", "SUCCEEDED", "SEALED"}
)


def _validate_stage_records(payload: Mapping[str, Any]) -> None:
    stages = payload.get("stages")
    if not isinstance(stages, list):
        raise ValueError("final report stages are invalid")
    names: list[str] = []
    for stage in stages:
        if not isinstance(stage, Mapping):
            raise ValueError("final report stage record is invalid")
        name = stage.get("stage")
        status = str(stage.get("status", "")).upper()
        processed = stage.get("processed")
        issue_count = stage.get("issue_count")
        if (
            not isinstance(name, str)
            or not name
            or status not in _VALID_STAGE_STATUSES
            or not isinstance(processed, int)
            or isinstance(processed, bool)
            or processed < 0
            or not isinstance(issue_count, int)
            or isinstance(issue_count, bool)
            or issue_count < 0
            or not (stage.get("error") is None or isinstance(stage.get("error"), str))
        ):
            raise ValueError("final report stage record is invalid")
        names.append(name)
    if len(names) != len(set(names)):
        raise ValueError("final report stages must be unique")


def _stages_publishable(report: Mapping[str, Any]) -> bool:
    stages = report.get("stages")
    if not isinstance(stages, list):
        return False
    names = {str(stage.get("stage")) for stage in stages if isinstance(stage, Mapping)}
    expected = {_EXPECTED_SUCCESS_STAGES, _EXPECTED_SUCCESS_STAGES | {"archive"}}
    if names not in expected:
        return False
    return all(
        isinstance(stage, Mapping)
        and str(stage.get("status", "")).upper() in {"SUCCEEDED", "SEALED"}
        and stage.get("issue_count") == 0
        and stage.get("error") is None
        for stage in stages
    )


def _validate_report_count_bindings(payload: Mapping[str, Any]) -> None:
    counts = payload["counts"]
    issue_count = payload["issue_count"]
    if "issues" in counts and counts["issues"] != issue_count:
        raise ValueError("final report counts contradict issue_count")
    for stage in payload["stages"]:
        name = stage["stage"]
        processed_key = f"stage:{name}:processed"
        issue_key = f"stage:{name}:issues"
        if processed_key in counts and counts[processed_key] != stage["processed"]:
            raise ValueError("final report counts contradict stage records")
        if issue_key in counts and counts[issue_key] != stage["issue_count"]:
            raise ValueError("final report counts contradict stage records")


def final_report_payload_digest(payload: Mapping[str, Any]) -> str:
    unsigned = dict(payload)
    unsigned.pop("report_digest", None)
    return hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _normalise_counts(counts: Mapping[str, int] | None) -> dict[str, int]:
    if counts is None:
        return {}
    if not isinstance(counts, Mapping) or len(counts) > MAX_EXPORT_MEMBERS:
        raise ValueError("report counts schema is invalid")
    normalised: dict[str, int] = {}
    for key, value in counts.items():
        if (
            not isinstance(key, str)
            or not key
            or not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
        ):
            raise ValueError("report counts schema is invalid")
        normalised[key] = value
    return dict(sorted(normalised.items()))


def build_final_report(
    *,
    status: ReportStatus | str,
    stages: Iterable[Mapping[str, Any]] = (),
    issues: Iterable[Mapping[str, Any]] = (),
    reconciliation: Mapping[str, Any] | None = None,
    counts: Mapping[str, int] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    final_status = _status(status)
    stage_rows = []
    for stage in stages:
        row = dict(stage)
        row.setdefault("processed", 0)
        row.setdefault("issue_count", 0)
        row.setdefault("error", None)
        stage_rows.append(row)
    issue_rows = [dict(issue) for issue in issues]
    semantic_reconciliation = dict(reconciliation or {})
    payload: dict[str, Any] = {
        "format": "legacy-final-report-v2",
        "status": final_status.value,
        "stages": stage_rows,
        "issue_count": len(issue_rows),
        "counts": _normalise_counts(counts),
        "reconciliation": semantic_reconciliation,
        "reconciliation_digest": reconciliation_payload_digest(semantic_reconciliation),
        "error": error,
    }
    payload["report_digest"] = final_report_payload_digest(payload)
    return payload


def write_final_report(
    run_path: Path,
    *,
    status: ReportStatus | str,
    stages: Iterable[Mapping[str, Any]] = (),
    issues: Iterable[Mapping[str, Any]] = (),
    reconciliation: Mapping[str, Any] | None = None,
    counts: Mapping[str, int] | None = None,
    error: str | None = None,
) -> Path:
    """Write the terminal report. Details remain in the run directory."""
    payload = build_final_report(
        status=status,
        stages=stages,
        issues=issues,
        reconciliation=reconciliation,
        counts=counts,
        error=error,
    )
    run_root = safe_path(run_path)
    return _json_write(run_root / "final-report.json", payload)


def read_final_report(run_path: Path) -> dict[str, Any]:
    root = safe_path(run_path, must_exist=True, directory=True)
    path = safe_path(root / "final-report.json", must_exist=True)
    payload = _read_bounded_json(path)
    if (
        not isinstance(payload, dict)
        or len(payload) > 1_000
        or payload.get("format") != "legacy-final-report-v2"
        or not isinstance(payload.get("stages"), list)
        or len(payload["stages"]) > MAX_EXPORT_MEMBERS
        or not isinstance(payload.get("issue_count"), int)
        or not isinstance(payload.get("counts"), Mapping)
        or len(payload["counts"]) > MAX_EXPORT_MEMBERS
        or not isinstance(payload.get("reconciliation"), dict)
    ):
        raise ValueError("final report schema is invalid")
    if isinstance(payload["issue_count"], bool) or payload["issue_count"] < 0:
        raise ValueError("final report schema is invalid")
    try:
        _normalise_counts(payload["counts"])
    except ValueError as error:
        raise ValueError("final report schema is invalid") from error
    expected_payload_digest = final_report_payload_digest(payload)
    if not isinstance(payload.get("report_digest"), str) or not constant_time_equal(
        payload["report_digest"], expected_payload_digest
    ):
        raise ValueError("final report payload digest mismatch")
    _validate_stage_records(payload)
    _validate_report_count_bindings(payload)
    status = str(payload.get("status", "")).upper() if isinstance(payload, dict) else ""
    if status not in {"SUCCESS", "SUCCEEDED", "SEALED", "BLOCKED", "FAILED"}:
        raise ValueError("final report is invalid")
    if status in {"SUCCESS", "SUCCEEDED", "SEALED"} and not _stages_publishable(payload):
        raise ValueError("final report stages are incomplete")
    expected_digest = reconciliation_payload_digest(payload["reconciliation"])
    if not constant_time_equal(str(payload.get("reconciliation_digest", "")), expected_digest):
        raise ValueError("final report reconciliation digest mismatch")
    return payload


def write_report_from_ledgers(
    run_path: Path,
    *,
    status: ReportStatus | str,
    ledger: Any,
    media: Any,
    stages: Iterable[Mapping[str, Any]] = (),
    issues: Iterable[Mapping[str, Any]] = (),
    reconciliation: Mapping[str, Any] | None = None,
    archive_projection: Iterable[Mapping[str, Any]] = (),
    security_retired: Iterable[Mapping[str, Any]] = (),
) -> Path:
    summary = reconcile_ledgers(
        ledger,
        archive_projection=archive_projection,
        security_retired=security_retired,
        media_projection=media.records() if hasattr(media, "records") else media,
    )
    return write_final_report(
        run_path,
        status=status,
        stages=stages,
        issues=issues,
        reconciliation=dict(reconciliation or {}) | {"ledger": summary},
        counts=summary["counts"],
    )


_RESULT_WORDS = {"SUCCESS": "succeeded", "BLOCKED": "blocked", "FAILED": "failed"}
_STATUS_WORDS = {
    "SUCCEEDED": "finished",
    "SEALED": "sealed",
    "BLOCKED": "blocked",
    "FAILED": "stopped",
    "RUNNING": "running",
    "PENDING": "not started",
}
_OUTCOME_WORDS = {
    "MIGRATE": "migrated",
    "TRANSFORMED": "migrated with a recorded change",
    "RETAIN": "retained without migration",
    "SKIP": "not migrated",
    "REVIEW": "marked for review",
    "QUARANTINED": "held for review",
    "ARCHIVED_EXCEPTION": "archived as an exception",
    "SECURITY_RETIRED": "retired for security",
}
_REFERENCE_WORDS = {"sevadar": "sevadars", "sangat": "sangat members", "family": "families"}
_V1_TABLES = tuple(
    dict.fromkeys(table for stage in FIXED_STAGE_REGISTRY for table in stage.source_tables)
)
_MAX_QUESTION_KINDS = 100
_MAX_QUESTION_TEXT = 200
_NOT_RECORDED = "not recorded in the run folder"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def stage_status_text(status: str) -> str:
    """Write a stage status in plain words, with its code in brackets."""
    code = str(status).upper()
    return f"{_STATUS_WORDS.get(code, 'in an unknown state')} ({code})"


def outcome_text(counts: Mapping[str, int]) -> str:
    """Write row counts per outcome in plain words, with each code in brackets."""
    parts = [
        f"{counts[code]} {words} ({code})"
        for code, words in _OUTCOME_WORDS.items()
        if counts.get(code)
    ]
    unknown = sum(count for code, count in counts.items() if code not in _OUTCOME_WORDS)
    if unknown:
        parts.append(f"{unknown} with an unknown outcome")
    return ", ".join(parts) if parts else "no v1 rows recorded"


def _jsonl_records(path: Path) -> Iterator[Mapping[str, Any]]:
    """Read one JSON object per line, so a large run never sits in memory at once."""
    with safe_path(path, must_exist=True).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path} line {number} is not valid JSON") from error
            if not isinstance(record, dict):
                raise ValueError(f"{path} line {number} is not a JSON object")
            yield record


def _recorded_source(root: Path) -> str:
    path = root / "source-manifest.json"
    if not path.is_file():
        return _NOT_RECORDED
    if path.stat().st_size > MAX_EXPORT_MEMBER_BYTES:
        raise ValueError(f"{path} is too large to read")
    with safe_path(path, must_exist=True).open(encoding="utf-8") as stream:
        payload = json.load(stream)
    value = payload.get("source_path") if isinstance(payload, dict) else None
    return value if isinstance(value, str) and value else _NOT_RECORDED


def _migrated_database(root: Path) -> str:
    target = root / "target"
    if not target.is_dir():
        return "none, the run did not keep a database"
    databases = [
        item
        for item in sorted(target.iterdir())
        if item.is_file()
        and not item.is_symlink()
        and not item.name.endswith(("-wal", "-shm", "-journal"))
    ]
    return str(databases[0]) if len(databases) == 1 else f"not found in {target}"


def _candidate_digest_line(root: Path) -> list[str]:
    path = root / "candidate-manifest.json"
    if not path.is_file():
        return []
    candidate = _read_bounded_json(path)
    digest = candidate.get("candidate_digest") if isinstance(candidate, dict) else None
    return [f"Candidate digest: {digest}"] if isinstance(digest, str) else []


def _summary_header(root: Path, report: Mapping[str, Any]) -> list[str]:
    status = _status(report["status"]).value
    centre = report["reconciliation"].get("database_centre")
    code = centre.get("requested_code") if isinstance(centre, Mapping) else None
    return [
        f"Migration result: {_RESULT_WORDS[status]} ({status})",
        f"Source file: {_recorded_source(root)}",
        f"Database centre: {code if isinstance(code, str) and code else _NOT_RECORDED}",
        f"Migrated database: {_migrated_database(root)}",
        f"Run folder: {root}",
        *_candidate_digest_line(root),
    ]


def _summary_stages(report: Mapping[str, Any]) -> list[str]:
    lines = ["", "Stages:"]
    for stage in report["stages"]:
        line = (
            f"  {stage['stage']}: {stage_status_text(stage['status'])}, "
            f"{_plural(stage['processed'], 'row')} processed"
        )
        if stage["issue_count"]:
            line += f", {_plural(stage['issue_count'], 'open question')}"
        if stage["error"]:
            line += f". Error: {_one_line(stage['error'])}"
        lines.append(line)
    return lines


def _summary_tables(root: Path) -> list[str]:
    lines = ["", "Rows by v1 table:"]
    path = root / "ledger.jsonl"
    if not path.is_file():
        return [*lines, "  not recorded, the run stopped before it wrote ledger.jsonl"]
    known = frozenset(_V1_TABLES)
    counts: dict[str, Counter[str]] = {}
    for record in _jsonl_records(path):
        table = record.get("source_table")
        if isinstance(table, str) and table in known:
            outcome = str(record.get("disposition"))
            known_outcome = outcome if outcome in _OUTCOME_WORDS else "unknown"
            counts.setdefault(table, Counter())[known_outcome] += 1
    lines.extend(
        f"  {table}: {outcome_text(counts[table])}" for table in _V1_TABLES if table in counts
    )
    return lines


def _summary_references(counts: Mapping[str, int]) -> list[str]:
    given = [
        f"  {words}: {counts[f'stage:references:{entity}']}"
        for entity, words in _REFERENCE_WORDS.items()
        if f"stage:references:{entity}" in counts
    ]
    return ["", "References given:", *(given or ["  none recorded"])]


def _question_kinds(path: Path) -> dict[str, tuple[int, str, bool]]:
    """Count questions per kind and keep the first summary text of each kind."""
    kinds: dict[str, tuple[int, str, bool]] = {}
    for record in _jsonl_records(path):
        kind = str(record.get("kind") or "unknown")
        if kind not in kinds and len(kinds) >= _MAX_QUESTION_KINDS:
            kind = "other kinds"
        text = _one_line(str(record.get("summary") or "no summary text"))
        if len(text) > _MAX_QUESTION_TEXT:
            text = text[: _MAX_QUESTION_TEXT - 3] + "..."
        count, first, same = kinds.get(kind, (0, text, True))
        kinds[kind] = (count + 1, first, same and text == first)
    return kinds


def _summary_questions(root: Path, report: Mapping[str, Any]) -> list[str]:
    lines = ["", f"Open questions: {report['issue_count']}"]
    details = root / "issue-details.jsonl"
    if not details.is_file():
        return [*lines, "  The run folder holds no question files."]
    for kind, (count, text, same) in sorted(_question_kinds(details).items()):
        lines.append(f"  {kind} ({count}){':' if same else ', for example:'} {text}")
    lines.append(f"  Question list: {root / 'issues.json'}")
    lines.append(f"  Question details: {details}")
    return lines


def run_summary_lines(run_path: Path) -> list[str]:
    """Summarise a run folder in plain text; each list comes from a fixed, small set."""
    root = safe_path(run_path, must_exist=True, directory=True)
    report = read_final_report(root)
    lines = [
        *_summary_header(root, report),
        *_summary_stages(report),
        *_summary_tables(root),
        *_summary_references(report["counts"]),
        *_summary_questions(root, report),
    ]
    if _status(report["status"]) is ReportStatus.BLOCKED:
        lines += [
            "",
            "Next step: answer the open questions in a decisions file, then run rehearse "
            "again with --decisions FILE.",
        ]
    return lines


def _candidate_digest(manifest: Mapping[str, Any]) -> str:
    payload = dict(manifest)
    payload.pop("candidate_digest", None)
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _fresh_destination(path: Path) -> bool:
    candidate = Path(path).expanduser().absolute()
    if os.path.lexists(candidate) or not candidate.parent.is_dir():
        return False
    try:
        _reject_sqlite_sidecars(candidate)
    except ValueError:
        return False
    current = Path(candidate.anchor)
    for component in candidate.parts[1:-1]:
        current /= component
        if current.is_symlink():
            return False
    return True


def _issue_evidence_consistent(root: Path, report: Mapping[str, Any]) -> bool:
    issue_count = report.get("issue_count")
    if not isinstance(issue_count, int) or issue_count < 0:
        return False
    public_path = root / "issues.json"
    details_path = root / "issue-details.jsonl"
    if not public_path.exists() and not details_path.exists():
        return issue_count == 0
    if not public_path.is_file() or not details_path.is_file():
        return False
    try:
        public_records = json.loads(public_path.read_text(encoding="utf-8"))
        detail_records = [
            json.loads(line)
            for line in details_path.read_text(encoding="utf-8").splitlines()
            if line
        ]
    except OSError, json.JSONDecodeError:
        return False
    if not isinstance(public_records, list) or not all(
        isinstance(record, Mapping) for record in public_records
    ):
        return False
    if not all(isinstance(record, Mapping) for record in detail_records):
        return False
    public_ids = [record.get("issue_id") for record in public_records]
    detail_ids = [record.get("issue_id") for record in detail_records]
    return (
        len(public_records) == issue_count
        and len(detail_records) == issue_count
        and all(isinstance(issue_id, str) and issue_id for issue_id in public_ids)
        and public_ids == detail_ids
        and len(set(public_ids)) == issue_count
    )


def _bounded_descendants(root: Path) -> list[Path]:
    descendants: list[Path] = []
    total_bytes = 0
    for item in root.rglob("*"):
        if len(descendants) >= MAX_EXPORT_MEMBERS:
            raise ValueError("run contains too many evidence paths")
        descendants.append(item)
        if item.is_symlink():
            raise ValueError("run contains unsafe symlink")
        if item.is_file():
            size = item.stat().st_size
            if size > MAX_EXPORT_MEMBER_BYTES:
                raise ValueError("run evidence member is too large")
            total_bytes += size
            if total_bytes > MAX_EXPORT_TOTAL_BYTES:
                raise ValueError("run evidence is too large")
    return descendants


def publish_check(
    run_path: Path,
    *,
    approve: str,
    destination: Path,
    receipt: Path | None = None,
    passphrase_file: Path | None = None,
) -> dict[str, Any]:
    """Validate a sealed candidate without promoting or changing its target."""
    root = safe_path(run_path, must_exist=True, directory=True)
    report = read_final_report(root)
    descendants = _bounded_descendants(root)
    candidate_path = root / "candidate-manifest.json"
    candidate = verify_candidate_manifest(candidate_path)
    listed_files = set(candidate.get("artefacts", {})) | {"candidate-manifest.json"}
    unlisted = [
        item
        for item in descendants
        if item.is_file() and item.relative_to(root).as_posix() not in listed_files
    ]
    if unlisted:
        raise ValueError("run contains unlisted evidence")
    archive_path = root / "retired-archive.zip"
    if "retired-archive.zip" in candidate.get("artefacts", {}):
        if passphrase_file is None:
            raise ValueError("passphrase file is required to verify retired archive")
        try:
            verify_archive(archive_path, safe_path(passphrase_file, must_exist=True))
        except Exception as error:
            raise ValueError("retired archive verification failed") from error
    digest = _candidate_digest(candidate)
    reconciliation = report.get("reconciliation", {})
    source_comparison = reconciliation.get("source_comparison")
    candidate_reconciliation = candidate.get("reconciliation_payload")
    reconciliation_binding = (
        isinstance(candidate_reconciliation, Mapping)
        and candidate_reconciliation == reconciliation
        and constant_time_equal(
            str(candidate.get("reconciliation_digest", "")),
            str(report.get("reconciliation_digest", "")),
        )
    )
    issue_evidence_ok = _issue_evidence_consistent(root, report)
    fallback_source_comparison = reconciliation.get("source_comparison_ok")
    if isinstance(source_comparison, Mapping):
        source_comparison_ok = (
            source_comparison.get("ok") is True and fallback_source_comparison is not False
        )
    elif source_comparison is True:
        source_comparison_ok = fallback_source_comparison is not False
    elif source_comparison is None:
        source_comparison_ok = fallback_source_comparison is True
    else:
        source_comparison_ok = False
    destination_path = safe_path(destination)
    if destination_path == root or root in destination_path.parents:
        raise ValueError("destination database must be outside run directory")
    stages_ok = _stages_publishable(report)
    ledger_ok = report.get("reconciliation", {}).get("ledger", {}).get("publishable") is True
    database_digest = str(candidate.get("database_sha256", ""))
    database_name = candidate.get("database")
    database_target = f"target/{database_name}" if isinstance(database_name, str) else ""
    database_value = candidate.get("artefacts", {}).get(database_target)
    target_files = (
        [root / database_target]
        if database_target
        and isinstance(database_value, Mapping)
        and str(database_value.get("sha256")) == database_digest
        and (root / database_target).is_file()
        else []
    )
    target_integrity_ok = False
    if len(target_files) == 1:
        try:
            initial_digest = _sha256(target_files[0])
            target_checks = run_target_checks(
                target_files[0],
                expected_alembic_head=current_alembic_head(),
                uniqueness=(("alembic_version", ("version_num",)),),
                invariants=(
                    (
                        "alembic_head_present",
                        "SELECT 1 WHERE (SELECT count(*) FROM alembic_version) < 1",
                    ),
                ),
            )
            target_integrity_ok = (
                target_checks.get("ok") is True
                and initial_digest == _sha256(target_files[0]) == database_digest
            )
        except Exception:
            target_integrity_ok = False
    checks: dict[str, bool] = {
        "report_success": str(report.get("status", "")).upper()
        in {"SUCCESS", "SUCCEEDED", "SEALED"},
        "no_blocking_issues": int(report.get("issue_count", 0)) == 0,
        "issue_evidence": issue_evidence_ok,
        "stages_successful": stages_ok,
        "ledger_publishable": ledger_ok,
        "source_comparison_ok": source_comparison_ok,
        "report_artefact": "final-report.json" in candidate.get("artefacts", {}),
        "candidate_digest": constant_time_equal(str(candidate.get("candidate_digest", "")), digest),
        "approval": constant_time_equal(str(approve), digest),
        "fresh_target": _fresh_destination(destination_path)
        and not (root / "published-target").exists(),
        "reconciliation_binding": reconciliation_binding,
        "target_integrity": target_integrity_ok,
    }
    permission_paths: set[Path] = {root, candidate_path}
    permission_paths.update(item for item in root.rglob("*") if item.is_dir())
    for name in candidate.get("artefacts", {}):
        artefact = root / name
        permission_paths.add(artefact)
        permission_paths.update(
            parent for parent in artefact.parents if root in parent.parents or parent == root
        )
    for path in permission_paths:
        try:
            if path.stat().st_mode & 0o222:
                checks["permissions"] = False
        except OSError:
            checks["permissions"] = False
    accepted = all(checks.values())
    if receipt is None:
        receipt_path = root.parent / f"{root.name}.publish-receipt.json"
    else:
        receipt_path = safe_path(receipt)
        if receipt_path == root or root in receipt_path.parents:
            raise ValueError("publish receipt must be outside run directory")
    if receipt_path == destination_path:
        raise ValueError("publish receipt must not equal destination database")
    if os.path.lexists(receipt_path):
        raise ValueError("publish receipt already exists")
    payload = {
        "format": "legacy-publish-receipt-v1",
        "candidate_digest": digest,
        "checks": checks,
        "status": ReportStatus.SUCCESS.value if accepted else ReportStatus.BLOCKED.value,
    }
    _json_write(receipt_path, payload, 0o400, exclusive=True)
    return payload | {"receipt": str(receipt_path)}


final_report = build_final_report
check_publish = publish_check

__all__ = [
    "ReportStatus",
    "build_final_report",
    "check_publish",
    "final_report",
    "final_report_payload_digest",
    "outcome_text",
    "publish_check",
    "read_final_report",
    "run_summary_lines",
    "stage_status_text",
    "write_final_report",
    "write_report_from_ledgers",
]
