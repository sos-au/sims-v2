#!/usr/bin/env python3
"""Build a deterministic QA SQLite fixture archive and manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

MAX_COMPRESSED_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
# Must equal upload-artifact retention-days in every workflow that publishes it.
PUBLICATION_RETENTION = timedelta(days=1)
RETIRED_TABLES = ("skill", "sevadar_skill")
REMOVED_DEMO_CERTIFICATE_QUERY = (
    "LOWER(TRIM(name)) LIKE '%covid%' OR LOWER(TRIM(name)) = 'third booster'"
)
ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = ROOT / "apps" / "backend" / "fixtures"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fixture_hashes() -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(FIXTURE_ROOT.rglob("*")):
        if path.is_file():
            hashes[str(path.relative_to(ROOT))] = sha256_file(path)
    return hashes


def read_fixture(path: Path) -> dict:
    return json.loads(path.read_text())


def expected_row_counts() -> dict[str, int]:
    centres = read_fixture(FIXTURE_ROOT / "reference" / "centres.json")
    parent_centre_count = sum(not row["key"].endswith("-satellite") for row in centres["centres"])
    users = read_fixture(FIXTURE_ROOT / "demo" / "users.json")
    operational = read_fixture(FIXTURE_ROOT / "demo" / "operational.json")
    synthetic = read_fixture(FIXTURE_ROOT / "demo" / "synthetic_profiles.json")
    for section in ("sangats", "families", "sevadars"):
        operational.setdefault(section, []).extend(synthetic[section])
    operational["expected_counts"] = operational_expected_counts(operational)
    legacy = read_fixture(FIXTURE_ROOT / "reference" / "legacy_configuration.json")
    legacy_event_types = {row["type_code"] for row in legacy["events"]} | {
        row["event_type_id"] for row in legacy["seva_area_details"]
    }
    legacy_seva_areas = (
        len({(row["event_type_id"], row["category_id"]) for row in legacy["seva_area_details"]})
        + len(
            {
                (row["event_type_id"], row["category_id"], row["seva_area_id"])
                for row in legacy["seva_area_details"]
            }
        )
        + len({row["id"] for row in legacy["seva_area_details"]})
    )
    counts = {
        "centre": len(centres["centres"]),
        "dev_fixture_marker": 1,
        "identity_account": len(users["users"]),
        "local_credential": len(users["users"]),
        "user": len(users["users"]),
        "user_centre_role": user_role_count(users),
    }
    counts.update(operational["expected_counts"])
    counts["event"] += len(legacy["events"])
    counts["event_type"] += len(legacy_event_types)
    counts["seva_area"] += legacy_seva_areas * parent_centre_count
    counts["legacy_configuration_code"] = 0
    counts["certificate_type"] = len(legacy["certificates"]) * len(centres["centres"])
    counts["sevadar_document_type"] = len(legacy["documents"]) * len(centres["centres"])
    return dict(sorted(counts.items()))


def operational_expected_counts(payload: dict) -> dict[str, int]:
    event_type_rows = [
        row for row in payload.get("event_types", []) if "legacy_event_type_code" not in row
    ]
    seva_area_rows = [
        row
        for row in payload.get("seva_areas", [])
        if "legacy_category_code" not in row and "legacy_detail_id" not in row
    ]
    default_leaves = sum(1 for row in seva_area_rows if row.get("parent_key"))
    return {
        "event": len(payload.get("events", [])),
        "event_type": len(event_type_rows),
        "family": len(payload.get("families", [])),
        "family_sangat": sum(len(row.get("sangats", [])) for row in payload.get("families", [])),
        "sangat": len(payload.get("sangats", [])),
        "sangat_address": len(payload.get("sangats", [])),
        "rotation_cycle": len(payload.get("rotation_cycles", [])),
        "rotation_proposal": len(payload.get("rotation_proposals", [])),
        "seva": len(payload.get("seva_assignments", [])),
        "seva_area": len(seva_area_rows) + default_leaves,
        "sevadar": len(payload.get("sevadars", [])),
        "waitlist_contact_attempt": len(payload.get("waitlist_contact_attempts", [])),
        "waitlist_entry": len(payload.get("waitlist_entries", [])),
        "waitlist_type": len(payload.get("waitlist_types", [])),
    }


def user_role_count(payload: dict) -> int:
    total = 0
    for row in payload["users"]:
        if "centre_codes" in row:
            total += len(row["centre_codes"])
        else:
            total += 1
    return total


def seed_version() -> str:
    operational = read_fixture(FIXTURE_ROOT / "demo" / "operational.json")
    return str(operational["seed_version"])


def migration_head() -> str:
    versions = ROOT / "apps" / "backend" / "app" / "alembic" / "versions"
    revisions: dict[str, str | None] = {}
    for path in versions.glob("*.py"):
        revision = None
        down_revision = None
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith("revision = "):
                revision = stripped.split("=", 1)[1].strip().strip('"')
            elif stripped.startswith("down_revision = "):
                value = stripped.split("=", 1)[1].strip()
                down_revision = None if value == "None" else value.strip('"')
        if revision:
            revisions[revision] = down_revision
    parents = {parent for parent in revisions.values() if parent}
    heads = sorted(set(revisions) - parents)
    return ",".join(heads)


def prepare_database(path: Path, expected_counts: dict[str, int]) -> dict[str, int]:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        for table in RETIRED_TABLES:
            present = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            if present:
                count = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                raise RuntimeError(
                    f"QA database contains retired table {table} with {count} row(s)"
                )
        removed_certificates = connection.execute(
            f"SELECT name FROM certificate_type WHERE {REMOVED_DEMO_CERTIFICATE_QUERY}"
        ).fetchall()
        if removed_certificates:
            names = sorted(str(row[0]) for row in removed_certificates)
            raise RuntimeError(f"QA database contains removed certificate types: {names}")
        counts: dict[str, int] = {}
        for table in expected_counts:
            row = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
            counts[table] = int(row[0])
        mismatches = {
            table: {"expected": expected, "actual": counts[table]}
            for table, expected in expected_counts.items()
            if counts[table] != expected
        }
        if mismatches:
            raise RuntimeError(f"fixture row count mismatch: {mismatches}")
        return counts


def build_manifest(database: Path, tested_sha: str) -> dict:
    expected_counts = expected_row_counts()
    row_counts = prepare_database(database, expected_counts)
    return {
        "schema_version": 1,
        "generated_at": iso_utc(datetime.now(UTC)),
        "tested_sha": tested_sha,
        "migration_head": migration_head(),
        "seed_version": seed_version(),
        "database": {
            "path": "sims-qa.sqlite3",
            "sha256": sha256_file(database),
            "bytes": database.stat().st_size,
        },
        "expected_row_counts": expected_counts,
        "row_counts": row_counts,
        "fixture_files": fixture_hashes(),
    }


def write_archive(database: Path, manifest_path: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(database, "sims-qa.sqlite3")
        archive.write(manifest_path, "build-manifest.json")
    expanded = database.stat().st_size + manifest_path.stat().st_size
    if output.stat().st_size > MAX_COMPRESSED_BYTES:
        raise RuntimeError("fixture archive exceeds 20 MiB compressed cap")
    if expanded > MAX_EXPANDED_BYTES:
        raise RuntimeError("fixture archive exceeds 50 MiB expanded cap")


def write_envelope(args: argparse.Namespace, archive: Path, manifest_path: Path) -> None:
    if args.publication_envelope is None:
        return
    created_at = datetime.now(UTC).replace(microsecond=0)
    expires_at = created_at + PUBLICATION_RETENTION
    envelope = {
        "schema_version": 1,
        "trust_class": args.trust_class,
        "event_name": args.event_name,
        "ref": args.ref,
        "repository": args.repository,
        "workflow": args.workflow,
        "producer": args.producer,
        "tested_sha": args.tested_sha,
        "artifact_name": args.artifact_name,
        "archive_sha256": sha256_file(archive),
        "inner_manifest_sha256": sha256_file(manifest_path),
        "created_at": iso_utc(created_at),
        "expires_at": iso_utc(expires_at),
    }
    args.publication_envelope.parent.mkdir(parents=True, exist_ok=True)
    args.publication_envelope.write_text(json.dumps(envelope, indent=2, sort_keys=True) + "\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--publication-envelope", type=Path)
    parser.add_argument("--tested-sha", default=os.getenv("GITHUB_SHA", "local"))
    parser.add_argument("--trust-class", default="UNTRUSTED-UNMERGED")
    parser.add_argument("--event-name", default=os.getenv("GITHUB_EVENT_NAME", "local"))
    parser.add_argument("--ref", default=os.getenv("GITHUB_REF", "local"))
    parser.add_argument("--repository", default=os.getenv("GITHUB_REPOSITORY", "local"))
    parser.add_argument("--workflow", default=os.getenv("GITHUB_WORKFLOW", "local"))
    parser.add_argument("--producer", default="github-actions")
    parser.add_argument("--artifact-name", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    database = args.database.resolve()
    if not database.is_file():
        raise RuntimeError(f"database not found: {database}")
    manifest = build_manifest(database, args.tested_sha)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    write_archive(database, args.manifest, args.output)
    write_envelope(args, args.output, args.manifest)
    print(f"PASS: built QA fixture archive {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
