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
        self.assertIn("Error: unknown command", result.stderr)
        self.assertNotIn("simsctl:", result.stderr)

    def test_public_wrapper_has_no_release_schema_configuration(self) -> None:
        source = PUBLIC_SCRIPT.read_text(encoding="utf-8")

        self.assertNotIn("TARGET_REVISION", source)
        self.assertNotIn("SIMS_SCHEMA_REVISION", source)

    def test_public_unknown_command_has_plain_error(self) -> None:
        result = subprocess.run(
            ["bash", str(PUBLIC_SCRIPT), "unsupported"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "Error: unknown command: unsupported\n")

    def test_public_lock_failure_has_plain_error(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                'source "$SIMSCTL_TEST_SCRIPT"; acquire_lock() { return 1; }; simsctl_main status',
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Error: operation failed (exit 1)", result.stderr)
        self.assertNotIn("simsctl:", result.stderr)

    def _run_update(
        self, fail_step: str = ""
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls.log"
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT),
                "SIMSCTL_CALL_LOG": str(call_log),
                "FAIL_STEP": fail_step,
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\n' "$*" >> "$SIMSCTL_CALL_LOG"; }
load_config() {
    record load_config
    SIMS_HOST_OS_NAME='Rocky Linux'
    SIMS_CANONICAL_HOST='example.test'
    SIMS_SECRET_KEY='test-secret-not-for-output'
    [[ "$FAIL_STEP" != load_config ]]
}
prepare_paths() { record prepare_paths; [[ "$FAIL_STEP" != prepare_paths ]]; }
check_filesystem() {
    record check_filesystem
    [[ "$FAIL_STEP" != check_filesystem ]]
}
check_free_space() { record check_free_space; [[ "$FAIL_STEP" != check_free_space ]]; }
check_data_limits() { record check_data_limits; [[ "$FAIL_STEP" != check_data_limits ]]; }
compose() {
    record "compose $*"
    case "$*" in
        "config --quiet") [[ "$FAIL_STEP" != config ]] ;;
        "stop backend") [[ "$FAIL_STEP" != stop_backend ]] ;;
        "--profile maintenance run --rm migrate") [[ "$FAIL_STEP" != migrate ]] ;;
        "up -d --wait") [[ "$FAIL_STEP" != startup ]] ;;
        *) return 0 ;;
    esac
}
build_images() { record build_images; [[ "$FAIL_STEP" != build_images ]]; }
backup() { record "backup $*"; [[ "$FAIL_STEP" != backup ]]; }
wait_backend_healthy() {
    record wait_backend_healthy
    [[ "$FAIL_STEP" != health ]]
}
write_journal_state() {
    record "write_journal_state $*"
    [[ "$FAIL_STEP" != journal ]]
}
update_stack
""",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            calls = (
                call_log.read_text(encoding="utf-8").splitlines()
                if call_log.exists()
                else []
            )
            return result, calls

    def test_update_runs_backup_migration_and_health_in_order(self) -> None:
        result, calls = self._run_update()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            calls,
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
            ],
        )
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "Stage 1 of 6: Checking host and data.",
                "Stage 2 of 6: Building application images.",
                "Stage 3 of 6: Creating encrypted backup.",
                "Stage 4 of 6: Applying database migration.",
                "Stage 5 of 6: Starting application services.",
                "Stage 6 of 6: Checking application health.",
                "Summary",
                "Update complete.",
                "Host: Rocky Linux",
                "Images built.",
                "Encrypted backup created.",
                "Database migration applied.",
                "Application services are healthy.",
                "URL: https://example.test",
                "Next steps",
                "Verify the canonical URL from a LAN client.",
                "Verify the legacy host name from a LAN client.",
                "Keep the backup passphrase in the approved secret store.",
            ],
        )
        self.assertNotIn("compose", result.stdout.lower())
        self.assertNotIn("alembic", result.stdout.lower())
        self.assertNotIn("test-secret-not-for-output", result.stdout)

    def test_update_stops_after_host_check_failure(self) -> None:
        result, calls = self._run_update("check_filesystem")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            calls,
            ["load_config", "prepare_paths", "check_filesystem"],
        )
        self.assertIn(
            "Error: Update failed during Stage 1 of 6: host or data checks failed.",
            result.stderr,
        )
        self.assertIn("Completed stages: none.", result.stderr)
        self.assertIn(
            "Next action: Check the host and data configuration", result.stderr
        )
        self.assertNotIn("build_images", calls)

    def test_update_stops_after_backup_failure(self) -> None:
        result, calls = self._run_update("backup")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            calls,
            [
                "load_config",
                "prepare_paths",
                "check_filesystem",
                "check_free_space",
                "check_data_limits",
                "compose config --quiet",
                "build_images",
                "backup 1",
            ],
        )
        self.assertIn(
            "Error: Update failed during Stage 3 of 6: encrypted backup failed.",
            result.stderr,
        )
        self.assertIn("Completed stages: 1 and 2.", result.stderr)
        self.assertIn("Next action: Check backup storage", result.stderr)
        self.assertNotIn("compose up -d --wait", calls)

    def test_update_stops_after_migration_failure(self) -> None:
        result, calls = self._run_update("migrate")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            calls,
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
        self.assertIn(
            "Error: Update failed during Stage 4 of 6: database migration failed. "
            "Services are contained.",
            result.stderr,
        )
        self.assertIn("Completed stages: 1, 2 and 3.", result.stderr)
        self.assertIn(
            "Next action: Check database migration prerequisites", result.stderr
        )
        self.assertNotIn("compose up -d --wait", calls)
        self.assertNotIn("simsctl:", result.stderr)

    def test_update_contains_stack_after_startup_failure(self) -> None:
        result, calls = self._run_update("startup")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            calls,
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
        self.assertIn(
            "Error: Update failed during Stage 5 of 6: application services did not start. "
            "Services are contained.",
            result.stderr,
        )
        self.assertIn("Completed stages: 1, 2, 3 and 4.", result.stderr)
        self.assertIn("Next action: Check application service startup", result.stderr)
        self.assertNotIn("simsctl:", result.stderr)

    def test_update_load_config_does_not_export_secrets_to_helpers(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                r"""
