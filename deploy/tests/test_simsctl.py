from __future__ import annotations

import os
import subprocess
import tempfile
import time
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
        for command in (
            "update",
            "backup",
            "restore",
            "status",
            "logs",
            "tour-eoi-sync [--force]",
        ):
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
        self, fail_step: str = "", fail_output: str = "", fail_stdout: str = ""
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls.log"
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT),
                "SIMSCTL_CALL_LOG": str(call_log),
                "FAIL_STEP": fail_step,
                "FAIL_OUTPUT": fail_output,
                "FAIL_STDOUT": fail_stdout,
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\n' "$*" >> "$SIMSCTL_CALL_LOG"; }
step_ok() {
    [[ "$FAIL_STEP" != "$1" ]] && return 0
    printf "%s" "$FAIL_STDOUT"
    printf "%s" "$FAIL_OUTPUT" >&2
    return 1
}
load_config() {
    record load_config
    SIMS_HOST_OS_NAME='Rocky Linux'
    SIMS_CANONICAL_HOST='example.test'
    SIMS_SECRET_KEY='test-secret-not-for-output'
    step_ok load_config
}
prepare_paths() { record prepare_paths; step_ok prepare_paths; }
check_filesystem() {
    record check_filesystem
    step_ok check_filesystem
}
check_free_space() { record check_free_space; step_ok check_free_space; }
check_data_limits() { record check_data_limits; step_ok check_data_limits; }
compose() {
    record "compose $*"
    case "$*" in
        "config --quiet") step_ok config ;;
        "stop backend") step_ok stop_backend ;;
        "--profile maintenance run --rm migrate") step_ok migrate ;;
        "up -d --wait") step_ok startup ;;
        *) return 0 ;;
    esac
}
build_images() {
    record build_images
    printf "build progress on stdout\n"
    printf "build progress on stderr\n" >&2
    step_ok build_images
}
backup() { record "backup $*"; step_ok backup; }
wait_backend_healthy() {
    record wait_backend_healthy
    step_ok health
}
write_journal_state() {
    record "write_journal_state $*"
    step_ok journal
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
        self.assertEqual(result.stderr, "")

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
        self.assertNotIn("Reason:", result.stderr)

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

    def test_update_failure_shows_the_failed_step_reason(self) -> None:
        result, _ = self._run_update(
            "check_filesystem", "Error: /srv/sims/data is not writable\n"
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr.splitlines(),
            [
                "Error: Update failed during Stage 1 of 6: host or data checks failed.",
                "Reason:",
                "  Error: /srv/sims/data is not writable",
                "Completed stages: none.",
                "Next action: Check the host and data configuration, "
                "then run update again.",
            ],
        )

    def test_update_failure_reason_shows_the_last_20_lines(self) -> None:
        output = "".join(f"build line {number}\n" for number in range(1, 26))

        result, _ = self._run_update("build_images", output)

        lines = result.stderr.splitlines()
        reason = lines[lines.index("Reason:") + 1 : lines.index("Completed stages: 1.")]
        self.assertEqual(
            reason, [f"  build line {number}" for number in range(6, 26)]
        )

    def test_update_config_failure_shows_the_reason(self) -> None:
        result, calls = self._run_update(
            "load_config",
            "Error: invalid SIMS_LOG_LEVEL: use DEBUG, INFO, WARNING or ERROR\n",
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, ["load_config"])
        self.assertEqual(
            result.stderr.splitlines(),
            [
                "Error: Update failed during Stage 1 of 6: host or data checks failed.",
                "Reason:",
                "  Error: invalid SIMS_LOG_LEVEL: use DEBUG, INFO, WARNING or ERROR",
                "Completed stages: none.",
                "Next action: Check the host and data configuration, "
                "then run update again.",
            ],
        )

    def test_contained_update_failure_shows_the_reason(self) -> None:
        result, _ = self._run_update(
            "migrate",
            "alembic: Can't locate revision identified by '0999'\n",
            "INFO  [alembic.runtime.migration] Running upgrade 0997 -> 0998\n",
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr.splitlines(),
            [
                "Error: Update failed during Stage 4 of 6: database migration failed. "
                "Services are contained.",
                "Reason:",
                "  INFO  [alembic.runtime.migration] Running upgrade 0997 -> 0998",
                "  alembic: Can't locate revision identified by '0999'",
                "Completed stages: 1, 2 and 3.",
                "Next action: Check database migration prerequisites, "
                "then run update again.",
            ],
        )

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
export SIMS_TOUR_EOI_API_KEY=preloaded-key
load_config() {
    SIMS_APP_REVISION='release declare -- keep'
    SIMS_SECRET_KEY='loaded-secret'
    SIMS_CLOUDFLARE_API_TOKEN='loaded-token'
    SIMS_TOUR_EOI_API_KEY='loaded-key'
}
update_load_config
assert_no_secrets() {
    [[ -z "${SIMS_SECRET_KEY+x}" ]]
    [[ -z "${SIMS_CLOUDFLARE_API_TOKEN+x}" ]]
    [[ -z "${SIMS_TOUR_EOI_API_KEY+x}" ]]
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
            self.assertEqual(result.stderr, "")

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
            "image=simsctl-backend-recovery:"
            "8ad65cb68d7f10788d294f4dbc3093d333fbc42ae36fa04ddda5d36d7e732a3c"
            " args=up -d --force-recreate backend\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class SimsctlTourEoiSyncTests(unittest.TestCase):
    @staticmethod
    def _run(
        *arguments: str, running: str = "caddy legacy-mdns frontend backend", exec_status: int = 0
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls.log"
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT),
                "SIMSCTL_CALL_LOG": str(call_log),
                "RUNNING_SERVICES": running,
                "EXEC_STATUS": str(exec_status),
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
record() { printf '%s\n' "$*" >> "$SIMSCTL_CALL_LOG"; }
acquire_lock() { record acquire_lock "$@"; }
load_config() { record load_config; }
compose() {
    record "compose $*"
    case "$*" in
        "ps --status running --services") printf '%s\n' $RUNNING_SERVICES ;;
        "exec -T backend "*)
            printf 'Tour EOI sync output\n'
            return "$EXEC_STATUS"
            ;;
    esac
}
simsctl_main "$@"
""",
                    "simsctl-test",
                    *arguments,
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

    def test_scheduled_sync_runs_cli_in_running_backend(self) -> None:
        result, calls = self._run("tour-eoi-sync")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            calls,
            [
                "acquire_lock skip",
                "load_config",
                "compose ps --status running --services",
                "compose exec -T backend python -m app.cli tour-eoi-sync",
            ],
        )
        self.assertEqual(result.stdout, "Tour EOI sync output\n")
        self.assertEqual(result.stderr, "")

    def test_forced_sync_passes_force_to_cli(self) -> None:
        result, calls = self._run("tour-eoi-sync", "--force")

        self.assertEqual(result.returncode, 0, result.stderr)
        # An operator's forced run takes the lock normally and fails if busy.
        self.assertEqual(calls[0], "acquire_lock")
        self.assertEqual(
            calls[-1],
            "compose exec -T backend python -m app.cli tour-eoi-sync --force",
        )

    def test_scheduled_sync_skips_when_backend_is_not_running(self) -> None:
        result, calls = self._run("tour-eoi-sync", running="caddy frontend")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "Tour EOI sync skipped: the backend service is not running.\n",
        )
        self.assertFalse(any(call.startswith("compose exec") for call in calls))

    def test_forced_sync_fails_when_backend_is_not_running(self) -> None:
        result, calls = self._run("tour-eoi-sync", "--force", running="")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr,
            "Error: tour EOI sync requires the backend service to be running\n",
        )
        self.assertFalse(any(call.startswith("compose exec") for call in calls))

    def test_cli_failure_is_reported_once(self) -> None:
        result, _ = self._run("tour-eoi-sync", exec_status=3)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "Error: tour EOI sync failed\n")

    def test_sync_rejects_unknown_arguments(self) -> None:
        for arguments in (("tour-eoi-sync", "--now"), ("tour-eoi-sync", "--force", "x")):
            with self.subTest(arguments=arguments):
                result, calls = self._run(*arguments)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(
                    result.stderr,
                    "Error: use tour-eoi-sync or tour-eoi-sync --force\n",
                )
                self.assertEqual(calls, ["acquire_lock"])


class SimsctlOperatorLockTests(unittest.TestCase):
    """Exercise the real operator lock while a second process holds it."""

    LOCK_BUSY = "Error: another operation is running\n"
    SUBJECT = r"""
