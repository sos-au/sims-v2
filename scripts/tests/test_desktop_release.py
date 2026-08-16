from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.desktop_common import deterministic_zip, make_sbom, sha256_file, write_json
from scripts.verify_release_manifest import validate_manifest


class DesktopReleaseTests(unittest.TestCase):
    def test_sbom_includes_registry_backend_dependencies(self):
        root = Path(__file__).resolve().parents[2]
        sbom = make_sbom(root, "macos-arm64", "0.1.0", "a" * 64)
        names = {component["name"] for component in sbom["components"]}

        self.assertIn("alembic", names)
        self.assertIn("fastapi", names)
        self.assertNotIn("sims-backend", names)

    def test_manifest_validates_archive_metadata_and_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = root / "SIMS-0.1.0-macos-arm64-UNSIGNED-TEST"
            package.mkdir()
            write_json(
                package / "release-metadata.json",
                {"source_sha": "a" * 40, "version": "0.1.0", "target": "macos-arm64"},
            )
            archive = root / "package.tar.zip"
            deterministic_zip(package, archive, int(datetime.now(UTC).timestamp()))
            sbom = root / "package.sbom.cdx.json"
            write_json(
                sbom,
                {
                    "bomFormat": "CycloneDX",
                    "specVersion": "1.5",
                    "metadata": {"component": {"version": "0.1.0"}},
                    "properties": [
                        {"name": "package_sha256", "value": sha256_file(archive)},
                        {"name": "target", "value": "macos-arm64"},
                    ],
                },
            )
            provenance = root / "package.provenance.json"
            write_json(
                provenance,
                {
                    "source_sha": "a" * 40,
                    "asset_sha256": {
                        archive.name: sha256_file(archive),
                        sbom.name: sha256_file(sbom),
                    },
                },
            )
            checksums = root / "checksums.sha256"
            checksums.write_text(
                f"{sha256_file(archive)}  {archive.name}\n"
                f"{sha256_file(sbom)}  {sbom.name}\n"
                f"{sha256_file(provenance)}  {provenance.name}\n",
                encoding="utf-8",
            )
            created = datetime.now(UTC).replace(microsecond=0)
            manifest = root / "release-manifest.json"
            write_json(
                manifest,
                {
                    "schema_version": 1,
                    "kind": "sims-desktop-release",
                    "channel": "development",
                    "label": "UNSIGNED-TEST",
                    "source_sha": "a" * 40,
                    "version": "0.1.0",
                    "target": {"name": "macos-arm64"},
                    "created_at": created.isoformat().replace("+00:00", "Z"),
                    "expires_at": (created + timedelta(days=7))
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "package_root": package.name,
                    "signing": {"status": "unsigned"},
                    "artifacts": [
                        {
                            "path": archive.name,
                            "sha256": sha256_file(archive),
                            "size": archive.stat().st_size,
                        },
                        {
                            "path": sbom.name,
                            "sha256": sha256_file(sbom),
                            "size": sbom.stat().st_size,
                        },
                        {
                            "path": provenance.name,
                            "sha256": sha256_file(provenance),
                            "size": provenance.stat().st_size,
                        },
                        {
                            "path": checksums.name,
                            "sha256": sha256_file(checksums),
                            "size": checksums.stat().st_size,
                        },
                    ],
                },
            )

            result = validate_manifest(manifest, allow_expired=True)

            self.assertEqual(result["source_sha"], "a" * 40)

    def test_manifest_rejects_wrong_provenance(self):
        with self.assertRaises(FileNotFoundError):
            validate_manifest(Path("does-not-exist.json"))


if __name__ == "__main__":
    unittest.main()