source "$SIMSCTL_TEST_SCRIPT"
export SIMS_SECRET_KEY=preloaded-secret
export SIMS_CLOUDFLARE_API_TOKEN=preloaded-token
load_config() {
    SIMS_APP_REVISION='release declare -- keep'
    SIMS_SECRET_KEY='loaded-secret'
    SIMS_CLOUDFLARE_API_TOKEN='loaded-token'
}
update_load_config
assert_no_secrets() {
    [[ -z "${SIMS_SECRET_KEY+x}" ]]
    [[ -z "${SIMS_CLOUDFLARE_API_TOKEN+x}" ]]
}
update_command assert_no_secrets
printf '%s\n' "$SIMS_APP_REVISION"
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "release declare -- keep\n")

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
printf '{\"phase\":\"update_failed\"}\n' > \"$SIMSCTL_JOURNAL_PATH\"
source \"$SIMSCTL_TEST_SCRIPT\"
record() { printf '%s\\n' \"$*\"; }
load_config() { record load_config; }
compose() { record \"compose $*\"; }
write_journal_state() { record \"write_journal_state $*\"; }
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

    def test_backup_staging_check_uses_actual_payload_size(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            (data / "current" / "media").mkdir(parents=True)
            (data / "retained-migration-evidence").mkdir(parents=True)
            (data / "current" / "database.sqlite").write_bytes(b"db")
            (data / "current" / "media" / "photo.bin").write_bytes(b"media")
            backups = root / "backups"
            backups.mkdir()
            (backups / "existing.zip").write_bytes(b"backup")
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT),
                "SIMS_STAGING_ROOT": str(root),
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
SIMS_DATA_DIR="$SIMS_STAGING_ROOT/data"
SIMS_BACKUP_DIR="$SIMS_STAGING_ROOT/backups"
SIMS_SECRET_KEY=$(printf 's%.0s' {1..32})
SIMS_BACKEND_IMAGE='sims-backend:production'
SIMS_MAX_BACKUP_BYTES=10000
SIMS_MIN_FREE_BYTES=100
df() {
    printf '%s\n' \
        'Filesystem 1024-blocks Used Available Capacity Mounted on' \
        '/dev/test 1000 968 32 50% /'
}
check_backup_staging_space
""",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)

    def test_recovery_falls_back_to_configured_image_name(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                r"""
source "$SIMSCTL_TEST_SCRIPT"
SIMS_BACKEND_IMAGE='sims-backend:production'
docker() {
    if [[ "$1" = image && "$2" = inspect ]]; then
        return 1
    fi
}
compose() {
    printf 'image=%s args=%s\n' "$COMPOSE_BACKEND_IMAGE_OVERRIDE" "$*"
}
compose_backend_image \
    'sha256:8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c' \
    up -d --force-recreate backend
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(
            result.stdout,
            "image=sims-backend:production args=up -d --force-recreate backend\n",
        )
        self.assertIn("previous backend image is unavailable", result.stderr)

    def test_recovery_tags_available_digest_before_compose(self) -> None:
        environment = os.environ | {"SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT)}
        result = subprocess.run(
            [
                "bash",
                "-c",
                r"""
source "$SIMSCTL_TEST_SCRIPT"
SIMS_BACKEND_IMAGE='sims-backend:production'
docker() {
    if [[ "$1" = image && "$2" = inspect ]]; then
        case "$*" in
            *sha256:8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c*)
                return 0
                ;;
            *sims-backend:production*)
                printf 'sha256:current\n'
                return 0
                ;;
            *simsctl-backend-recovery:8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c*)
                return 1
                ;;
        esac
    elif [[ "$1" = image && "$2" = tag ]]; then
        return 0
    elif [[ "$1" = image && "$2" = rm ]]; then
        return 0
    fi
    return 1
}
compose() {
    printf 'image=%s args=%s\n' "$COMPOSE_BACKEND_IMAGE_OVERRIDE" "$*"
}
compose_backend_image \
    'sha256:8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c' \
    up -d --force-recreate backend
""",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(
            result.stdout,
            "image=simsctl-backend-recovery:8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c args=up -d --force-recreate backend\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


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
