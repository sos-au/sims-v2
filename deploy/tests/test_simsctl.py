from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PUBLIC_SCRIPT = Path(__file__).resolve().parents[1] / "simsctl"
HOST_SETUP_SCRIPT = Path(__file__).resolve().parents[1] / "setup-host.sh"
SCRIPT = HOST_SETUP_SCRIPT


class SimsctlPublicBoundaryTests(unittest.TestCase):
    def test_public_help_lists_only_runtime_commands(self) -> None:
        result = subprocess.run(
            ["bash", str(PUBLIC_SCRIPT), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("update", "backup", "restore", "status", "logs"):
            self.assertIn(command, result.stdout)
        for command in (
            "init",
            "doctor",
            "build",
            "deploy",
            "ingress",
            "mdns",
            "firewall",
            "down",
        ):
            self.assertNotIn(f"  {command}", result.stdout)

    def test_public_command_rejects_host_setup_operations(self) -> None:
        result = subprocess.run(
            ["bash", str(PUBLIC_SCRIPT), "init"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown command", result.stderr)

    def test_public_wrapper_has_no_release_schema_configuration(self) -> None:
        source = PUBLIC_SCRIPT.read_text(encoding="utf-8")

        self.assertNotIn("TARGET_REVISION", source)
        self.assertNotIn("SIMS_SCHEMA_REVISION", source)

    def test_update_runs_backup_migration_and_health_in_order(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                """
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\\n' "$*"; }
load_config() { record load_config; }
prepare_paths() { record prepare_paths; }
check_filesystem() { record check_filesystem; }
check_free_space() { record check_free_space; }
check_data_limits() { record check_data_limits; }
compose() { record "compose $*"; }
build_images() { record build_images; }
backup() { record "backup $*"; }
wait_backend_healthy() { record wait_backend_healthy; }
write_journal_state() { record "write_journal_state $*"; }
update_stack
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "load_config",
                "prepare_paths",
                "check_filesystem",
                "check_free_space",
                "check_data_limits",
                "compose config --quiet",
                "build_images",
                "backup 1",
                "compose stop backend",
                "compose --profile maintenance run --rm migrate",
                "compose up -d --wait",
                "wait_backend_healthy",
                "write_journal_state idle",
                "simsctl: update complete",
            ],
        )

    def test_update_stops_after_migration_failure(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                """
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\\n' "$*"; }
load_config() { record load_config; }
prepare_paths() { record prepare_paths; }
check_filesystem() { record check_filesystem; }
check_free_space() { record check_free_space; }
check_data_limits() { record check_data_limits; }
compose() {
    record "compose $*"
    [[ "$*" != "--profile maintenance run --rm migrate" ]]
}
build_images() { record build_images; }
backup() { record "backup $*"; }
wait_backend_healthy() { record wait_backend_healthy; }
write_journal_state() { record "write_journal_state $*"; }
update_stack
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "load_config",
                "prepare_paths",
                "check_filesystem",
                "check_free_space",
                "check_data_limits",
                "compose config --quiet",
                "build_images",
                "backup 1",
                "compose stop backend",
                "compose --profile maintenance run --rm migrate",
                "write_journal_state update_failed",
                "compose stop caddy frontend backend legacy-mdns",
                "write_journal_state idle",
            ],
        )
        self.assertIn("migration failed; Compose services stopped", result.stderr)
        self.assertNotIn("compose up -d --wait", result.stdout)
        self.assertNotIn("simsctl: update complete", result.stdout)

    def test_update_contains_stack_after_startup_failure(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                """
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\\n' "$*"; }
load_config() { record load_config; }
prepare_paths() { record prepare_paths; }
check_filesystem() { record check_filesystem; }
check_free_space() { record check_free_space; }
check_data_limits() { record check_data_limits; }
compose() {
    record "compose $*"
    if [[ "$*" = "up -d --wait" ]]; then
        return 1
    fi
}
build_images() { record build_images; }
backup() { record "backup $*"; }
wait_backend_healthy() { record wait_backend_healthy; }
write_journal_state() { record "write_journal_state $*"; }
update_stack
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "load_config",
                "prepare_paths",
                "check_filesystem",
                "check_free_space",
                "check_data_limits",
                "compose config --quiet",
                "build_images",
                "backup 1",
                "compose stop backend",
                "compose --profile maintenance run --rm migrate",
                "compose up -d --wait",
                "write_journal_state update_failed",
                "compose stop caddy frontend backend legacy-mdns",
                "write_journal_state idle",
            ],
        )
        self.assertNotIn("simsctl: update complete", result.stdout)
        self.assertIn("Compose startup failed; Compose services stopped", result.stderr)

    def test_failed_update_journal_is_contained_on_next_operation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / "operation.json"
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT),
                "SIMSCTL_JOURNAL_PATH": str(journal),
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    """
printf '{"phase":"update_failed"}\\n' > "$SIMSCTL_JOURNAL_PATH"
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\\n' "$*"; }
load_config() { record load_config; }
compose() { record "compose $*"; }
write_journal_state() { record "write_journal_state $*"; }
recover_interrupted
""",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout.splitlines(),
                [
                    "load_config",
                    "compose stop caddy frontend backend legacy-mdns",
                    "write_journal_state idle",
                ],
            )


class SimsctlLanAddressTests(unittest.TestCase):
    @staticmethod
    def _run_checker(expected: str, addresses: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ | {
            "SIMSCTL_TEST_SCRIPT": str(SCRIPT),
            "SIMSCTL_EXPECTED": expected,
            "SIMSCTL_ADDRESSES": addresses,
        }
        return subprocess.run(
            [
                "bash",
                "-c",
                (
                    "set -- --help; "
                    'source "$SIMSCTL_TEST_SCRIPT" >/dev/null; '
                    "check_expected_lan_address "
                    '"$SIMSCTL_EXPECTED" "$SIMSCTL_ADDRESSES"'
                ),
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_accepts_expected_ipv4_with_cidr_suffix(self) -> None:
        result = self._run_checker(
            "192.168.10.54",
            "2: ens18    inet 192.168.10.54/24 scope global ens18",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_broadcast_address_without_cidr(self) -> None:
        result = self._run_checker(
            "192.168.10.255",
            "2: ens18    inet 192.168.10.54/24 brd 192.168.10.255 scope global ens18",
        )
        self.assertNotEqual(result.returncode, 0)

    def test_rejects_peer_address_after_interface_address(self) -> None:
        result = self._run_checker(
            "192.168.10.55",
            "2: ppp0    inet 192.168.10.54/24 peer 192.168.10.55/32 scope global ppp0",
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
