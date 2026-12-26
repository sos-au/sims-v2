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
                f'ID="debian"\nRUN="touch {marker}"\n', encoding="utf-8"
            )
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
detect_host_os "$SIMS_OS_RELEASE"
printf '%s\n' "$SIMS_HOST_OS_NAME"
""",
                env={"SIMS_OS_RELEASE": str(os_release)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "Debian")
            self.assertFalse(marker.exists())

    def test_unsupported_host_os_is_rejected(self) -> None:
        for host_os in ("fedora", "rocky"):
            with self.subTest(host_os=host_os), tempfile.TemporaryDirectory() as directory:
                os_release = Path(directory) / "os-release"
                os_release.write_text(f"ID={host_os}\n", encoding="utf-8")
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
                self.assertIn(
                    f"unsupported host operating system ID: {host_os}; "
                    "the only supported ID is debian",
                    result.stderr,
                )

    def test_build_images_uses_compose_build(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls"
            result = self._run_shell(
                """
source "$SIMS_TEST_SCRIPT"
load_config() { :; }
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

    def test_example_backup_limit_is_25_gibibytes(self) -> None:
        values = {
            line.split("=", 1)[0]: line.split("=", 1)[1]
            for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
            if "=" in line
        }
        self.assertEqual(values["SIMS_MAX_BACKUP_BYTES"], "26843545600")


if __name__ == "__main__":
    unittest.main()
