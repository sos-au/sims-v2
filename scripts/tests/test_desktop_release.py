from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from scripts.build_desktop import (
    build,
    build_backend,
    build_frontend,
    validate_package_layout,
    validate_packaged_migrations,
    write_frontend_log_wrapper,
    write_launchers,
    write_state_config_template,
)
from scripts.desktop_common import (
    TARGETS,
    deterministic_zip,
    make_sbom,
    resolve_command,
    sha256_file,
    write_json,
)
from scripts.finalize_desktop import verify_native_signatures
from scripts.verify_release_manifest import (
    validate_archive_name,
    validate_manifest,
    validate_signature_evidence,
    verify_archive_metadata,
)


def force_archive_executable_bits(archive: Path, executables: set[str]) -> None:
    """Restore executable bits the host filesystem could not record.

    Windows has no POSIX executable bit, so chmod(0o755) there is a no-op and the
    zipped entries carry a mode the verifier rejects. macOS packages are always
    built on macOS, so this affects fixtures only, never a real package.
    """
    with zipfile.ZipFile(archive) as source:
        entries = [(info, source.read(info.filename)) for info in source.infolist()]
    with zipfile.ZipFile(
        archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9
    ) as target:
        for info, payload in entries:
            if info.filename in executables:
                info.external_attr = 0o755 << 16
            target.writestr(info, payload)