source "$SIMSCTL_TEST_SCRIPT"
load_config() { :; }
compose() {
    case "$*" in
        "ps --status running --services") printf 'backend\n' ;;
        *) printf 'compose %s\n' "$*" ;;
    esac
}
backup() { printf 'backup ran\n'; }
simsctl_main "$@"
"""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # The path guard rejects symlinked components such as macOS /var.
        root = Path(directory.name).resolve()
        # No .env in the deploy directory, so taking the lock loads no config.
        self.environment = os.environ | {
            "SIMSCTL_TEST_SCRIPT": str(PUBLIC_SCRIPT),
            "SIMSCTL_DEPLOY_DIR": str(root),
            "SIMSCTL_LOCK_PATH": str(root / "lock" / "simsctl.lock"),
            "SIMSCTL_JOURNAL_PATH": str(root / "journal" / "operation.json"),
        }
        self.environment.pop("SIMSCTL_LOCK_WAIT", None)

    def _hold_lock(self) -> subprocess.Popen[str]:
        # The holder keeps the lock until its stdin closes, then exits
        # normally so either lock mechanism (flock or lock directory) releases.
        holder = subprocess.Popen(
            [
                "bash",
                "-c",
                (
                    'source "$SIMSCTL_TEST_SCRIPT"; acquire_lock; '
                    "printf 'locked\\n'; read -r _ || true"
                ),
            ],
            env=self.environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self._release, holder)
        assert holder.stdout is not None
        if holder.stdout.readline() != "locked\n":
            holder.kill()
            _, error = holder.communicate(timeout=10)
            self.fail(f"lock holder did not take the lock: {error}")
        return holder

    @staticmethod
    def _release(holder: subprocess.Popen[str]) -> None:
        if holder.returncode is None:
            holder.communicate(timeout=10)

    @staticmethod
    def _stop(process: subprocess.Popen[str]) -> None:
        if process.returncode is None:
            process.kill()
            process.communicate(timeout=10)

    def _subject(
        self, *arguments: str, lock_wait: str | None = None
    ) -> subprocess.Popen[str]:
        environment = dict(self.environment)
        if lock_wait is not None:
            environment["SIMSCTL_LOCK_WAIT"] = lock_wait
        return subprocess.Popen(
            ["bash", "-c", self.SUBJECT, "simsctl-test", *arguments],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def _run(
        self, *arguments: str, lock_wait: str | None = None
    ) -> tuple[int, str, str]:
        subject = self._subject(*arguments, lock_wait=lock_wait)
        stdout, stderr = subject.communicate(timeout=30)
        return subject.returncode, stdout, stderr

    def test_scheduled_sync_skips_while_another_operation_holds_the_lock(
        self,
    ) -> None:
        holder = self._hold_lock()

        code, stdout, stderr = self._run("tour-eoi-sync")

        self.assertEqual(code, 0, stderr)
        self.assertEqual(
            stdout, "Tour EOI sync skipped: another simsctl operation is running.\n"
        )
        self.assertEqual(stderr, "")

        # Standing down must leave the holder's lock in place.
        code, _, stderr = self._run("backup")
        self.assertNotEqual(code, 0)
        self.assertEqual(stderr, self.LOCK_BUSY)

        self._release(holder)
        code, stdout, stderr = self._run("tour-eoi-sync")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(
            stdout, "compose exec -T backend python -m app.cli tour-eoi-sync\n"
        )

    def test_forced_sync_fails_while_another_operation_holds_the_lock(self) -> None:
        self._hold_lock()

        code, stdout, stderr = self._run("tour-eoi-sync", "--force")

        self.assertNotEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, self.LOCK_BUSY)

    def test_other_commands_fail_fast_by_default(self) -> None:
        self._hold_lock()
        for lock_wait in (None, "0"):
            with self.subTest(lock_wait=lock_wait):
                code, stdout, stderr = self._run("backup", lock_wait=lock_wait)

                self.assertNotEqual(code, 0)
                self.assertEqual(stdout, "")
                self.assertEqual(stderr, self.LOCK_BUSY)

    def test_lock_wait_runs_command_once_a_short_operation_finishes(self) -> None:
        holder = self._hold_lock()
        subject = self._subject("backup", lock_wait="20")
        self.addCleanup(self._stop, subject)

        time.sleep(1.5)
        self.assertIsNone(subject.poll(), "backup did not wait for the lock")
        self._release(holder)
        stdout, stderr = subject.communicate(timeout=30)

        self.assertEqual(subject.returncode, 0, stderr)
        self.assertEqual(stdout, "backup ran\n")
        self.assertEqual(stderr, "")

    def test_lock_wait_is_bounded(self) -> None:
        self._hold_lock()

        started = time.monotonic()
        code, stdout, stderr = self._run("backup", lock_wait="1")

        self.assertGreaterEqual(time.monotonic() - started, 0.9)
        self.assertNotEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, self.LOCK_BUSY)

    def test_lock_wait_rejects_invalid_values(self) -> None:
        for lock_wait in ("soon", "-1", "1.5", "010", "100000"):
            with self.subTest(lock_wait=lock_wait):
                code, stdout, stderr = self._run("backup", lock_wait=lock_wait)

                self.assertNotEqual(code, 0)
                self.assertEqual(stdout, "")
                self.assertEqual(
                    stderr,
                    "Error: SIMSCTL_LOCK_WAIT must be whole seconds from 0 to 99999\n",
                )


class SimsctlTourEoiHostTests(unittest.TestCase):
    def test_example_environment_keys_are_accepted(self) -> None:
        result = self._load_example_config()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "|false|180|melbourne|MEL|UTC|INFO|")

    def test_log_level_typo_stops_before_update(self) -> None:
        result = self._load_example_config("SIMS_LOG_LEVEL=verbose")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid SIMS_LOG_LEVEL: use DEBUG, INFO, WARNING or ERROR", result.stderr)

    @staticmethod
    def _load_example_config(
        log_level_line: str = "SIMS_LOG_LEVEL=INFO",
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            example = (PUBLIC_SCRIPT.parent / ".env.example").read_text(
                encoding="utf-8"
            )
            env_file = root / ".env"
            env_file.write_text(
                example.replace(
                    "SIMS_SECRET_KEY=replace-me", "SIMS_SECRET_KEY=" + "a" * 64
                ).replace("SIMS_LOG_LEVEL=INFO", log_level_line),
                encoding="utf-8",
            )
            env_file.chmod(0o600)
            os_release = root / "os-release"
            os_release.write_text("ID=debian\n", encoding="utf-8")
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT),
                "SIMSCTL_DEPLOY_DIR": str(root),
                "SIMSCTL_OS_RELEASE_PATH": str(os_release),
            }
            return subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
load_config
printf '%s|' "$SIMS_TOUR_EOI_API_URL" "$SIMS_TOUR_EOI_SYNC_ENABLED" \
    "$SIMS_TOUR_EOI_INTERVAL_MINUTES" "$SIMS_TOUR_EOI_LOCATION" \
    "$SIMS_TOUR_EOI_CENTRE_CODE" "$SIMS_TZ" "$SIMS_LOG_LEVEL"
""",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

    @staticmethod
    def _firewall_calls(tour_eoi_url: str, egress_policy: str = "") -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            call_log = Path(directory) / "calls.log"
            environment = os.environ | {
                "SIMSCTL_TEST_SCRIPT": str(HOST_SETUP_SCRIPT),
                "SIMSCTL_CALL_LOG": str(call_log),
                "TOUR_EOI_URL": tour_eoi_url,
                "SIMS_ALLOW_TOUR_EOI_EGRESS": egress_policy,
            }
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    r"""
source "$SIMSCTL_TEST_SCRIPT"
load_config() {
    SIMS_LAN_CIDRS=192.0.2.0/24
    SIMS_ADMIN_CIDR=192.0.2.0/28
    SIMS_LAN_INTERFACE=eno1
    SIMS_CADDY_IP=172.30.0.2
    SIMS_BACKEND_IP=172.30.0.3
    SIMS_TOUR_EOI_API_URL=$TOUR_EOI_URL
}
prepare_paths() { :; }
validate_cidrs() { :; }
check_network_and_limits() { :; }
iptables() {
    printf 'iptables %s\n' "$*" >> "$SIMSCTL_CALL_LOG"
    [[ "$1" != -L ]]
}
iptables-save() { :; }
iptables-restore() { :; }
netfilter-persistent() { :; }
firewall_install
""",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            assert result.returncode == 0, result.stderr
            return [
                line.replace(f"-NEW-{line.split('-NEW-', 1)[1].split()[0]}", "-NEW")
                if "-NEW-" in line
                else line
                for line in call_log.read_text(encoding="utf-8").splitlines()
            ]

    def test_firewall_permits_backend_https_egress_only_when_configured(self) -> None:
        egress = "iptables -A SIMSCTL-WEB-NEW -p tcp -s 172.30.0.3 --dport 443 -j ACCEPT"
        drop = "iptables -A SIMSCTL-WEB-NEW -p tcp -m multiport --dports 80,443 -j DROP"

        configured = self._firewall_calls("https://tour-eoi.example.test")
        self.assertIn(egress, configured)
        self.assertLess(configured.index(egress), configured.index(drop))

        unconfigured = self._firewall_calls("")
        self.assertIn(drop, unconfigured)
        self.assertFalse(any("172.30.0.3" in call for call in unconfigured))
        self.assertIn(egress, self._firewall_calls("", "true"))
        self.assertNotIn(egress, self._firewall_calls("https://tour-eoi.example.test", "false"))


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
