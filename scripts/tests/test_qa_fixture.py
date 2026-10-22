from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path

from scripts.build_qa_fixture import write_envelope
from scripts.verify_qa_fixture import parse_time, verify


def make_fixture(root: Path) -> tuple[Path, Path]:
    database = b"sqlite fixture bytes"
    manifest = root / "build-manifest.json"
    manifest.write_bytes(
        json.dumps(
            {
                "tested_sha": "a" * 40,
                "database": {"sha256": hashlib.sha256(database).hexdigest()},
            }
        ).encode()
    )
    archive = root / "sims-qa.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("build-manifest.json", manifest.read_bytes())
        handle.writestr("sims-qa.sqlite3", database)
    return archive, manifest


def envelope_args(envelope: Path) -> argparse.Namespace:
    return argparse.Namespace(
        publication_envelope=envelope,
        trust_class="UNTRUSTED-UNMERGED",
        event_name="pull_request",
        ref="refs/pull/1/merge",
        repository="sos-au/sims-v2",
        workflow="Application CI",
        producer="github-actions",
        tested_sha="a" * 40,
        artifact_name="sims-qa-sqlite-" + "a" * 40,
    )


def verify_args(archive: Path, manifest: Path, envelope: Path) -> argparse.Namespace:
    return argparse.Namespace(
        archive=archive,
        manifest=manifest,
        publication_envelope=envelope,
        allow_trust_class=["UNTRUSTED-UNMERGED"],
        allow_producer=["github-actions"],
    )


class QaFixtureRetentionTests(unittest.TestCase):
    def test_envelope_expiry_matches_one_day_artifact_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive, manifest = make_fixture(root)
            envelope = root / "publication-envelope.json"

            write_envelope(envelope_args(envelope), archive, manifest)

            data = json.loads(envelope.read_text())
            interval = parse_time(data["expires_at"]) - parse_time(data["created_at"])
            self.assertEqual(interval, timedelta(days=1))
            verify(verify_args(archive, manifest, envelope))

    def test_verifier_rejects_seven_day_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive, manifest = make_fixture(root)
            envelope = root / "publication-envelope.json"
            write_envelope(envelope_args(envelope), archive, manifest)
            data = json.loads(envelope.read_text())
            created = parse_time(data["created_at"])
            data["expires_at"] = (created + timedelta(days=7)).isoformat()
            envelope.write_text(json.dumps(data))

            with self.assertRaisesRegex(RuntimeError, "publication expiry"):
                verify(verify_args(archive, manifest, envelope))


if __name__ == "__main__":
    unittest.main()
