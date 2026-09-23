from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

try:
    import fcntl
except ImportError:  # Windows: setup-host.sh does not run there either.
    fcntl = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "deploy" / "compose.yml"
PUBLIC_UTILITY = ROOT / "deploy" / "simsctl"
HOST_UTILITY = ROOT / "deploy" / "setup-host.sh"
UTILITY = HOST_UTILITY
EXAMPLE = ROOT / "deploy" / ".env.example"
SERVICE = ROOT / "deploy" / "systemd" / "sims-backup.service"
TIMER = ROOT / "deploy" / "systemd" / "sims-backup.timer"

pytestmark = pytest.mark.runtime


def _run_script(
    script: Path, deploy: Path, lock: Path, journal: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "SIMSCTL_DEPLOY_DIR": str(deploy),
            "SIMSCTL_LOCK_PATH": str(lock),
            "SIMSCTL_JOURNAL_PATH": str(journal),
            "SIMSCTL_OS_RELEASE_PATH": str(deploy.parent / "os-release"),
        }
    )
    return subprocess.run(
        [str(script), *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def run_ctl(
    deploy: Path, lock: Path, journal: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    return _run_script(PUBLIC_UTILITY, deploy, lock, journal, *args)


def run_host(
    deploy: Path, lock: Path, journal: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    return _run_script(HOST_UTILITY, deploy, lock, journal, *args)


def make_deploy(tmp_path: Path) -> tuple[Path, Path, Path]:
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    (tmp_path / "os-release").write_text("ID=debian\n", encoding="utf-8")
    data = tmp_path / "data"
    backup = tmp_path / "backups"
    passphrase = tmp_path / "backup-passphrase"
    text = EXAMPLE.read_text(encoding="utf-8")
    text = text.replace("SIMS_DATA_DIR=/var/lib/sims", f"SIMS_DATA_DIR={data}")
    text = text.replace("SIMS_BACKUP_DIR=/var/backups/sims", f"SIMS_BACKUP_DIR={backup}")
    text = text.replace(
        "SIMS_BACKUP_PASSPHRASE_FILE=/etc/sims/backup-passphrase",
        f"SIMS_BACKUP_PASSPHRASE_FILE={passphrase}",
    )
    (deploy / ".env.example").write_text(text, encoding="utf-8")
    return deploy, tmp_path / "lock", tmp_path / "journal"


def test_init_is_non_destructive_and_keeps_secrets_private(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    first = run_host(deploy, lock, journal, "init")
    assert first.returncode == 0, first.stderr
    env_file = deploy / ".env"
    passphrase = tmp_path / "backup-passphrase"
    before = (
        hashlib.sha256(env_file.read_bytes()).digest(),
        hashlib.sha256(passphrase.read_bytes()).digest(),
    )
    second = run_host(deploy, lock, journal, "init")
    assert second.returncode == 0, second.stderr
    after = (
        hashlib.sha256(env_file.read_bytes()).digest(),
        hashlib.sha256(passphrase.read_bytes()).digest(),
    )
    assert before == after
    assert env_file.stat().st_mode & 0o077 == 0
    assert passphrase.stat().st_mode & 0o077 == 0
    assert "SIMS_SECRET_KEY=" not in first.stdout
    assert "backup-passphrase" not in first.stdout


def test_parser_rejects_unknown_duplicate_and_shell_values(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    assert run_host(deploy, lock, journal, "init").returncode == 0
    env_file = deploy / ".env"
    original = env_file.read_text(encoding="utf-8")
    for suffix in ("\nSIMS_UNKNOWN=1\n", "\nSIMS_UID=10001\n", "\nSIMS_SECRET_KEY=$(id)\n"):
        env_file.write_text(original + suffix, encoding="utf-8")
        env_file.chmod(0o600)
        result = run_ctl(deploy, lock, journal, "status")
        assert result.returncode != 0
    env_file.write_text(original, encoding="utf-8")
    env_file.chmod(0o644)
    result = run_ctl(deploy, lock, journal, "status")
    assert result.returncode != 0
    assert "mode" in result.stderr


def test_caddy_address_must_be_a_host_in_compose_subnet(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    assert run_host(deploy, lock, journal, "init").returncode == 0
    env_file = deploy / ".env"
    env_file.write_text(
        env_file.read_text(encoding="utf-8").replace(
            "SIMS_CADDY_IP=172.30.0.2", "SIMS_CADDY_IP=0.0.0.0/0"
        ),
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    result = run_host(deploy, lock, journal, "down")
    assert result.returncode != 0
    assert "SIMS_CADDY_IP" in result.stderr


def test_compose_subnet_must_not_overlap_lan(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    assert run_host(deploy, lock, journal, "init").returncode == 0
    env_file = deploy / ".env"
    env_file.write_text(
        env_file.read_text(encoding="utf-8").replace(
            "SIMS_LAN_CIDRS=192.0.2.0/24", "SIMS_LAN_CIDRS=172.30.0.0/24"
        ),
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    result = run_host(deploy, lock, journal, "down")
    assert result.returncode != 0
    assert "overlap" in result.stderr


def test_caddy_address_must_not_use_compose_gateway(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    assert run_host(deploy, lock, journal, "init").returncode == 0
    env_file = deploy / ".env"
    env_file.write_text(
        env_file.read_text(encoding="utf-8").replace(
            "SIMS_CADDY_IP=172.30.0.2", "SIMS_CADDY_IP=172.30.0.1"
        ),
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    result = run_host(deploy, lock, journal, "down")
    assert result.returncode != 0
    assert "gateway" in result.stderr


def test_uid_mismatch_is_rejected_before_host_access(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    assert run_host(deploy, lock, journal, "init").returncode == 0
    env_file = deploy / ".env"
    env_file.write_text(
        env_file.read_text(encoding="utf-8").replace("SIMS_UID=10001", "SIMS_UID=1000"),
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    result = run_ctl(deploy, lock, journal, "status")
    assert result.returncode != 0
    assert "10001" in result.stderr


def test_lock_contention_is_reported(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    # setup-host.sh takes an exclusive flock where the tool exists and only
    # falls back to a .d directory where it does not. Contend for whichever
    # lock this host will actually make the script use.
    if shutil.which("flock") and fcntl is not None:
        with lock.open("w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = run_host(deploy, lock, journal, "init")
    else:
        Path(f"{lock}.d").mkdir()
        result = run_host(deploy, lock, journal, "init")
    assert result.returncode != 0
    assert "another operation" in result.stderr


def test_help_does_not_acquire_lock(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    lock.with_suffix(".d").mkdir()
    result = run_ctl(deploy, lock, journal, "--help")
    assert result.returncode == 0
    assert "Usage:" in result.stdout


def test_production_builds_use_host_network_for_dependency_access() -> None:
    compose = COMPOSE.read_text(encoding="utf-8")
    services = dict(
        re.findall(
            r"(?ms)^  ([A-Za-z0-9_-]+):\n(.*?)(?=^  [A-Za-z0-9_-]+:|\Z)",
            compose,
        )
    )
    for service in ("caddy", "legacy-mdns", "frontend", "backend", "migrate", "backup"):
        assert "    build:\n      network: host" in services[service]
    for service in ("caddy", "frontend", "backend", "migrate", "backup"):
        assert "    network_mode: host" not in services[service]
    assert "    network_mode: none" in services["migrate"]
    assert "    network_mode: host" in services["legacy-mdns"]


def test_operator_never_removes_volumes_and_timer_calls_backup() -> None:
    utility = UTILITY.read_text(encoding="utf-8")
    assert "compose down --remove-orphans" in utility
    assert "--volumes" not in utility
    assert "/opt/sims/deploy/simsctl backup" in SERVICE.read_text(encoding="utf-8")
    assert "Unit=sims-backup.service" in TIMER.read_text(encoding="utf-8")


def test_public_rejects_host_setup_command(tmp_path: Path) -> None:
    deploy, lock, journal = make_deploy(tmp_path)
    result = run_ctl(deploy, lock, journal, "init")
    assert result.returncode != 0
    assert "unknown command" in result.stderr


def test_safety_guards_cover_paths_limits_sidecars_and_staging_mount() -> None:
    utility = UTILITY.read_text(encoding="utf-8")
    assert "validate_safe_path" in utility
    assert 'Path("/var")' in utility
    assert "fuse*" in utility
    assert "keep_backend_stopped=${1:-0}" in utility
    assert '"$keep_backend_stopped" != 1' in utility
    assert "SIMS_MAX_SOURCE_BYTES" in utility
    assert "database has an unsafe SQLite sidecar" in utility
    assert "prune_runs" in utility
    assert "compose_backend_image" in utility
    assert "update_failed" in utility
    assert "-verify_return_error" in utility
    assert "timeout 15s openssl s_client" in utility
    assert "rollback_pending" in utility
    assert "pending candidate database is unsafe" in utility
    assert "staging is None or not staging.exists()" in utility
    assert 'phase in {"staged", "promoted"}' in utility
    assert "shutil.copyfile(rollback, database)" not in utility
    assert "atomic_service_copy(rollback, database)" in utility
    assert "tempfile.mkstemp" in utility
    assert "timeout 10s avahi-resolve-host-name" in utility
    assert (
        'IFS="|" read -r restart backend_image' in utility
        or "IFS='|' read -r restart backend_image" in utility
    )
    assert "os.chown(temporary, 10001, 10001)" in utility
    assert "clear_rollback_snapshot" in utility
    assert '[[ -z "$persistent_backup" ]] || rm -f -- "$persistent_backup"' in utility
    assert "check_data_limits" in utility
    assert "cleanup_copy_temps" in utility
    assert "sqlite3.connect(path, uri=False, timeout=2)" in utility
    assert "snapshot_backup_tree" in utility and "clean_failed_backup_tree" in utility
    assert 'mktemp "${destination}.tmp.XXXXXX"' in utility
    assert "cannot bootstrap ingress while Caddy is active" in utility
    assert "Caddy certificate readiness failed and Caddy could not be stopped" in utility
    assert "mdns_start" in utility and "check_network_and_limits" in utility
    assert "listener is not owned by a healthy SIMS" in utility
    assert "required SIMS listeners are missing" in utility
    assert "docker-proxy" in utility and "expected SIMS Caddy endpoint" in utility
    assert "caddy_endpoint" in utility and 'caddy_endpoint" = 0.0.0.0:443' in utility
    assert "invalid operation journal phase" in utility
    assert "firewall_abort" in utility
    assert "input_chain=SIMSCTL-INPUT" in utility
    assert "-j DROP" in utility
    assert "iptables-save" in utility and "iptables-restore" in utility
    assert "current database sidecar exists without database" in utility


def test_logs_firewall_and_redaction_are_bounded_and_allow_listed() -> None:
    utility = UTILITY.read_text(encoding="utf-8")
    assert "unknown or unsafe log service" in utility
    assert "number < 200" in utility
    assert "IFS=\\, read -r -a cidrs" not in utility
    assert "IFS=','" in utility
    assert "SIMS_ADMIN_CIDR must be a restricted IPv4 network" in utility
    assert "%3a" in utility and "%3d" in utility
    assert "password" in utility and "session" in utility
