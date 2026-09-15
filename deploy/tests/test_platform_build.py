from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "setup-host.sh"
ENV_EXAMPLE = ROOT / "deploy" / ".env.example"


class PlatformBuildTests(unittest.TestCase):
    def _run_shell(
        self, script: str, *, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ | {"SIMS_TEST_SCRIPT": str(SCRIPT)}
        if env:
            environment.update(env)
        return subprocess.run(
            ["bash", "-c", script],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_detect_host_os_reads_id_without_executing_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            os_release = Path(directory) / "os-release"
            marker = Path(directory) / "executed"
            os_release.write_text(
                f'ID="rocky"\nRUN="touch {marker}"\n', encoding="utf-8"
            )
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
detect_host_os "$SIMS_OS_RELEASE"
printf '%s|%s\n' "$SIMS_HOST_OS" "$SIMS_HOST_OS_NAME"
""",
                env={"SIMS_OS_RELEASE": str(os_release)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "rocky|Rocky Linux")
            self.assertFalse(marker.exists())

    def test_unsupported_host_os_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            os_release = Path(directory) / "os-release"
            os_release.write_text("ID=fedora\n", encoding="utf-8")
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
trap - ERR
set +e
detect_host_os "$SIMS_OS_RELEASE"
status=$?
printf 'status=%s\n' "$status"
exit 0
""",
                env={"SIMS_OS_RELEASE": str(os_release)},
            )
            self.assertIn("status=1", result.stdout)
            self.assertIn("unsupported host operating system ID: fedora", result.stderr)

    def test_debian_build_uses_existing_compose_build_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls"
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
load_config() { SIMS_HOST_OS=debian; SIMS_HOST_OS_NAME=Debian; }
prepare_paths() { :; }
compose() {
    printf 'compose %s\n' "$*" >> "$SIMS_CALL_LOG"
}
docker() {
    [[ "$1" = image && "$2" = inspect ]] || return 1
    printf 'sha256:test\n'
}
SIMS_CADDY_IMAGE=caddy
SIMS_MDNS_IMAGE=mdns
SIMS_FRONTEND_IMAGE=frontend
SIMS_BACKEND_IMAGE=backend
build_images
""",
                env={"SIMS_CALL_LOG": str(call_log), "TMPDIR": directory},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                call_log.read_text(encoding="utf-8").strip(),
                "compose build --pull --quiet",
            )
            self.assertNotIn("buildx bake", call_log.read_text(encoding="utf-8"))

    def test_rocky_build_uses_buildx_entitlements(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls"
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
load_config() { SIMS_HOST_OS=rocky; SIMS_HOST_OS_NAME='Rocky Linux'; }
prepare_paths() { :; }
compose() {
    printf 'compose %s\n' "$*" >> "$SIMS_CALL_LOG"
    [[ "$*" = 'build --pull --print' ]] && printf 'target "default" {}\n'
}
docker() {
    if [[ "$1" = buildx ]]; then
        printf 'docker %s pwd=%s\n' "$*" "$PWD" >> "$SIMS_CALL_LOG"
        return 0
    fi
    [[ "$1" = image && "$2" = inspect ]] || return 1
    printf 'sha256:test\n'
}
SIMS_CADDY_IMAGE=caddy
SIMS_MDNS_IMAGE=mdns
SIMS_FRONTEND_IMAGE=frontend
SIMS_BACKEND_IMAGE=backend
cd "$TMPDIR"
build_images
""",
                env={
                    "SIMS_CALL_LOG": str(call_log),
                    "TMPDIR": directory,
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = call_log.read_text(encoding="utf-8")
            self.assertIn("compose build --pull --print", calls)
            self.assertIn("--load", calls)
            self.assertIn("--allow network.host", calls)
            self.assertIn(f"--allow fs.read={ROOT}", calls)
            self.assertIn("--pull --progress quiet", calls)
            self.assertIn(f"pwd={ROOT}", calls)

    def test_rocky_build_cleans_bake_file_after_build_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
trap - ERR
load_config() { SIMS_HOST_OS=rocky; SIMS_HOST_OS_NAME='Rocky Linux'; }
prepare_paths() { :; }
compose() { printf 'target "default" {}\n'; }
docker() {
    [[ "$1" = buildx ]] && return 1
    return 1
}
SIMS_CADDY_IMAGE=caddy
SIMS_MDNS_IMAGE=mdns
SIMS_FRONTEND_IMAGE=frontend
SIMS_BACKEND_IMAGE=backend
set +e
build_images
status=$?
printf 'status=%s\n' "$status"
exit 0
""",
                env={"TMPDIR": directory},
            )
            self.assertIn("status=1", result.stdout)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_example_backup_limit_is_25_gibibytes(self) -> None:
        values = {
            line.split("=", 1)[0]: line.split("=", 1)[1]
            for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
            if "=" in line
        }
        self.assertEqual(values["SIMS_MAX_BACKUP_BYTES"], "26843545600")


if __name__ == "__main__":
    unittest.main()