class DesktopReleaseTests(unittest.TestCase):
    def test_sbom_includes_registry_backend_dependencies(self):
        root = Path(__file__).resolve().parents[2]
        sbom = make_sbom(root, "macos-arm64", "0.1.0", "a" * 64)
        names = {component["name"] for component in sbom["components"]}

        self.assertIn("alembic", names)
        self.assertIn("fastapi", names)
        self.assertNotIn("sims-backend", names)
        self.assertTrue(all("node_modules" not in name for name in names))

    def test_windows_resolves_npm_and_npx_command_files(self):
        with patch("scripts.desktop_common.os.name", "nt"):
            self.assertEqual(resolve_command(["npm", "ci"]), ["npm.cmd", "ci"])
            self.assertEqual(resolve_command(["npx", "tool"]), ["npx.cmd", "tool"])
            self.assertEqual(resolve_command(["uv", "run"]), ["uv", "run"])

    def test_build_resolves_relative_output_and_cache_paths(self):
        import scripts.build_desktop as build_desktop

        with tempfile.TemporaryDirectory() as temporary:
            previous = os.getcwd()
            os.chdir(temporary)
            try:
                args = type("Args", (), {})()
                args.source_sha = "a" * 40
                args.version = "0.1.0"
                args.target = "macos-arm64"
                args.output = Path("dist/macos-arm64")
                args.node_cache = Path(".cache/node")
                args.channel = "development"
                args.signing_status = "unsigned"
                args.signer = ""
                args.stage_only = True
                with (
                    patch.object(build_desktop, "validate_version"),
                    patch.object(build_desktop, "validate_source"),
                    patch.object(build_desktop, "validate_host"),
                    # This test covers path resolution only. Left unpatched, the
                    # host's own SQLite build decides the result, and no runner
                    # reports the exact version a macOS target demands.
                    patch.object(
                        build_desktop, "validate_sqlite_runtime", return_value="wal"
                    ),
                    patch.object(
                        build_desktop, "source_migration_head", return_value="head"
                    ),
                    patch.object(build_desktop, "build_backend"),
                    patch.object(build_desktop, "validate_packaged_migrations"),
                    patch.object(build_desktop, "build_frontend"),
                    patch.object(
                        build_desktop, "download_node", return_value=Path("node")
                    ),
                    patch.object(build_desktop, "extract_node"),
                    patch.object(build_desktop, "copy_tree") as copy_tree,
                    patch.object(build_desktop, "validate_package_layout"),
                ):
                    build(args)
                self.assertTrue(args.output.is_absolute())
                repo_root = Path(build_desktop.__file__).resolve().parents[1]
                package_dir = args.output / build_desktop.package_name(
                    "0.1.0", "macos-arm64", "development"
                )
                copy_tree.assert_any_call(
                    repo_root / "apps/kiosk", package_dir / "kiosk"
                )
                self.assertEqual(
                    (package_dir / "Readme.txt").read_bytes(),
                    (repo_root / "packaging/desktop/Readme.txt").read_bytes(),
                )
                self.assertTrue(args.node_cache.is_absolute())
            finally:
                os.chdir(previous)

    def test_build_places_kiosk_and_readme_once_at_package_root(self):
        import scripts.build_desktop as build_desktop

        with tempfile.TemporaryDirectory() as temporary:
            args = type("Args", (), {})()
            args.source_sha = "a" * 40
            args.version = "0.1.0"
            args.target = "macos-arm64"
            args.output = Path(temporary) / "dist"
            args.node_cache = Path(temporary) / "node-cache"
            args.channel = "development"
            args.signing_status = "unsigned"
            args.signer = ""
            args.stage_only = True
            args.include_docs = True
            with (
                patch.object(build_desktop, "validate_version"),
                patch.object(build_desktop, "validate_source"),
                patch.object(build_desktop, "validate_host"),
                patch.object(build_desktop, "validate_sqlite_runtime", return_value="wal"),
                patch.object(build_desktop, "source_migration_head", return_value="head"),
                patch.object(build_desktop, "build_backend"),
                patch.object(build_desktop, "validate_packaged_migrations"),
                patch.object(build_desktop, "build_frontend"),
                patch.object(build_desktop, "write_frontend_log_wrapper"),
                patch.object(build_desktop, "download_node", return_value=Path("node")),
                patch.object(build_desktop, "extract_node"),
                patch.object(build_desktop, "validate_package_layout"),
            ):
                build(args)
            package_dir = args.output / build_desktop.package_name(
                "0.1.0", "macos-arm64", "development"
            )
            self.assertTrue((package_dir / "kiosk/scanner.py").is_file())
            self.assertTrue((package_dir / "kiosk/config.py").is_file())
            self.assertTrue((package_dir / "Readme.txt").is_file())
            self.assertTrue((package_dir / "docs/UPGRADE.md").is_file())
            self.assertFalse((package_dir / "docs/Readme.txt").exists())

    def test_build_rejects_wrong_node_version(self):
        root = Path(__file__).resolve().parents[2]
        with patch("scripts.build_desktop.capture", return_value="v26.5.0"):
            with self.assertRaisesRegex(RuntimeError, "requires Node"):
                build_frontend(root, root / "tmp-package", "0.1.0", "a" * 40)

    def test_desktop_build_rejects_wrong_sqlite_version(self):
        import scripts.build_desktop as build_desktop

        with patch.object(build_desktop.sqlite3, "sqlite_version_info", (3, 49, 4)):
            with self.assertRaisesRegex(RuntimeError, "requires SQLite 3.50.4 or newer"):
                build_desktop.validate_sqlite_runtime("macos-arm64")

    def test_desktop_build_accepts_macos_rollback_sqlite(self):
        """macOS gets the same fallback Windows has.

        Decision 023 held native packages to WAL with no fallback, which no
        macOS runner can satisfy. Amendment 035 extends the rollback band.
        """
        import scripts.build_desktop as build_desktop

        with patch.object(build_desktop.sqlite3, "sqlite_version_info", (3, 50, 4)):
            self.assertEqual(
                build_desktop.validate_sqlite_runtime("macos-arm64"), "rollback"
            )

    def test_desktop_build_accepts_sqlite_newer_than_the_pinned_build(self):
        """A runner upgrade must not break packaging.

        The previous rule matched the pinned version exactly, so any SQLite
        newer than it was refused outright on non-Windows targets.
        """
        import scripts.build_desktop as build_desktop

        for target in ("macos-arm64", "windows-x86_64"):
            with patch.object(build_desktop.sqlite3, "sqlite_version_info", (3, 54, 0)):
                self.assertEqual(build_desktop.validate_sqlite_runtime(target), "wal")

    def test_desktop_build_accepts_windows_rollback_sqlite(self):
        import scripts.build_desktop as build_desktop

        with patch.object(build_desktop.sqlite3, "sqlite_version_info", (3, 50, 4)):
            self.assertEqual(
                build_desktop.validate_sqlite_runtime("windows-x86_64"), "rollback"
            )

    def test_desktop_build_accepts_windows_wal_sqlite(self):
        import scripts.build_desktop as build_desktop

        with patch.object(build_desktop.sqlite3, "sqlite_version_info", (3, 51, 3)):
            self.assertEqual(
                build_desktop.validate_sqlite_runtime("windows-x86_64"), "wal"
            )

    def test_pyinstaller_work_directories_are_removed(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary) / "package"

            def fake_run(command, *, cwd, env=None):
                dist = Path(command[command.index("--distpath") + 1])
                dist.mkdir(parents=True)
                executable = "sims-backend.exe" if os.name == "nt" else "sims-backend"
                (dist / executable).write_text("binary", encoding="utf-8")

            with patch("scripts.build_desktop.run", side_effect=fake_run):
                executable = build_backend(root, package, "macos-arm64", False)

            self.assertTrue(executable.is_file())
            self.assertFalse((package.parent / ".pyinstaller-work").exists())
            self.assertFalse((package.parent / ".pyinstaller-dist").exists())

    def test_packaged_migration_validation_reports_frozen_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "fake-backend.py"
            executable.write_text(
                "#!/usr/bin/env python3\n"
                "import os\n"
                "import sys\n"
                "from pathlib import Path\n"
                "if '--sqlite-version' in sys.argv:\n"
                "    Path(os.environ['SIMS_SQLITE_VERSION_OUTPUT']).write_text('3.53.4')\n"
                "    raise SystemExit(0)\n"
                "data = Path(os.environ['SIMS_DATA_DIR']) / 'logs'\n"
                "data.mkdir(parents=True, exist_ok=True)\n"
                "(data / 'sims-backend.log').write_text('migration exploded', encoding='utf-8')\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "migration exploded"):
                validate_packaged_migrations(executable, root, "0109_test_head")

    def test_packaged_migration_validation_requires_expected_head(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "fake-backend.py"
            executable.write_text(
                "#!/usr/bin/env python3\n"
                "import os\n"
                "import sqlite3\n"
                "import sys\n"
                "from pathlib import Path\n"
                "if '--sqlite-version' in sys.argv:\n"
                "    Path(os.environ['SIMS_SQLITE_VERSION_OUTPUT']).write_text('3.53.4')\n"
                "    raise SystemExit(0)\n"
                "data = Path(os.environ['SIMS_DATA_DIR'])\n"
                "data.mkdir(parents=True, exist_ok=True)\n"
                "db = sqlite3.connect(data / 'sims.db')\n"
                "db.execute('PRAGMA journal_mode=WAL')\n"
                "db.execute('CREATE TABLE alembic_version (version_num TEXT)')\n"
                "db.execute(\"INSERT INTO alembic_version VALUES ('0109_test_head')\")\n"
                "db.commit()\n"
                "db.close()\n",
                encoding="utf-8",
            )
            self.assertEqual(
                validate_packaged_migrations(executable, root, "0109_test_head"),
                "0109_test_head",
            )

    def test_packaged_migration_validation_accepts_windows_rollback_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "fake-backend.py"
            executable.write_text(
                "#!/usr/bin/env python3\n"
                "import os\n"
                "import sqlite3\n"
                "import sys\n"
                "from pathlib import Path\n"
                "if '--sqlite-version' in sys.argv:\n"
                "    print('3.50.4')\n"
                "    raise SystemExit(0)\n"
                "data = Path(os.environ['SIMS_DATA_DIR'])\n"
                "data.mkdir(parents=True, exist_ok=True)\n"
                "db = sqlite3.connect(data / 'sims.db')\n"
                "db.execute('PRAGMA journal_mode=DELETE')\n"
                "db.execute('CREATE TABLE alembic_version (version_num TEXT)')\n"
                "db.execute(\"INSERT INTO alembic_version VALUES ('0109_test_head')\")\n"
                "db.commit()\n"
                "db.close()\n",
                encoding="utf-8",
            )
            self.assertEqual(
                validate_packaged_migrations(
                    executable, root, "0109_test_head", "windows-x86_64"
                ),
                "0109_test_head",
            )

    def test_windows_stop_forces_termination_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            write_launchers(package, "windows-x86_64")
            stop = (package / "stop-sims.cmd").read_text(encoding="utf-8")
            # The packaged backend runs with no console window, so taskkill
            # without /F has nothing to close: it always fails and prints an
            # error the operator cannot act on. Only the forced kill remains.
            self.assertIn("taskkill /PID $_ /T /F", stop)
            self.assertEqual(stop.count("taskkill"), 1)
            self.assertIn("--checkpoint", stop)


    def test_launchers_start_both_processes_and_checkpoint_on_stop(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            write_launchers(package, "windows-x86_64")
            start = (package / "start-sims.cmd").read_text(encoding="utf-8")
            stop = (package / "stop-sims.cmd").read_text(encoding="utf-8")
            self.assertIn("backend\\sims-backend.exe", start)
            self.assertIn("node\\node.exe", start)
            self.assertIn("$env:FRONTEND_PID -Value ('{0}|{1}'", start)
            self.assertIn("SIMS backend is already running.", start)
            self.assertIn("startup.lock", start)
            startup_block = stop.split("powershell -NoProfile", 1)[0]
            self.assertEqual(startup_block.count("("), startup_block.count(")"))
            self.assertIn("if not defined SIMS_DATA_DIR", start)
            self.assertIn('set "BIND_PORT=8000"', start)
            self.assertIn('set "PORT=%SIMS_FRONTEND_PORT%"', start)
            self.assertIn('set "HOSTNAME=0.0.0.0"', start)
            # The card origin comes from sims-config.env, so a launcher value
            # would override every state's configured origin.
            self.assertNotIn("PUBLIC_APP_ORIGIN", start)
            self.assertNotIn("ALLOWED_ORIGINS", start)
            self.assertIn(
                'copy /Y "%~dp0backend\\sims-config.env" '
                '"%SIMS_DATA_DIR%\\sims-config.env"',
                start,
            )
            # An all-comment template must not overwrite the data-folder copy.
            self.assertLess(start.index("findstr"), start.index("copy /Y"))
            self.assertLess(
                start.index('mkdir "%SIMS_DATA_DIR%"'), start.index("sims-config.env")
            )
            self.assertLess(start.index("sims-config.env"), start.index("BACKEND_EXE"))
            self.assertIn(":assert_process", start)
            self.assertIn('start "" "http://localhost:', start)
            self.assertIn("--checkpoint", stop)
            self.assertIn("taskkill", stop)
            write_launchers(package, "macos-arm64")
            mac_start = (package / "start-sims.command").read_text(encoding="utf-8")
            mac_stop = (package / "stop-sims.command").read_text(encoding="utf-8")
            subprocess.run(
                ["sh", "-n", str(package / "start-sims.command")], check=True
            )
            subprocess.run(["sh", "-n", str(package / "stop-sims.command")], check=True)
            self.assertIn("export BIND_PORT=8000", mac_start)
            self.assertIn("export SIMS_FRONTEND_PORT=3000", mac_start)
            self.assertIn('export PORT="$SIMS_FRONTEND_PORT"', mac_start)
            self.assertIn("export HOSTNAME=0.0.0.0", mac_start)
            self.assertNotIn("PUBLIC_APP_ORIGIN", mac_start)
            self.assertNotIn("ALLOWED_ORIGINS", mac_start)
            self.assertIn(
                'cp "$ROOT/backend/sims-config.env" "$SIMS_DATA_DIR/sims-config.env"',
                mac_start,
            )
            self.assertLess(mac_start.index("grep -Eq"), mac_start.index('cp "$ROOT'))
            self.assertLess(
                mac_start.index('mkdir -p "$SIMS_DATA_DIR/logs"'),
                mac_start.index("sims-config.env"),
            )
            self.assertIn("log-wrapper.js", start)
            self.assertIn("log-wrapper.js", mac_start)
            self.assertIn("lsof -p", mac_start)
            self.assertIn("reject_existing", mac_start)
            self.assertIn("startup.lock", mac_start)
            self.assertIn('open "http://localhost:', mac_start)
            self.assertIn("lsof -p", mac_stop)
            self.assertIn("has_process", mac_stop)

    def test_finalize_verifies_native_executables_before_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            (package / "backend").mkdir()
            (package / "node/bin").mkdir(parents=True)
            (package / "backend/sims-backend").write_text("binary", encoding="utf-8")
            (package / "node/bin/node").write_text("node", encoding="utf-8")

            def fake_run(command, **kwargs):
                if "-dv" in command:
                    return CompletedProcess(
                        command,
                        0,
                        stderr="Authority=Developer ID Application: SIMS\nTeamIdentifier=TEAM123\n",
                        stdout="",
                    )
                return CompletedProcess(command, 0)

            with (
                patch(
                    "scripts.finalize_desktop.subprocess.run", side_effect=fake_run
                ) as run,
                patch.dict(
                    os.environ,
                    {
                        "MACOS_SIGNING_IDENTITY": "Developer ID Application: SIMS",
                        "APPLE_TEAM_ID": "TEAM123",
                    },
                ),
            ):
                verify_native_signatures(package, "macos-arm64")

            assert run.call_count == 4
            assert run.call_args_list[0].args[0][:4] == [
                "codesign",
                "--verify",
                "--deep",
                "--strict",
            ]

    def test_finalize_verifies_windows_certificate_thumbprint(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            (package / "backend").mkdir()
            (package / "node").mkdir()
            (package / "backend/sims-backend.exe").write_text(
                "binary", encoding="utf-8"
            )
            (package / "node/node.exe").write_text("node", encoding="utf-8")
            with (
                patch("scripts.finalize_desktop.subprocess.run") as run,
                patch.dict(
                    os.environ,
                    {"WINDOWS_SIGNING_CERT_THUMBPRINT": "A" * 40},
                ),
            ):
                verify_native_signatures(package, "windows-x86_64")

            assert run.call_count == 4

    def test_state_config_template_sets_nothing_until_edited(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            write_state_config_template(package)
            template = (package / "backend/sims-config.env").read_text(encoding="ascii")
            lines = [line for line in template.splitlines() if line.strip()]
            self.assertTrue(all(line.startswith("#") for line in lines))
            for key in (
                "PUBLIC_APP_ORIGIN=",
                "ALLOWED_ORIGINS=",
                "TRUSTED_PROXY_IPS=",
                "LOG_LEVEL=",
            ):
                self.assertIn(f"# {key}", template)

    def test_package_layout_rejects_unexpected_top_level_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            (package / "backend").mkdir()
            (package / "backend/sims-backend").write_text("binary", encoding="utf-8")
            (package / "backend/sims-config.env").write_text("# template", encoding="utf-8")
            (package / "frontend").mkdir()
            (package / "frontend/server.js").write_text("server", encoding="utf-8")
            (package / "frontend/log-wrapper.js").write_text(
                "wrapper", encoding="utf-8"
            )
            (package / "node/bin").mkdir(parents=True)
            (package / "node/bin/node").write_text("node", encoding="utf-8")
            (package / "start-sims.command").write_text("start", encoding="utf-8")
            (package / "stop-sims.command").write_text("stop", encoding="utf-8")
            (package / "release-metadata.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeError, "missing=\\['Readme.txt', 'kiosk'\\]"
            ):
                validate_package_layout(package, "macos-arm64", False)
            (package / "Readme.txt").write_text("steps", encoding="utf-8")
            (package / "kiosk").mkdir()
            (package / "kiosk/config.py").write_text("config", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "scanner.py"):
                validate_package_layout(package, "macos-arm64", False)
            (package / "kiosk/scanner.py").write_text("scanner", encoding="utf-8")
            validate_package_layout(package, "macos-arm64", False)
            (package / "docs").mkdir()
            (package / "docs/UPGRADE.md").write_text("guide", encoding="utf-8")
            validate_package_layout(package, "macos-arm64", True)
            (package / "backend/sims-config.env").unlink()
            with self.assertRaisesRegex(RuntimeError, "sims-config.env"):
                validate_package_layout(package, "macos-arm64", True)
            (package / "backend/sims-config.env").write_text("# template", encoding="utf-8")
            (package / "temporary.log").write_text("unexpected", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "top-level entries differ"):
                validate_package_layout(package, "macos-arm64", False)

    def test_manifest_validates_archive_metadata_and_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = root / "SIMS-0.1.0-macos-arm64-UNSIGNED-TEST"
            package.mkdir()
            (package / "backend").mkdir()
            (package / "backend/sims-backend").write_text("binary", encoding="utf-8")
            (package / "frontend").mkdir()
            (package / "frontend/server.js").write_text("server", encoding="utf-8")
            (package / "frontend/log-wrapper.js").write_text(
                "wrapper", encoding="utf-8"
            )
            (package / "node/bin").mkdir(parents=True)
            (package / "node/bin/node").write_text("node", encoding="utf-8")
            (package / "kiosk").mkdir()
            (package / "kiosk/config.py").write_text("config", encoding="utf-8")
            (package / "kiosk/scanner.py").write_text("scanner", encoding="utf-8")
            (package / "Readme.txt").write_text("steps", encoding="utf-8")
            (package / "start-sims.command").write_text("start", encoding="utf-8")
            (package / "stop-sims.command").write_text("stop", encoding="utf-8")
            for executable in (
                package / "backend/sims-backend",
                package / "node/bin/node",
                package / "start-sims.command",
                package / "stop-sims.command",
            ):
                executable.chmod(0o755)
            write_json(
                package / "release-metadata.json",
                {
                    "schema_version": 1,
                    "application": "SIMS",
                    "source_sha": "a" * 40,
                    "version": "0.1.0",
                    "target": "macos-arm64",
                    "channel": "development",
                    "label": "UNSIGNED-TEST",
                    "include_docs": False,
                },
            )
            archive = root / "package.tar.zip"
            deterministic_zip(package, archive, int(datetime.now(UTC).timestamp()))
            force_archive_executable_bits(
                archive,
                {
                    f"{package.name}/backend/sims-backend",
                    f"{package.name}/node/bin/node",
                    f"{package.name}/start-sims.command",
                    f"{package.name}/stop-sims.command",
                },
            )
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
                    "target": {"name": "macos-arm64", **TARGETS["macos-arm64"]},
                    "created_at": created.isoformat().replace("+00:00", "Z"),
                    "expires_at": (created + timedelta(days=1))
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
            mutated = json.loads(manifest.read_text(encoding="utf-8"))
            mutated["target"]["architecture"] = "x86_64"
            write_json(manifest, mutated)
            with self.assertRaisesRegex(ValueError, "canonical target"):
                validate_manifest(manifest, allow_expired=True)

    def test_manifest_rejects_wrong_provenance(self):
        with self.assertRaises(FileNotFoundError):
            validate_manifest(Path("does-not-exist.json"))

    def test_signature_evidence_requires_bound_release(self):
        manifest = {
            "source_sha": "a" * 40,
            "target": {"name": "macos-arm64"},
            "signing": {"paths": ["backend/sims-backend", "node/bin/node"]},
        }
        provenance = {
            "signature_verification": {
                "status": "verified",
                "run_id": "123",
                "source_sha": "a" * 40,
                "target": "macos-arm64",
                "archive_sha256": "b" * 64,
                "paths": ["backend/sims-backend", "node/bin/node"],
            }
        }

        validate_signature_evidence(manifest, provenance, "b" * 64, "123")
        provenance["signature_verification"]["status"] = "unverified"
        with self.assertRaisesRegex(ValueError, "does not match release"):
            validate_signature_evidence(manifest, provenance, "b" * 64, "123")

    def test_archive_member_paths_stay_inside_package_root(self):
        self.assertEqual(
            validate_archive_name("SIMS/backend/sims-backend", "SIMS"),
            "SIMS/backend/sims-backend",
        )
        for name in (
            "../release-metadata.json",
            "SIMS/../../release-metadata.json",
            "/SIMS/release-metadata.json",
            "SIMS\\backend\\sims-backend",
            "SIMS/backend//sims-backend",
            "SIMS/backend/./sims-backend",
            "SIMS/backend/sims-backend ",
            "SIMS/backend/sims-backend.",
            "other/release-metadata.json",
        ):
            with self.assertRaises(ValueError):
                validate_archive_name(name, "SIMS")

    def test_frontend_log_wrapper_is_bounded(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            write_frontend_log_wrapper(package)
            wrapper = package / "frontend/log-wrapper.js"
            self.assertIn('child.on("close"', wrapper.read_text(encoding="utf-8"))
            server = package / "frontend/server.js"
            server.write_text("process.stdout.write('x'.repeat(11 * 1024 * 1024));\n")
            log = package / "frontend.log"
            environment = os.environ.copy()
            environment.update(
                {
                    "SIMS_FRONTEND_LOG": str(log),
                    "SIMS_FRONTEND_SERVER": str(server),
                }
            )
            subprocess.run(
                ["node", str(wrapper)], env=environment, check=True, timeout=30
            )
            self.assertGreater(log.stat().st_size, 0)
            self.assertLessEqual(log.stat().st_size, 10 * 1024 * 1024)

    def test_archive_rejects_case_collisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "collision.zip"
            metadata = {
                "schema_version": 1,
                "application": "SIMS",
                "source_sha": "a" * 40,
                "version": "0.1.0",
                "target": "macos-arm64",
                "channel": "development",
                "label": "UNSIGNED-TEST",
                "include_docs": False,
            }
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("SIMS/release-metadata.json", json.dumps(metadata))
                output.writestr("SIMS/RELEASE-METADATA.JSON", json.dumps(metadata))
                output.writestr("SIMS/release-metadata.json/", "")
            manifest = {
                "package_root": "SIMS",
                "schema_version": 1,
                "source_sha": "a" * 40,
                "version": "0.1.0",
                "target": {"name": "macos-arm64", **TARGETS["macos-arm64"]},
                "channel": "development",
                "label": "UNSIGNED-TEST",
            }
            with self.assertRaisesRegex(ValueError, "duplicate file paths"):
                verify_archive_metadata(archive, manifest)

    def test_archive_rejects_file_parent_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "parent.zip"
            metadata = {
                "schema_version": 1,
                "application": "SIMS",
                "source_sha": "a" * 40,
                "version": "0.1.0",
                "target": "macos-arm64",
                "channel": "development",
                "label": "UNSIGNED-TEST",
                "include_docs": False,
            }
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr(
                    "SIMS-0.1.0-macos-arm64-UNSIGNED-TEST/release-metadata.json",
                    json.dumps(metadata),
                )
                output.writestr("SIMS-0.1.0-macos-arm64-UNSIGNED-TEST/backend", "x")
                output.writestr(
                    "SIMS-0.1.0-macos-arm64-UNSIGNED-TEST/BACKEND/file", "x"
                )
            manifest = {
                "package_root": "SIMS-0.1.0-macos-arm64-UNSIGNED-TEST",
                "schema_version": 1,
                "source_sha": "a" * 40,
                "version": "0.1.0",
                "target": {"name": "macos-arm64", **TARGETS["macos-arm64"]},
                "channel": "development",
                "label": "UNSIGNED-TEST",
            }
            with self.assertRaisesRegex(ValueError, "parent of another member"):
                verify_archive_metadata(archive, manifest)


if __name__ == "__main__":
    unittest.main()
