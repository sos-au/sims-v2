#!/bin/bash
set -Eeuo pipefail

# Host-side operator boundary. Data validation stays in Python and all application
# work is delegated to the production Compose project.

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd -- "$SCRIPT_DIR/.." && pwd -P)
DEPLOY_DIR=${SIMSCTL_DEPLOY_DIR:-$SCRIPT_DIR}
ENV_FILE="$DEPLOY_DIR/.env"
LOCK_PATH=${SIMSCTL_LOCK_PATH:-/run/lock/simsctl.lock}
JOURNAL_PATH=${SIMSCTL_JOURNAL_PATH:-/var/lib/simsctl/operation.json}
SERVICE_UID=10001
SERVICE_GID=10001
LOCK_FD=9
LOCK_DIR=""

error_trap() {
    local code=$?
    printf 'simsctl: failed at line %s (exit %s)\n' "${BASH_LINENO[0]:-unknown}" "$code" >&2
    exit "$code"
}
trap error_trap ERR

fail() { printf 'simsctl: %s\n' "$*" >&2; return 1; }

usage() {
    cat <<'EOF'
Usage: deploy/setup-host.sh <command>

Host-only commands:
  init
  doctor
  build
  deploy --database PATH
  ingress bootstrap <staging|production>
  mdns start
  firewall install
  down

Runtime commands:
  backup [verify ARCHIVE]
  restore ARCHIVE
  status
  logs [service]
EOF
}

stat_mode() {
    if stat -c '%a' "$1" >/dev/null 2>&1; then stat -c '%a' "$1"; else stat -f '%Lp' "$1"; fi
}
stat_uid() {
    if stat -c '%u' "$1" >/dev/null 2>&1; then stat -c '%u' "$1"; else stat -f '%u' "$1"; fi
}
stat_gid() {
    if stat -c '%g' "$1" >/dev/null 2>&1; then stat -c '%g' "$1"; else stat -f '%g' "$1"; fi
}
stat_dev() {
    if stat -c '%d' "$1" >/dev/null 2>&1; then stat -c '%d' "$1"; else stat -f '%d' "$1"; fi
}

fsync_path() {
    python3 - "$1" <<'PY'
import os, sys
from pathlib import Path
path = Path(sys.argv[1])
with path.open("rb") as stream:
    os.fsync(stream.fileno())
fd = os.open(path.parent, os.O_RDONLY)
try:
    os.fsync(fd)
finally:
    os.close(fd)
PY
}
fsync_directory() {
    python3 - "$1" <<'PY'
import os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
try: os.fsync(fd)
finally: os.close(fd)
PY
}


cleanup_backup_staging() {
    python3 - "$SIMS_BACKUP_DIR" "$SIMS_DATA_DIR" <<'PY'
import shutil
import sys
from pathlib import Path
root = Path(sys.argv[1])
data = Path(sys.argv[2])
if root.is_symlink() or (root.exists() and not root.is_dir()):
    raise SystemExit("backup directory is unsafe")
if not root.exists():
    raise SystemExit(0)
temporary_root = root / ".tmp"
if temporary_root.is_symlink() or (temporary_root.exists() and not temporary_root.is_dir()):
    raise SystemExit("backup temporary directory is unsafe")
def remove_safe(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        raise SystemExit("temporary staging entry is unsafe")
    for child in path.rglob("*"):
        if child.is_symlink() or (not child.is_file() and not child.is_dir()):
            raise SystemExit("temporary staging entry is unsafe")
    shutil.rmtree(path)
if temporary_root.exists():
    entries = list(temporary_root.iterdir())
    if len(entries) > 1024:
        raise SystemExit("backup temporary directory is too large")
    for path in entries:
        if not path.name.startswith(("sims-server-", ".sims-server-")):
            raise SystemExit("backup temporary entry is unsafe")
        remove_safe(path)
archives = list(root.glob(".sims-backup-*.zip.*.tmp"))
if len(archives) > 1024:
    raise SystemExit("backup temporary files are too many")
for path in archives:
    if path.is_symlink() or not path.is_file():
        raise SystemExit("backup temporary file is unsafe")
    path.unlink()
for directory, pattern in ((data, ".restore-env.*"), (data / "rollback", ".restore-state.*")):
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise SystemExit("restore staging parent is unsafe")
    if directory.exists():
        entries = list(directory.glob(pattern))
        if len(entries) > 1024:
            raise SystemExit("restore staging directory is too large")
        for path in entries:
            remove_safe(path)
PY
}
remove_database_sidecars() {
    local database=$1 suffix sidecar
    for suffix in -wal -shm -journal; do
        sidecar="${database}${suffix}"
        if [[ -e "$sidecar" || -L "$sidecar" ]]; then
            [[ -f "$sidecar" && ! -L "$sidecar" ]] || fail "current database sidecar is unsafe"
            rm -f -- "$sidecar"
        fi
    done
    fsync_path "$database"
}
validate_database_sidecars() {
    local database=$1 suffix sidecar
    for suffix in -wal -shm -journal; do
        sidecar="${database}${suffix}"
        if [[ -e "$sidecar" || -L "$sidecar" ]]; then
            [[ -f "$sidecar" && ! -L "$sidecar" ]] || fail "current database sidecar is unsafe"
        fi
    done
}

# Journal updates use a temporary file, fsync and an fsynced parent directory.
write_journal_state() {
    local phase=$1
    local database=${2:-}
    local previous=${3:-}
    local backend_running=${4:-0}
    local backend_image=${5:-}
    local staging=${6:-}
    local environment=${7:-}
    local had_current=${8:-0}
    local had_media=${9:-1}
    local had_evidence=${10:-1}
    python3 - "$JOURNAL_PATH" "$phase" "$database" "$previous" "$backend_running" "$backend_image" "$staging" "$environment" "$had_current" "$had_media" "$had_evidence" <<'PY'
import json, os, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path
journal = Path(sys.argv[1])
phase, database, previous, backend_running, backend_image, staging, environment, had_current, had_media, had_evidence = sys.argv[2:]
journal.parent.mkdir(parents=True, exist_ok=True)
payload = {
    "schema": 1,
    "phase": phase,
    "database": database,
    "previous": previous,
    "staging": staging,
    "backend_running": backend_running == "1",
    "backend_image": backend_image,
    "environment": environment,
    "updated_at": datetime.now(timezone.utc).isoformat(),
    "had_current": had_current == "1",
    "had_media": had_media == "1",
    "had_evidence": had_evidence == "1",
}
fd, name = tempfile.mkstemp(prefix=f".{journal.name}.", dir=journal.parent)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(name, journal)
    parent_fd = os.open(journal.parent, os.O_RDONLY)
    try: os.fsync(parent_fd)
    finally: os.close(parent_fd)
finally:
    try: os.unlink(name)
    except FileNotFoundError: pass
PY
}

recover_interrupted() {
    [[ -f "$JOURNAL_PATH" ]] || return 0
    local journal_phase
    journal_phase=$(python3 -c 'import json,sys; print(json.loads(open(sys.argv[1], encoding="utf-8").read()).get("phase", ""))' "$JOURNAL_PATH")
    if [[ "$journal_phase" = restore || "$journal_phase" = backup ]]; then
        load_config
    fi
    if [[ "$journal_phase" = restore ]]; then
        compose stop backend || fail "restore recovery could not stop backend"
    fi
    local restart_state restart backend_image pending=0 cleanup=0
    restart_state=$(python3 - "$JOURNAL_PATH" "${SIMS_BACKUP_DIR:-}" <<'PY'
import json, os, shutil, sys, tempfile
from pathlib import Path
journal = Path(sys.argv[1])
backup_dir_value = sys.argv[2] if len(sys.argv) > 2 else ""
try:
    state = json.loads(journal.read_text(encoding="utf-8"))
except (OSError, ValueError) as exc:
    raise SystemExit(f"simsctl: invalid operation journal: {exc}")
phase = state.get("phase")
if not isinstance(phase, str) or phase not in {"backup", "restore", "staged", "promoted", "rollback_pending", "complete", "recovered", "idle"}:
    raise SystemExit("simsctl: invalid operation journal phase")
if backup_dir_value:
    backup_dir = Path(backup_dir_value)
    if backup_dir.is_symlink() or (backup_dir.exists() and not backup_dir.is_dir()):
        raise SystemExit("simsctl: backup directory is unsafe")
    temporary_root = backup_dir / ".tmp"
    if temporary_root.is_symlink() or (temporary_root.exists() and not temporary_root.is_dir()):
        raise SystemExit("simsctl: backup temporary directory is unsafe")
    if temporary_root.exists():
        entries = list(temporary_root.iterdir())
        if len(entries) > 1024:
            raise SystemExit("simsctl: backup temporary directory is too large")
        for path in entries:
            if path.is_symlink() or not path.is_dir() or not path.name.startswith(("sims-server-", ".sims-server-")):
                raise SystemExit("simsctl: backup temporary entry is unsafe")
            shutil.rmtree(path)
    temporary_archives = list(backup_dir.glob(".sims-backup-*.zip.*.tmp")) if backup_dir.exists() else []
    if len(temporary_archives) > 1024:
        raise SystemExit("simsctl: backup temporary files are too many")
    for path in temporary_archives:
        if path.is_symlink() or not path.is_file():
            raise SystemExit("simsctl: backup temporary file is unsafe")
        path.unlink()
if phase == "idle":
    print("skip|")
    raise SystemExit(0)
pending = phase in {"restore", "rollback_pending"}
database_value = state.get("database") or ""
rollback_value = state.get("previous") or ""
staging_value = state.get("staging") or ""
environment_value = state.get("environment") or ""
if not all(isinstance(value, str) for value in (database_value, rollback_value, staging_value, environment_value)):
    raise SystemExit("simsctl: invalid operation journal paths")
if any(value and not Path(value).is_absolute() for value in (database_value, rollback_value, staging_value, environment_value)):
    raise SystemExit("simsctl: operation journal paths must be absolute")
database = Path(database_value) if database_value else None
rollback = Path(rollback_value) if rollback_value else None
staging = Path(staging_value) if staging_value else None
had_current = state.get("had_current", bool(rollback and rollback.exists()))
had_media = state.get("had_media", True)
had_evidence = state.get("had_evidence", True)
if not isinstance(had_current, bool) or not isinstance(had_media, bool) or not isinstance(had_evidence, bool):
    raise SystemExit("simsctl: invalid operation journal target state")
environment = Path(environment_value) if environment_value else None
bundle = (database.parent.parent / "rollback" / "restore-state") if database is not None else None
if database is not None and database.name != "database.sqlite":
    raise SystemExit("simsctl: journal database path is unsafe")
if rollback is not None and rollback.name != "database.sqlite":
    raise SystemExit("simsctl: journal rollback path is unsafe")
if staging is not None and staging.name != "database.sqlite":
    raise SystemExit("simsctl: journal staging path is unsafe")
if database is not None and database.parent.name != "current":
    raise SystemExit("simsctl: journal database root is unsafe")
if rollback is not None and rollback.parent.name != "rollback":
    raise SystemExit("simsctl: journal rollback root is unsafe")
if environment is not None and environment.name != ".env":
    raise SystemExit("simsctl: journal environment path is unsafe")
if staging is not None and staging.parent.name != "staging":
    raise SystemExit("simsctl: journal staging root is unsafe")
roots = [path.parent.parent for path in (database, rollback, staging) if path is not None]
if roots and any(root != roots[0] for root in roots):
    raise SystemExit("simsctl: journal paths use different data roots")
for path in (database, rollback, staging):
    if path is None:
        continue
    cursor = Path(path.root)
    for component in path.parts[1:-1]:
        cursor /= component
        if cursor.is_symlink():
            raise SystemExit("simsctl: journal path contains a symlink")
if rollback is not None and rollback.is_symlink():
    raise SystemExit("simsctl: journal rollback path is a symlink")
if rollback is not None and rollback.exists() and not rollback.is_file():
    raise SystemExit("simsctl: journal rollback path is not a regular file")
if rollback is not None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{rollback}{suffix}")
        if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
            raise SystemExit("simsctl: journal rollback sidecar is unsafe")

def atomic_service_copy(source: Path, destination: Path) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    temporary = Path(temporary_name)
    os.close(descriptor)
    try:
        shutil.copyfile(source, temporary)
        os.chmod(temporary, 0o600)
        if os.geteuid() == 0:
            os.chown(temporary, 10001, 10001)
        metadata = temporary.stat()
        if metadata.st_uid != 10001 or metadata.st_gid != 10001 or metadata.st_mode & 0o777 != 0o600:
            raise SystemExit("simsctl: recovery copy ownership is unsafe")
        with temporary.open("rb") as stream: os.fsync(stream.fileno())
        os.replace(temporary, destination)
        fd = os.open(destination.parent, os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        try: temporary.unlink()
        except FileNotFoundError: pass

def cleanup_copy_temps(directory: Path) -> None:
    entries = list(directory.iterdir())
    if len(entries) > 1024:
        raise SystemExit("simsctl: recovery temporary directory is too large")
    prefixes = (".database.sqlite.", "database.sqlite.tmp.", ".database.sqlite-wal.previous-", ".database.sqlite-shm.previous-", ".database.sqlite-journal.previous-")
    for path in entries:
        if not path.name.startswith(prefixes):
            continue
        if path.is_symlink() or not path.is_file():
            raise SystemExit("simsctl: recovery temporary file is unsafe")
        path.unlink()

def cleanup_named_temps(directory: Path, prefixes: tuple[str, ...]) -> None:
    if not directory.is_dir() or directory.is_symlink():
        raise SystemExit("simsctl: recovery temporary parent is unsafe")
    entries = list(directory.iterdir())
    if len(entries) > 2048:
        raise SystemExit("simsctl: recovery temporary directory is too large")
    for path in entries:
        if not path.name.startswith(prefixes):
            continue
        if path.is_symlink() or (not path.is_file() and not path.is_dir()):
            raise SystemExit("simsctl: recovery temporary entry is unsafe")
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
for path in (rollback, staging):
    if path is not None:
        cleanup_copy_temps(path.parent)
if database is not None:
    cleanup_named_temps(database.parent, (".database.sqlite.restore-", ".database.sqlite.previous-", ".database.sqlite-wal.previous-", ".database.sqlite-shm.previous-", ".database.sqlite-journal.previous-"))
    cleanup_named_temps(database.parent, (".media.restore-", ".media.previous-"))
    cleanup_named_temps(database.parent.parent, (".retained-migration-evidence.restore-", ".retained-migration-evidence.previous-"))
if environment is not None:
    cleanup_named_temps(environment.parent, (".env.restore-", ".env.rollback-", ".env.recovery-"))
if state.get("phase") in {"complete", "recovered"}:
    for path in (rollback, staging):
        if path is None:
            continue
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SystemExit("simsctl: completed journal cleanup path is unsafe")
        for suffix in ("", "-wal", "-shm", "-journal"):
            target = Path(f"{path}{suffix}")
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise SystemExit("simsctl: completed journal cleanup sidecar is unsafe")
            if target.exists():
                target.unlink()
    if bundle is not None and (bundle.is_symlink() or (bundle.exists() and not bundle.is_dir())):
        raise SystemExit("simsctl: completed restore bundle is unsafe")
    if bundle is not None and bundle.exists():
        shutil.rmtree(bundle)
    print("skip|")
    raise SystemExit(0)
if pending:
    if database is None:
        raise SystemExit("simsctl: pending database path is missing")
    if pending and (bundle.is_symlink() or (bundle.exists() and not bundle.is_dir())):
        raise SystemExit("simsctl: pending restore rollback bundle is unsafe")
    if had_current and rollback is None and phase != "restore":
        raise SystemExit("simsctl: pending rollback path is missing")
    if pending and bundle.is_dir():
        for path in bundle.rglob("*"):
            if path.is_symlink() or (not path.is_dir() and not path.is_file()):
                raise SystemExit("simsctl: pending restore rollback bundle is unsafe")
    if rollback is not None and rollback.exists():
        if database.exists() or database.is_symlink():
            if database.is_symlink() or not database.is_file():
                raise SystemExit("simsctl: pending rollback destination is unsafe")
        atomic_service_copy(rollback, database)
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(f"{database}{suffix}")
            if sidecar.exists() or sidecar.is_symlink():
                sidecar.unlink()
            source = Path(f"{rollback}{suffix}")
            if bundle.is_dir() and not bundle.is_symlink():
                bundled_source = bundle / f"database.sqlite{suffix}"
                if bundled_source.exists():
                    source = bundled_source
            if source.exists():
                if source.is_symlink() or not source.is_file() or sidecar.is_symlink():
                    raise SystemExit("simsctl: restore rollback sidecar is unsafe")
                atomic_service_copy(source, sidecar)
    elif (not had_current) and (staging is None or not staging.exists()) and (database.exists() or database.is_symlink()):
        if database.is_symlink() or not database.is_file():
            raise SystemExit("simsctl: pending candidate database is unsafe")
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(f"{database}{suffix}")
            if sidecar.exists() or sidecar.is_symlink():
                sidecar.unlink()
        database.unlink()
        fd = os.open(database.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    if pending and bundle.exists():
        def restore_tree(source_name: str, target: Path) -> None:
            source = bundle / source_name
            if source.is_symlink() or not source.is_dir():
                raise SystemExit("simsctl: restore rollback bundle is unsafe")
            for path in source.rglob("*"):
                if path.is_symlink() or (not path.is_dir() and not path.is_file()):
                    raise SystemExit("simsctl: restore rollback bundle is unsafe")
            if target.is_symlink():
                raise SystemExit("simsctl: restore rollback target is unsafe")
            temporary = Path(tempfile.mkdtemp(prefix=f".{target.name}.recovery-", dir=target.parent))
            try:
                shutil.copytree(source, temporary, dirs_exist_ok=True)
                def secure_entry(path: Path, mode: int) -> None:
                    path.chmod(mode)
                    if os.geteuid() == 0:
                        os.chown(path, 10001, 10001)
                    metadata = path.stat()
                    if metadata.st_uid != 10001 or metadata.st_gid != 10001 or metadata.st_mode & 0o777 != mode:
                        raise SystemExit("simsctl: recovery tree ownership is unsafe")
                for path in sorted(temporary.rglob("*")):
                    if path.is_file():
                        secure_entry(path, 0o600)
                        with path.open("rb") as stream:
                            os.fsync(stream.fileno())
                directories = sorted(
                    (path for path in temporary.rglob("*") if path.is_dir()),
                    key=lambda path: len(path.parts),
                    reverse=True,
                )
                for directory in [*directories, temporary]:
                    secure_entry(directory, 0o700)
                    fd = os.open(directory, os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                if target.exists():
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                temporary.replace(target)
                fd = os.open(target.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
        def remove_tree(target: Path) -> None:
            if target.is_symlink():
                raise SystemExit("simsctl: restore rollback target is unsafe")
            if target.exists():
                if not target.is_dir():
                    raise SystemExit("simsctl: restore rollback target is unsafe")
                shutil.rmtree(target)
                fd = os.open(target.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        media_target = database.parent / "media"
        evidence_target = database.parent.parent / "retained-migration-evidence"
        if had_media:
            restore_tree("media", media_target)
        else:
            remove_tree(media_target)
        if had_evidence:
            restore_tree("evidence", evidence_target)
        else:
            remove_tree(evidence_target)
        if environment is not None:
            source = bundle / "sims.env"
            if source.is_symlink() or not source.is_file() or environment.is_symlink():
                raise SystemExit("simsctl: restore rollback environment is unsafe")
            descriptor, temporary_name = tempfile.mkstemp(prefix=f".{environment.name}.recovery-", dir=environment.parent)
            temporary = Path(temporary_name)
            os.close(descriptor)
            try:
                shutil.copyfile(source, temporary)
                os.chmod(temporary, 0o600)
                with temporary.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(temporary, environment)
                fd = os.open(environment.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                temporary.unlink(missing_ok=True)
    print("pending" + ("1" if state.get("backend_running") else "0") + "|" + str(state.get("backend_image") or ""))
    raise SystemExit(0)
restored = False
if database is not None and rollback is not None and rollback.exists():
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.exists() or sidecar.is_symlink():
            sidecar.unlink()
    if database.exists() or database.is_symlink(): database.unlink()
    atomic_service_copy(rollback, database)
    restored = True
elif phase in {"staged", "promoted"} and not had_current and database is not None and staging is not None and not staging.exists():
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.exists() or sidecar.is_symlink():
            sidecar.unlink()
    if database.exists() or database.is_symlink():
        database.unlink()
    fd = os.open(database.parent, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
if staging is not None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{staging}{suffix}")
        if sidecar.exists() or sidecar.is_symlink():
            sidecar.unlink()
    if staging.exists():
        if staging.is_dir() and not staging.is_symlink(): shutil.rmtree(staging)
        else: staging.unlink()
prefix = "restored" if restored else ""
print(prefix + ("1" if state.get("backend_running") else "0") + "|" + str(state.get("backend_image") or ""))
PY
)
    IFS='|' read -r restart backend_image <<< "$restart_state"
    if [[ "$restart" = pending* ]]; then
        pending=1
        cleanup=1
        restart=${restart#pending}
    elif [[ "$restart" = restored* ]]; then
        cleanup=1
        restart=${restart#restored}
    fi
    if [[ "$restart" = skip ]]; then
        return 0
    elif [[ "$restart" = 1 ]]; then
        [[ "$backend_image" = sha256:* ]] || fail "journal backend image digest is missing"
        load_config
        if ! COMPOSE_BACKEND_IMAGE_OVERRIDE="$backend_image" compose up -d --force-recreate backend; then
            fail "journal recovery could not restart backend"
            return 1
        fi
        wait_backend_healthy
    elif [[ "$restart" = 0 ]]; then
        load_config
        if ! compose stop backend >/dev/null 2>&1; then
            fail "journal recovery could not restore stopped backend state"
            return 1
        fi
    else
        fail "invalid journal recovery state"
        return 1
    fi
    if [[ "$cleanup" = 1 ]]; then
        validate_safe_path "$SIMS_DATA_DIR" SIMS_DATA_DIR
        rm -f -- "$SIMS_DATA_DIR/rollback/database.sqlite" "$SIMS_DATA_DIR/staging/database.sqlite"
        rm -f -- "$SIMS_DATA_DIR/rollback/database.sqlite-"* "$SIMS_DATA_DIR/staging/database.sqlite-"*
        rm -rf -- "$SIMS_DATA_DIR/rollback/restore-state"
    fi
    write_journal_state recovered "" "" "$restart" "$backend_image"
}

acquire_lock() {
    validate_safe_path "$JOURNAL_PATH" SIMSCTL_JOURNAL_PATH
    validate_safe_path "$LOCK_PATH" SIMSCTL_LOCK_PATH
    mkdir -p "$(dirname -- "$LOCK_PATH")"
    touch "$LOCK_PATH"
    chmod 0600 "$LOCK_PATH"
    if [[ $(id -u) -eq 0 ]]; then chown 0:0 "$LOCK_PATH"; fi
    if command -v flock >/dev/null 2>&1; then
        exec 9>"$LOCK_PATH"
        flock -n 9 || fail "another operation is running"
    else
        LOCK_DIR="${LOCK_PATH}.d"
        mkdir "$LOCK_DIR" 2>/dev/null || fail "another operation is running"
        trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT
    fi
    if [[ -f "$ENV_FILE" ]]; then
        load_config
        cleanup_backup_staging
    fi
    [[ -e "$JOURNAL_PATH" ]] || write_journal_state idle
    recover_interrupted
}

init() {
    [[ ! -L "$ENV_FILE" ]] || fail "$ENV_FILE must not be a symlink"
    [[ ! -e "$ENV_FILE" ]] || { [[ -f "$ENV_FILE" ]] || fail "$ENV_FILE is not a regular file"; }
    if [[ ! -e "$ENV_FILE" ]]; then
        [[ -f "$DEPLOY_DIR/.env.example" ]] || fail "missing .env.example"
        install -m 0600 "$DEPLOY_DIR/.env.example" "$ENV_FILE"
        python3 - "$ENV_FILE" <<'PY'
import os, secrets, sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
text = text.replace("SIMS_SECRET_KEY=replace-me", "SIMS_SECRET_KEY=" + secrets.token_hex(32), 1)
path.write_text(text, encoding="utf-8")
os.chmod(path, 0o600)
PY
    else
        [[ $((8#$(stat_mode "$ENV_FILE") & 8#0077)) -eq 0 ]] || fail "$ENV_FILE mode is broader than 0600"
    fi
    local passphrase
    passphrase=$(python3 - "$ENV_FILE" <<'PY'
import re, sys
from pathlib import Path
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    if line.startswith("SIMS_BACKUP_PASSPHRASE_FILE="):
        print(line.split("=", 1)[1])
        break
else:
    raise SystemExit("missing SIMS_BACKUP_PASSPHRASE_FILE")
PY
)
    [[ "$passphrase" = /* ]] || fail "backup passphrase path must be absolute"
    validate_safe_path "$passphrase" SIMS_BACKUP_PASSPHRASE_FILE
    if [[ ! -e "$passphrase" ]]; then
        install -d -m 0700 "$(dirname -- "$passphrase")"
        umask 077
        python3 - "$passphrase" <<'PY'
import secrets, sys
from pathlib import Path
path = Path(sys.argv[1])
path.write_bytes(secrets.token_bytes(32))
path.chmod(0o600)
PY
    else
        [[ -f "$passphrase" && ! -L "$passphrase" ]] || fail "backup passphrase is not a regular file"
        [[ "$(stat_mode "$passphrase")" = 600 ]] || fail "backup passphrase mode must be exactly 0600"
    fi
    if [[ $(id -u) -eq 0 ]]; then
        chown "$SERVICE_UID:$SERVICE_GID" "$(dirname -- "$passphrase")" "$passphrase"
        chmod 0600 "$passphrase"
    fi
    printf 'simsctl: initialised %s\n' "$ENV_FILE"
}

load_config() {
    [[ ! -L "$ENV_FILE" ]] || fail "deploy/.env must not be a symlink"
    [[ -f "$ENV_FILE" ]] || fail "missing deploy/.env; run simsctl init"
    [[ $((8#$(stat_mode "$ENV_FILE") & 8#0077)) -eq 0 ]] || fail "deploy/.env mode is broader than 0600"
    local line key value required seen_keys=""
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" == \#* ]] && continue
        [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=([^[:cntrl:]]*)$ ]] || fail "invalid .env line"
        key=${BASH_REMATCH[1]}; value=${BASH_REMATCH[2]}
        case " $seen_keys " in *" $key "*) fail "duplicate .env key: $key";; esac
        seen_keys="$seen_keys $key"
        case "$key" in
            SIMS_CANONICAL_HOST|SIMS_LEGACY_HOST|SIMS_EXPECTED_LAN_IP|SIMS_LAN_INTERFACE|SIMS_LAN_CIDRS|SIMS_ADMIN_CIDR|SIMS_ACME_EMAIL|SIMS_ACME_CA|SIMS_ACME_STORAGE_MODE|SIMS_CLOUDFLARE_API_TOKEN|SIMS_SECRET_KEY|SIMS_APP_REVISION|SIMS_DATA_DIR|SIMS_BACKUP_DIR|SIMS_BACKUP_PASSPHRASE_FILE|SIMS_BACKUP_RETENTION_COUNT|SIMS_UID|SIMS_GID|SIMS_COMPOSE_PROJECT|SIMS_COMPOSE_SUBNET|SIMS_CADDY_IP|SIMS_BACKEND_IP|SIMS_FRONTEND_IP|SIMS_CADDY_IMAGE|SIMS_MDNS_IMAGE|SIMS_FRONTEND_IMAGE|SIMS_BACKEND_IMAGE|SIMS_MAX_SOURCE_BYTES|SIMS_MAX_MEDIA_BYTES|SIMS_MAX_MEDIA_FILES|SIMS_MAX_BACKUP_BYTES|SIMS_MAX_BACKUP_FILES|SIMS_MIN_FREE_BYTES)
                [[ "$value" != *'$'* && "$value" != *'`'* && "$value" != *';'* && "$value" != *'|'* && "$value" != *'&'* && "$value" != *'<'* && "$value" != *'>'* && "$value" != *'\\'* && "$value" != *\"* && "$value" != *"'"* ]] || fail "unsafe .env value for $key"
                printf -v "$key" '%s' "$value"
                ;;
            *) fail "unknown .env key: $key" ;;
        esac
    done < "$ENV_FILE"
    for required in SIMS_CANONICAL_HOST SIMS_LEGACY_HOST SIMS_EXPECTED_LAN_IP SIMS_LAN_INTERFACE SIMS_LAN_CIDRS SIMS_ADMIN_CIDR SIMS_ACME_EMAIL SIMS_ACME_CA SIMS_ACME_STORAGE_MODE SIMS_CLOUDFLARE_API_TOKEN SIMS_SECRET_KEY SIMS_DATA_DIR SIMS_BACKUP_DIR SIMS_BACKUP_PASSPHRASE_FILE SIMS_UID SIMS_GID SIMS_COMPOSE_PROJECT SIMS_COMPOSE_SUBNET SIMS_CADDY_IP SIMS_BACKEND_IP SIMS_FRONTEND_IP SIMS_MAX_SOURCE_BYTES SIMS_MAX_MEDIA_BYTES SIMS_MAX_MEDIA_FILES SIMS_MAX_BACKUP_BYTES SIMS_MAX_BACKUP_FILES; do
        case " $seen_keys " in *" $required "*) ;; *) fail "missing .env key: $required";; esac
    done
    SIMS_CADDY_IMAGE=${SIMS_CADDY_IMAGE:-sims-caddy:2.11.4-cloudflare}
    SIMS_MDNS_IMAGE=${SIMS_MDNS_IMAGE:-sims-legacy-mdns:0.8-16}
    SIMS_FRONTEND_IMAGE=${SIMS_FRONTEND_IMAGE:-sims-frontend:production}
    SIMS_BACKEND_IMAGE=${SIMS_BACKEND_IMAGE:-sims-backend:production}
    SIMS_BACKUP_RETENTION_COUNT=${SIMS_BACKUP_RETENTION_COUNT:-}
    for required in SIMS_MAX_SOURCE_BYTES SIMS_MAX_MEDIA_BYTES SIMS_MAX_MEDIA_FILES SIMS_MAX_BACKUP_BYTES SIMS_MAX_BACKUP_FILES SIMS_MIN_FREE_BYTES; do
        [[ "${!required}" =~ ^[0-9]+$ ]] || fail "$required must be numeric"
    done
    for required in SIMS_MAX_SOURCE_BYTES SIMS_MAX_MEDIA_BYTES SIMS_MAX_MEDIA_FILES SIMS_MAX_BACKUP_BYTES SIMS_MAX_BACKUP_FILES; do
        [[ "${!required}" -gt 0 ]] || fail "$required must be greater than zero"
    done
    if [[ -n "$SIMS_BACKUP_RETENTION_COUNT" && ! "$SIMS_BACKUP_RETENTION_COUNT" =~ ^[1-9][0-9]*$ ]]; then
        fail "SIMS_BACKUP_RETENTION_COUNT must be a positive integer or empty"
    fi
    [[ "$SIMS_UID" = "$SERVICE_UID" && "$SIMS_GID" = "$SERVICE_GID" ]] || fail "SIMS_UID and SIMS_GID must be 10001"
    [[ "$SIMS_SECRET_KEY" != replace-* && ${#SIMS_SECRET_KEY} -ge 32 ]] || fail "invalid application secret"
    [[ "$SIMS_ACME_STORAGE_MODE" = staging || "$SIMS_ACME_STORAGE_MODE" = production ]] || fail "invalid Caddy storage mode"
    [[ "$SIMS_DATA_DIR" = /* && "$SIMS_BACKUP_DIR" = /* && "$SIMS_BACKUP_PASSPHRASE_FILE" = /* ]] || fail "persistent paths must be absolute"
    validate_caddy_address
}

validate_safe_path() {
    local path=$1 label=$2
    python3 - "$path" "$label" <<'PY'
import os
import sys
from pathlib import Path

raw, label = sys.argv[1:]
if not raw.startswith("/") or "\x00" in raw:
    raise SystemExit(f"{label} must be an absolute path")
if any(component in {".", ".."} for component in Path(raw).parts):
    raise SystemExit(f"{label} must not contain dot path components")
path = Path(raw)
blocked = {
    Path("/"), Path("/bin"), Path("/boot"), Path("/dev"), Path("/etc"),
    Path("/home"), Path("/lib"), Path("/lib64"), Path("/media"), Path("/mnt"),
    Path("/opt"), Path("/proc"), Path("/root"), Path("/run"), Path("/sbin"),
    Path("/srv"), Path("/sys"), Path("/tmp"), Path("/usr"), Path("/var"),
    Path("/var/backups"), Path("/var/lib"),
}
if path in blocked or len(path.parts) < 3:
    raise SystemExit(f"{label} is too broad; use a dedicated application directory")
cursor = Path(path.root)
for component in path.parts[1:]:
    cursor /= component
    if cursor.is_symlink():
        raise SystemExit(f"{label} contains a symlink: {cursor}")
PY
}

validate_cidrs() {
    python3 - "$SIMS_ADMIN_CIDR" "$SIMS_LAN_CIDRS" <<'PY'
import ipaddress
import sys
admin = ipaddress.ip_network(sys.argv[1], strict=False)
if admin.version != 4 or admin.prefixlen < 8:
    raise SystemExit("SIMS_ADMIN_CIDR must be a restricted IPv4 network")
for raw in sys.argv[2].split(","):
    network = ipaddress.ip_network(raw, strict=False)
    if network.version != 4 or network.prefixlen < 8:
        raise SystemExit("SIMS_LAN_CIDRS must contain restricted IPv4 networks")
PY
}

validate_caddy_address() {
    python3 - "$SIMS_CADDY_IP" "$SIMS_COMPOSE_SUBNET" "$SIMS_LAN_CIDRS" <<'PY'
import ipaddress
import sys

try:
    caddy = ipaddress.ip_address(sys.argv[1])
    compose = ipaddress.ip_network(sys.argv[2], strict=False)
    lan = [
        ipaddress.ip_network(value, strict=False)
        for value in sys.argv[3].split(",")
    ]
except ValueError as error:
    raise SystemExit("SIMS_CADDY_IP and network CIDRs must be valid IP values") from error
if caddy.version != 4 or compose.version != 4:
    raise SystemExit("SIMS_CADDY_IP must be a single IPv4 host inside SIMS_COMPOSE_SUBNET")
if caddy == compose.network_address + 1:
    raise SystemExit("SIMS_CADDY_IP must not use the Compose gateway address")
if caddy not in compose or caddy in {compose.network_address, compose.broadcast_address}:
    raise SystemExit("SIMS_CADDY_IP must be a single IPv4 host inside SIMS_COMPOSE_SUBNET")
if any(
    compose.version == network.version and compose.overlaps(network)
    for network in lan
):
    raise SystemExit("SIMS_COMPOSE_SUBNET must not overlap SIMS_LAN_CIDRS")
PY
}

file_size_bytes() {
    if stat -c '%s' "$1" >/dev/null 2>&1; then stat -c '%s' "$1"; else stat -f '%z' "$1"; fi
}

check_free_space() {
    local free_bytes
    free_bytes=$(df -Pk "$SIMS_DATA_DIR" | awk 'NR==2 {print $4 * 1024}')
    [[ "$free_bytes" =~ ^[0-9]+$ && "$free_bytes" -ge "$SIMS_MIN_FREE_BYTES" ]] || fail "insufficient free space"
}

check_bounded_tree() {
    python3 - "$1" "$2" "$3" "$4" <<'PY'
import os
import sys
from pathlib import Path
root = Path(sys.argv[1])
max_bytes, max_files, label = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
if not root.exists() or root.is_symlink():
    raise SystemExit(f"{label} path is missing or is a symlink")
total = files = 0
for directory, names, filenames in os.walk(root, followlinks=False):
    for name in names:
        candidate = Path(directory) / name
        if candidate.is_symlink():
            raise SystemExit(f"{label} contains a symlink: {candidate}")
    for name in filenames:
        candidate = Path(directory) / name
        if candidate.is_symlink() or not candidate.is_file():
            raise SystemExit(f"{label} contains an unsafe file: {candidate}")
        files += 1
        total += candidate.stat().st_size
        if files > max_files or total > max_bytes:
            raise SystemExit(f"{label} exceeds configured size or file limit")
PY
}

copy_durable_tree() {
    python3 - "$1" "$2" "$3" "$4" "$5" <<'PY'
import os
import shutil
import sys
from pathlib import Path

source, destination = Path(sys.argv[1]), Path(sys.argv[2])
max_bytes, max_files, label = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
if source.is_symlink() or not source.is_dir():
    raise SystemExit(f"{label} path is missing or is a symlink")
files = []
total = 0
for directory, names, filenames in os.walk(source, followlinks=False):
    for name in names:
        candidate = Path(directory) / name
        if candidate.is_symlink():
            raise SystemExit(f"{label} contains a symlink: {candidate}")
        if not candidate.is_dir():
            raise SystemExit(f"{label} contains an unsafe directory entry: {candidate}")
    for name in filenames:
        candidate = Path(directory) / name
        if candidate.is_symlink() or not candidate.is_file():
            raise SystemExit(f"{label} contains an unsafe file: {candidate}")
        files.append(candidate)
        total += candidate.stat().st_size
        if len(files) > max_files or total > max_bytes:
            raise SystemExit(f"{label} exceeds configured size or file limit")
destination.mkdir(mode=0o700)
for source_file in sorted(files):
    relative = source_file.relative_to(source)
    target = destination / relative
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(source_file, target)
    os.chmod(target, 0o600)
    with target.open("rb") as stream:
        os.fsync(stream.fileno())
for directory in sorted((path for path in destination.rglob("*") if path.is_dir()), reverse=True):
    os.chmod(directory, 0o700)
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
fd = os.open(destination, os.O_RDONLY)
try:
    os.fsync(fd)
finally:
    os.close(fd)
PY
}

check_data_limits() {
    check_bounded_tree "$SIMS_DATA_DIR/current/media" "$SIMS_MAX_MEDIA_BYTES" "$SIMS_MAX_MEDIA_FILES" media
    check_bounded_tree "$SIMS_DATA_DIR/retained-migration-evidence" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" evidence
    local database="$SIMS_DATA_DIR/current/database.sqlite" suffix sidecar_size
    if [[ ! -e "$database" && ! -L "$database" ]]; then
        for suffix in -wal -shm -journal; do
            [[ ! -e "${database}${suffix}" && ! -L "${database}${suffix}" ]] || fail "current database sidecar exists without database"
        done
        check_bounded_tree "$SIMS_BACKUP_DIR" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" backups
        return 0
    fi
    [[ -f "$database" && ! -L "$database" ]] || fail "current database is missing"
    [[ "$(file_size_bytes "$database")" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "current database exceeds configured source limit"
    for suffix in -wal -shm -journal; do
        if [[ -e "${database}${suffix}" || -L "${database}${suffix}" ]]; then
            [[ -f "${database}${suffix}" && ! -L "${database}${suffix}" ]] || fail "current database sidecar is unsafe"
            sidecar_size=$(file_size_bytes "${database}${suffix}")
            [[ "$sidecar_size" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "current database sidecar exceeds configured source limit"
        fi
    done
    check_bounded_tree "$SIMS_BACKUP_DIR" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" backups
}
check_backup_staging_space() {
    local usage free required
    usage=$(python3 - "$SIMS_BACKUP_DIR" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
total = 0
for path in root.rglob("*"):
    if path.is_symlink():
        raise SystemExit("backup directory contains a symbolic link")
    if path.is_file():
        total += path.stat().st_size
    elif not path.is_dir():
        raise SystemExit("backup directory contains a non-regular entry")
print(total)
PY
    ) || fail "unable to estimate backup staging space"
    free=$(df -Pk "$SIMS_BACKUP_DIR" | awk 'NR==2 {print $4 * 1024}')
    required=$((usage + SIMS_MAX_BACKUP_BYTES * 5 + SIMS_MIN_FREE_BYTES))
    [[ "$free" =~ ^[0-9]+$ && "$free" -ge "$required" ]] || fail "insufficient free space for backup staging"
}
prune_runs() {
    python3 - "$SIMS_DATA_DIR/runs" "$SIMS_MAX_SOURCE_BYTES" "$SIMS_MAX_MEDIA_FILES" <<'PY'
import os, shutil, sys
from pathlib import Path
root = Path(sys.argv[1])
max_bytes, max_files = int(sys.argv[2]), int(sys.argv[3])
entries = []
total = files = 0
for child in root.iterdir():
    if child.is_symlink() or not child.is_dir():
        raise SystemExit(f"retained run is unsafe: {child}")
    size = count = 0
    for directory, names, filenames in os.walk(child, followlinks=False):
        if any((Path(directory) / name).is_symlink() for name in names + filenames):
            raise SystemExit(f"retained run contains a symlink: {child}")
        for name in filenames:
            candidate = Path(directory) / name
            count += 1
            size += candidate.stat().st_size
    entries.append((child.stat().st_mtime_ns, child, size, count))
    total += size
    files += count
for _, child, size, count in sorted(entries):
    if total <= max_bytes and files <= max_files:
        break
    shutil.rmtree(child)
    total -= size
    files -= count
if total > max_bytes or files > max_files:
    raise SystemExit("retained runs exceed configured limits")
PY
}
check_staging_limits() {
    local staging="$SIMS_DATA_DIR/staging/database.sqlite"
    [[ -f "$staging" && ! -L "$staging" ]] || fail "staging database is missing or unsafe"
    [[ "$(file_size_bytes "$staging")" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "staging database exceeds configured source limit"
    check_bounded_tree "$SIMS_DATA_DIR/current/media" "$SIMS_MAX_MEDIA_BYTES" "$SIMS_MAX_MEDIA_FILES" media
}
prune_backup_overflow() {
    python3 - "$SIMS_BACKUP_DIR" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" <<'PY'
import os, sys
from pathlib import Path
root = Path(sys.argv[1])
max_bytes, max_files = int(sys.argv[2]), int(sys.argv[3])
items = []
total = files = 0
for directory, names, filenames in os.walk(root, followlinks=False):
    if any((Path(directory) / name).is_symlink() for name in names + filenames):
        raise SystemExit("backup tree contains a symlink")
    for name in filenames:
        path = Path(directory) / name
        size = path.stat().st_size
        items.append((path.stat().st_mtime_ns, path, size))
        total += size
        files += 1
for _, path, size in sorted(items):
    if total <= max_bytes and files <= max_files:
        break
    path.unlink()
    total -= size
    files -= 1
if total > max_bytes or files > max_files:
    raise SystemExit("backup output exceeds configured limits")
PY
}
prune_backup_retention() {
    python3 - "$SIMS_BACKUP_DIR" "$SIMS_BACKUP_RETENTION_COUNT" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
raw = sys.argv[2]
if not raw.isdigit() or int(raw) < 1:
    raise SystemExit(0)
count = int(raw)
archives = sorted(
    (path for path in root.glob("sims-backup-*.zip") if path.is_file()),
    key=lambda path: path.stat().st_mtime_ns,
    reverse=True,
)
for path in archives[count:]:
    path.unlink()
PY
}

snapshot_backup_tree() {
    python3 - "$SIMS_BACKUP_DIR" "$1" <<'PY'
import os, sys
from pathlib import Path
root, output = map(Path, sys.argv[1:])
with output.open("w", encoding="utf-8") as stream:
    for directory, names, filenames in os.walk(root, followlinks=False):
        for name in names + filenames:
            path = Path(directory) / name
            stream.write(f"{path.relative_to(root)}\n")
PY
}

clean_failed_backup_tree() {
    python3 - "$SIMS_BACKUP_DIR" "$1" <<'PY'
import os, sys
from pathlib import Path
root, manifest = map(Path, sys.argv[1:])
before = set(manifest.read_text(encoding="utf-8").splitlines())
discovered = []
for directory, names, filenames in os.walk(root, topdown=False, followlinks=False):
    for name in names + filenames:
        path = Path(directory) / name
        if str(path.relative_to(root)) in before:
            continue
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            discovered.append(path)
for path in sorted(discovered, key=lambda item: len(item.parts), reverse=True):
    try: path.rmdir()
    except OSError: pass
PY
}


prepare_paths() {
    local data="$SIMS_DATA_DIR"
    local path
    validate_safe_path "$SIMS_DATA_DIR" SIMS_DATA_DIR
    validate_safe_path "$SIMS_BACKUP_DIR" SIMS_BACKUP_DIR
    validate_safe_path "$SIMS_BACKUP_PASSPHRASE_FILE" SIMS_BACKUP_PASSPHRASE_FILE
    python3 - "$SIMS_BACKUP_PASSPHRASE_FILE" "$SIMS_DATA_DIR" "$SIMS_BACKUP_DIR" <<'PY'
from pathlib import Path
import sys
passphrase, data, backups = map(Path, sys.argv[1:])
if any(passphrase == root or passphrase.is_relative_to(root) for root in (data, backups)):
    raise SystemExit("backup passphrase path must not overlap data or backup mounts")
if data == backups or data.is_relative_to(backups) or backups.is_relative_to(data):
    raise SystemExit("data and backup mounts must not overlap")
PY
    [[ "$SIMS_DATA_DIR" != "$SIMS_BACKUP_DIR" ]] || fail "SIMS_DATA_DIR and SIMS_BACKUP_DIR must differ"
    for path in "$data" "$data/current" "$data/current/media" "$data/staging" "$data/rollback" "$data/runs" "$data/retained-migration-evidence" "$SIMS_BACKUP_DIR" "$data/caddy" "$data/caddy/staging" "$data/caddy/production"; do
        validate_safe_path "$path" deployment_path
        install -d -m 0700 "$path"
        if [[ $(id -u) -eq 0 ]]; then chown "$SERVICE_UID:$SERVICE_GID" "$path"; fi
        chmod 0700 "$path"
        [[ "$(stat_uid "$path")" = "$SERVICE_UID" && "$(stat_gid "$path")" = "$SERVICE_GID" ]] || fail "unsafe ownership: $path"
    done
    [[ -f "$SIMS_BACKUP_PASSPHRASE_FILE" && ! -L "$SIMS_BACKUP_PASSPHRASE_FILE" ]] || fail "backup passphrase must be a regular file"
    [[ "$(stat_mode "$SIMS_BACKUP_PASSPHRASE_FILE")" = 600 ]] || fail "backup passphrase mode must be exactly 0600"
    [[ "$(stat_uid "$SIMS_BACKUP_PASSPHRASE_FILE")" = "$SERVICE_UID" && "$(stat_gid "$SIMS_BACKUP_PASSPHRASE_FILE")" = "$SERVICE_GID" ]] || fail "backup passphrase ownership must be 10001:10001"
    prune_runs
}

compose_env() {
    local mode=${1:-}
    shift || true
    local -a command=(docker compose --env-file "$ENV_FILE" -f "$SCRIPT_DIR/compose.yml" -p "$SIMS_COMPOSE_PROJECT")
    local -a keys=(
        SIMS_CANONICAL_HOST SIMS_LEGACY_HOST SIMS_EXPECTED_LAN_IP SIMS_LAN_INTERFACE
        SIMS_LAN_CIDRS SIMS_ADMIN_CIDR SIMS_ACME_EMAIL SIMS_ACME_CA SIMS_ACME_STORAGE_MODE
        SIMS_CLOUDFLARE_API_TOKEN SIMS_SECRET_KEY SIMS_APP_REVISION
        SIMS_DATA_DIR SIMS_BACKUP_DIR SIMS_BACKUP_PASSPHRASE_FILE SIMS_BACKUP_RETENTION_COUNT
        SIMS_UID SIMS_GID SIMS_COMPOSE_PROJECT SIMS_COMPOSE_SUBNET
        SIMS_CADDY_IP SIMS_BACKEND_IP SIMS_FRONTEND_IP SIMS_CADDY_IMAGE SIMS_MDNS_IMAGE
        SIMS_FRONTEND_IMAGE SIMS_BACKEND_IMAGE SIMS_MAX_SOURCE_BYTES SIMS_MAX_MEDIA_BYTES
        SIMS_MAX_MEDIA_FILES SIMS_MAX_BACKUP_BYTES SIMS_MAX_BACKUP_FILES SIMS_MIN_FREE_BYTES
    )
    local -a clean_env=()
    local key
    for key in "${keys[@]}"; do clean_env+=(-u "$key"); done
    if [[ "$mode" = staging ]]; then
        clean_env+=("SIMS_ACME_STORAGE_MODE=staging" "SIMS_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory")
    elif [[ "$mode" = production ]]; then
        clean_env+=("SIMS_ACME_STORAGE_MODE=production" "SIMS_ACME_CA=$SIMS_ACME_CA")
    elif [[ "$mode" = backup ]]; then
        clean_env+=("SIMS_BACKUP_RETENTION_COUNT=")
    fi
    [[ -z "${COMPOSE_BACKEND_IMAGE_OVERRIDE:-}" ]] || clean_env+=("SIMS_BACKEND_IMAGE=$COMPOSE_BACKEND_IMAGE_OVERRIDE")
    (cd "$REPO_DIR" && env "${clean_env[@]}" "${command[@]}" "$@")
}

compose() { compose_env "" "$@"; }
compose_backend_image() {
    [[ "$1" = sha256:* ]] || fail "backend rollback image digest is invalid"
    local image=$1
    shift
    COMPOSE_BACKEND_IMAGE_OVERRIDE="$image" compose "$@"
}
compose_mode() {
    local mode=$1
    shift
    [[ "$mode" = staging || "$mode" = production ]] || fail "invalid Caddy storage mode override"
    compose_env "$mode" "$@"
}

validate_database() {
    local db=$1 allow_sidecars=${2:-0}
    [[ "$db" = /* ]] || fail "database path must be absolute"
    [[ -f "$db" && ! -L "$db" ]] || fail "database must be a regular non-symlink file"
    for suffix in -wal -shm -journal; do
        if [[ "$allow_sidecars" = 1 ]]; then
            [[ ! -L "${db}${suffix}" && ( ! -e "${db}${suffix}" || -f "${db}${suffix}" ) ]] || fail "database has an unsafe SQLite sidecar: ${db}${suffix}"
        else
            [[ ! -e "${db}${suffix}" && ! -L "${db}${suffix}" ]] || fail "database has an unsafe SQLite sidecar: ${db}${suffix}"
        fi
    done
    python3 - "$db" <<'PY'
import sqlite3, sys
path = sys.argv[1]
try:
    with sqlite3.connect(path, uri=False, timeout=2) as db:
        result = db.execute("PRAGMA integrity_check").fetchone()
        if result != ("ok",):
            raise SystemExit("database integrity check failed")
        rows = db.execute(
            "SELECT version_num FROM alembic_version ORDER BY rowid"
        ).fetchall()
        if len(rows) != 1 or not isinstance(rows[0][0], str) or not rows[0][0]:
            raise SystemExit("database schema metadata is invalid")
except sqlite3.Error as error:
    raise SystemExit(f"database validation failed: {error}")
PY
}

copy_service_file() {
    local source=$1 destination=$2 temporary
    [[ -f "$source" && ! -L "$source" ]] || fail "copy source is not a regular file"
    [[ ! -L "$destination" ]] || fail "copy destination is a symlink"
    temporary=$(mktemp "${destination}.tmp.XXXXXX")
    if ! cp -- "$source" "$temporary"; then
        rm -f -- "$temporary"
        return 1
    fi
    chmod 0600 "$temporary"
    if [[ $(id -u) -eq 0 ]]; then chown "$SERVICE_UID:$SERVICE_GID" "$temporary"; fi
    fsync_path "$temporary"
    if ! mv -f -- "$temporary" "$destination"; then
        rm -f -- "$temporary"
        return 1
    fi
    fsync_directory "$(dirname -- "$destination")"
    [[ "$(stat_uid "$destination")" = "$SERVICE_UID" && "$(stat_gid "$destination")" = "$SERVICE_GID" ]] || fail "database copy ownership is unsafe"
    [[ "$(stat_mode "$destination")" = 600 ]] || fail "database copy mode is unsafe"
}

clear_rollback_snapshot() {
    local rollback=$1 suffix
    [[ ! -L "$rollback" ]] || fail "rollback snapshot is a symlink"
    [[ ! -e "$rollback" || -f "$rollback" ]] || fail "rollback snapshot is not a regular file"
    for suffix in -wal -shm -journal; do
        [[ ! -L "${rollback}${suffix}" ]] || fail "rollback sidecar is a symlink"
        [[ ! -e "${rollback}${suffix}" || -f "${rollback}${suffix}" ]] || fail "rollback sidecar is not a regular file"
    done
    rm -f -- "$rollback" "${rollback}-wal" "${rollback}-shm" "${rollback}-journal"
    fsync_directory "$(dirname -- "$rollback")"
}

check_filesystem() {
    local current="$SIMS_DATA_DIR/current" staging="$SIMS_DATA_DIR/staging" rollback="$SIMS_DATA_DIR/rollback"
    local fs_type
    command -v findmnt >/dev/null 2>&1 || fail "findmnt is required for filesystem validation"
    fs_type=$(findmnt -n -o FSTYPE -T "$current") || fail "unable to determine filesystem type"
    case "$fs_type" in nfs|nfs4|cifs|smb3|fuse.*|sshfs) fail "unsupported filesystem: $fs_type";; esac
    [[ -n "$fs_type" ]] || fail "filesystem type is missing"
    [[ "$(stat_dev "$current")" = "$(stat_dev "$staging")" && "$(stat_dev "$current")" = "$(stat_dev "$rollback")" ]] || fail "deployment paths are on different filesystems"
    python3 - "$staging" <<'PY'
import os, sqlite3, tempfile
from pathlib import Path
root = Path(__import__("sys").argv[1])
with tempfile.TemporaryDirectory(prefix=".simsctl-fs-", dir=root) as temporary:
    directory = Path(temporary)
    database = directory / "lock.sqlite"
    with sqlite3.connect(database, timeout=2) as connection:
        connection.execute("CREATE TABLE probe (value INTEGER)")
        connection.execute("INSERT INTO probe VALUES (1)")
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise SystemExit("filesystem database probe failed")
    source = directory / "rename-source"
    target = directory / "rename-target"
    source.write_bytes(b"simsctl")
    os.replace(source, target)
    if target.read_bytes() != b"simsctl":
        raise SystemExit("same-filesystem rename test failed")
    with target.open("rb") as stream:
        os.fsync(stream.fileno())
    fd = os.open(directory, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
PY
}

check_listeners() {
    command -v ss >/dev/null 2>&1 || fail "ss is required for listener validation"
    local listeners line caddy_container="" caddy_info="" caddy_state="" caddy_health=""
    local mdns_container="" mdns_info="" mdns_state="" mdns_health="" mdns_pid="" port
    local seen80=0 seen443=0 seen5353=0 expected_endpoint
    listeners=$(ss -H -lntup 2>/dev/null) || fail "unable to inspect listeners"
    caddy_container=$(compose ps -q caddy 2>/dev/null) || caddy_container=""
    if [[ -n "$caddy_container" ]]; then
        caddy_info=$(docker inspect --format '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$caddy_container" 2>/dev/null) || caddy_info=""
        IFS='|' read -r caddy_state caddy_health <<< "$caddy_info"
    fi
    mdns_container=$(compose ps -q legacy-mdns 2>/dev/null) || mdns_container=""
    if [[ -n "$mdns_container" ]]; then
        mdns_info=$(docker inspect --format '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.State.Pid}}' "$mdns_container" 2>/dev/null) || mdns_info=""
        IFS='|' read -r mdns_state mdns_health mdns_pid <<< "$mdns_info"
    fi
    while IFS= read -r line; do
        port=""
        case "$line" in
            *:80\ *) port=80; seen80=1 ;;
            *:443\ *) port=443; seen443=1 ;;
            *:5353\ *) port=5353; seen5353=1 ;;
            *) continue ;;
        esac
        if [[ "$port" = 80 || "$port" = 443 ]]; then
            [[ "$line" != *":::${port} "* && "$line" != *"[::]:${port} "* ]] || fail "IPv6 listener is not an expected SIMS endpoint: $line"
            [[ "$caddy_state" = running && "$caddy_health" = healthy && "$line" == *docker-proxy* ]] || fail "listener is not owned by a healthy SIMS Caddy container: $line"
            expected_endpoint=$(compose port caddy "$port" 2>/dev/null) || fail "unable to determine expected SIMS Caddy port"
            [[ "$line" == *" $expected_endpoint "* ]] || fail "listener is not an expected SIMS Caddy endpoint: $line"
        elif [[ "$mdns_state" = running && "$mdns_health" = healthy && "$mdns_pid" != 0 && "$line" == *"pid=$mdns_pid,"* ]]; then
            :
        else
            fail "listener is not owned by a healthy SIMS mDNS container: $line"
        fi
    done <<< "$listeners"
    [[ "$seen80" = 1 && "$seen443" = 1 && "$seen5353" = 1 ]] || fail "required SIMS listeners are missing"
}

check_effective_ports() {
    local config
    config=$(compose config --format json)
    python3 - "$config" <<'PY'
import json, sys
try: payload = json.loads(sys.argv[1])
except ValueError as error: raise SystemExit(f"invalid Compose config: {error}")
services = payload.get("services", {})
for name in ("backend", "frontend"):
    if services.get(name, {}).get("ports"):
        raise SystemExit(f"{name} must not publish host ports")
for name in ("caddy", "legacy-mdns"):
    if name not in services:
        raise SystemExit(f"missing required service: {name}")
PY
}


check_expected_lan_address() {
    python3 - "$1" "$2" <<'PY'
import ipaddress
import sys

expected = ipaddress.ip_address(sys.argv[1])
for line in sys.argv[2].splitlines():
    tokens = line.split()
    for index, token in enumerate(tokens[:-1]):
        if token != "inet":
            continue
        address = tokens[index + 1]
        if "/" not in address:
            continue
        try:
            if ipaddress.ip_interface(address).ip == expected:
                raise SystemExit(0)
        except ValueError:
            continue
raise SystemExit("expected LAN address is not assigned to interface")
PY
}

check_network_and_limits() {
    python3 - "$SIMS_EXPECTED_LAN_IP" "$SIMS_LAN_CIDRS" "$SIMS_ADMIN_CIDR" "$SIMS_COMPOSE_SUBNET" <<'PY'
import ipaddress
import sys
expected = ipaddress.ip_address(sys.argv[1])
lan = [ipaddress.ip_network(value, strict=False) for value in sys.argv[2].split(",")]
admin = ipaddress.ip_network(sys.argv[3], strict=False)
compose = ipaddress.ip_network(sys.argv[4], strict=False)
if not any(expected in network for network in lan):
    raise SystemExit("expected LAN address is outside SIMS_LAN_CIDRS")
if not any(admin.subnet_of(network) for network in lan):
    raise SystemExit("admin subnet is outside SIMS_LAN_CIDRS")
if not compose.is_private or compose.version != 4 or compose.prefixlen < 16 or compose.prefixlen > 28:
    raise SystemExit("Compose subnet is outside the supported private range")
PY
    command -v ip >/dev/null 2>&1 || fail "ip is required for LAN validation"
    local addresses
    addresses=$(ip -4 addr show dev "$SIMS_LAN_INTERFACE")
    check_expected_lan_address "$SIMS_EXPECTED_LAN_IP" "$addresses"
    local free_bytes free_inodes
    free_bytes=$(df -Pk "$SIMS_DATA_DIR" | awk 'NR==2 {print $4 * 1024}')
    free_inodes=$(df -Pik "$SIMS_DATA_DIR" | awk 'NR==2 {print $4}')
    [[ "$free_bytes" -ge "$SIMS_MIN_FREE_BYTES" ]] || fail "insufficient free space"
    [[ "$free_inodes" -ge 1000 ]] || fail "insufficient free inodes"
}

doctor() {
    load_config
    prepare_paths
    check_filesystem
    check_network_and_limits
    command -v docker >/dev/null 2>&1 || fail "Docker is not installed"
    docker version --format '{{.Server.Version}}' >/dev/null || fail "Docker daemon is unavailable"
    docker compose version >/dev/null || fail "Docker Compose is unavailable"
    check_effective_ports
    check_listeners
    [[ -n "$SIMS_CLOUDFLARE_API_TOKEN" && "$SIMS_CLOUDFLARE_API_TOKEN" != replace-* ]] || fail "Cloudflare token is missing"
    command -v dig >/dev/null 2>&1 || fail "dig is required for unicast DNS validation"
    local dns_answers
    dns_answers=$(dig +short +time=2 +tries=1 A "$SIMS_CANONICAL_HOST") || fail "unicast DNS query failed"
    [[ -n "$dns_answers" ]] || fail "canonical host does not resolve by unicast DNS"
    command -v avahi-resolve-host-name >/dev/null 2>&1 || fail "avahi-resolve-host-name is required"
    command -v timeout >/dev/null 2>&1 || fail "timeout is required for mDNS validation"
    local resolved
    resolved=$(timeout 10s avahi-resolve-host-name -4 "$SIMS_LEGACY_HOST" | awk 'NR==1 {print $2}')
    [[ "$resolved" = "$SIMS_EXPECTED_LAN_IP" ]] || fail "mDNS result does not match expected LAN IP"
    printf 'docker: %s\n' "$(docker version --format '{{.Server.Version}}')"
    printf 'compose: %s\n' "$(docker compose version --short)"
}
build_images() {
    load_config
    prepare_paths
    local output image digest
    output=$(mktemp)
    if ! compose build --pull --quiet >"$output" 2>&1; then
        tail -n 200 "$output" >&2
        rm -f "$output"
        return 1
    fi
    rm -f "$output"
    for image in "$SIMS_CADDY_IMAGE" "$SIMS_MDNS_IMAGE" "$SIMS_FRONTEND_IMAGE" "$SIMS_BACKEND_IMAGE"; do
        digest=$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null) || {
            fail "built image is missing: $image"
            return 1
        }
        [[ "$digest" = sha256:* ]] || {
            fail "built image digest is invalid: $image"
            return 1
        }
        printf '%s %s\n' "$image" "$digest"
    done
}
backup() {
    load_config
    prepare_paths
    [[ "$SIMS_DATA_DIR" = /var/lib/sims && "$SIMS_BACKUP_DIR" = /var/backups/sims && "$SIMS_BACKUP_PASSPHRASE_FILE" = /etc/sims/backup-passphrase ]] || fail "backup service requires default persistent paths"
    check_free_space
    [[ -f "$SIMS_DATA_DIR/current/database.sqlite" && ! -L "$SIMS_DATA_DIR/current/database.sqlite" ]] || fail "backup requires a current database"
    check_data_limits
    validate_database "$SIMS_DATA_DIR/current/database.sqlite" 1
    check_backup_staging_space
    local backend_running=0 backend_container backend_image=""
    local running_services
    running_services=$(compose ps --status running --services 2>/dev/null) || fail "unable to determine previous backend service state"
    if [[ "$running_services" == *"backend"* ]]; then
        backend_running=1
        backend_container=$(compose ps -q backend) || fail "unable to determine running backend container"
        [[ -n "$backend_container" ]] || fail "running backend container is missing"
        backend_image=$(docker inspect --format '{{.Image}}' "$backend_container" 2>/dev/null) || fail "unable to determine running backend image"
        [[ "$backend_image" = sha256:* ]] || fail "running backend image digest is invalid"
    fi
    local backup_image
    backup_image=$(docker image inspect --format '{{.Id}}' "$SIMS_BACKEND_IMAGE" 2>/dev/null) || fail "configured backend image is missing"
    [[ "$backup_image" = sha256:* ]] || fail "configured backend image digest is invalid"
    local backup_manifest
    backup_manifest=$(mktemp) || fail "unable to snapshot backup output"
    snapshot_backup_tree "$backup_manifest" || { rm -f -- "$backup_manifest"; fail "unable to snapshot backup output"; }
    write_journal_state backup "" "" "$backend_running" "$backend_image"
    if [[ "$backend_running" = 1 ]] && ! compose stop backend; then
        rm -f -- "$backup_manifest"
        fail "unable to stop backend writer"
    fi
    if ! COMPOSE_BACKEND_IMAGE_OVERRIDE="$backup_image" SIMS_BACKUP_IMAGE="$backup_image" compose_env backup --profile backup run --rm backup; then
        if ! clean_failed_backup_tree "$backup_manifest"; then
            rm -f -- "$backup_manifest"
            fail "backup failed and cleanup failed; operation remains pending"
        fi
        rm -f -- "$backup_manifest"
        if [[ "$backend_running" = 1 ]]; then
            if ! compose_backend_image "$backend_image" up -d --force-recreate backend || ! wait_backend_healthy; then
                fail "backup failed and backend service recovery failed; operation remains pending"
            fi
        fi
        fail "backup failed"
    fi
    rm -f -- "$backup_manifest"
    if [[ "$backend_running" = 1 ]]; then
        compose_backend_image "$backend_image" up -d --force-recreate backend || fail "unable to restore backend service state"
        wait_backend_healthy || fail "backend health check failed after backup"
    else
        compose stop backend >/dev/null 2>&1 || true
    fi
    if ! check_bounded_tree "$SIMS_BACKUP_DIR" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" backups; then
        prune_backup_overflow || fail "failed to clean oversized backup output"
        fail "backup output exceeds configured limits"
    fi
    prune_backup_retention || fail "backup retention cleanup failed"
    write_journal_state complete
}
valid_backup_archive_name() {
    [[ "$1" =~ ^sims-backup-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}\.zip$ ]] || fail "unsafe backup archive filename"
}

backup_verify() {
    local archive=${1:-}
    valid_backup_archive_name "$archive"
    load_config
    prepare_paths
    [[ -f "$SIMS_BACKUP_DIR/$archive" && ! -L "$SIMS_BACKUP_DIR/$archive" ]] || fail "backup archive is missing or unsafe"
    check_backup_staging_space
    local configured_image
    configured_image=$(docker image inspect --format '{{.Id}}' "$SIMS_BACKEND_IMAGE" 2>/dev/null) || fail "configured backend image is missing"
    [[ "$configured_image" = sha256:* ]] || fail "configured backend image digest is invalid"
    if ! COMPOSE_BACKEND_IMAGE_OVERRIDE="$configured_image" SIMS_BACKUP_IMAGE="$configured_image" compose --profile backup run --rm --entrypoint python backup -c \
        "import os,sys; from pathlib import Path; from app.server_backup import verify_server_backup; verify_server_backup(Path('/backups') / sys.argv[1], Path('/run/secrets/backup-passphrase').read_bytes().strip(), expected_image=os.environ['SIMS_BACKUP_IMAGE'], max_backup_bytes=int(os.environ['SIMS_MAX_BACKUP_BYTES']), max_backup_files=int(os.environ['SIMS_MAX_BACKUP_FILES']), max_database_bytes=int(os.environ['SIMS_MAX_SOURCE_BYTES']), max_media_bytes=int(os.environ['SIMS_MAX_MEDIA_BYTES']), max_media_files=int(os.environ['SIMS_MAX_MEDIA_FILES']), max_evidence_bytes=int(os.environ['SIMS_MAX_BACKUP_BYTES']), max_evidence_files=int(os.environ['SIMS_MAX_BACKUP_FILES']))" "$archive" >/dev/null; then
        fail "backup verification failed"
    fi
}
restore_prepare_failure() {
    local message=$1
    if [[ -n "${restore_bundle_tmp:-}" ]]; then
        rm -rf -- "$restore_bundle_tmp" || true
    fi
    if [[ -n "${restore_env_dir:-}" ]]; then
        rm -rf -- "$restore_env_dir" || true
    fi
    if recover_interrupted >/dev/null; then
        fail "$message; previous state restored"
    fi
    fail "$message; operation remains pending"
}


restore() {
    local archive=${1:-}
    valid_backup_archive_name "$archive"
    load_config
    local restore_had_media=0 restore_had_evidence=0
    if [[ -e "$SIMS_DATA_DIR/current/media" || -L "$SIMS_DATA_DIR/current/media" ]]; then
        check_bounded_tree "$SIMS_DATA_DIR/current/media" "$SIMS_MAX_MEDIA_BYTES" "$SIMS_MAX_MEDIA_FILES" media
        restore_had_media=1
    fi
    if [[ -e "$SIMS_DATA_DIR/retained-migration-evidence" || -L "$SIMS_DATA_DIR/retained-migration-evidence" ]]; then
        check_bounded_tree "$SIMS_DATA_DIR/retained-migration-evidence" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" evidence
        restore_had_evidence=1
    fi
    prepare_paths
    [[ -f "$SIMS_BACKUP_DIR/$archive" && ! -L "$SIMS_BACKUP_DIR/$archive" ]] || fail "restore archive is missing or unsafe"
    [[ -f "$ENV_FILE" && ! -L "$ENV_FILE" ]] || fail "application environment file is unsafe"
    check_backup_staging_space
    check_free_space
    [[ "$(file_size_bytes "$SIMS_BACKUP_DIR/$archive")" -le "$SIMS_MAX_BACKUP_BYTES" ]] || fail "backup archive exceeds configured limits"
    backup_verify "$archive" || fail "restore archive verification failed"
    local backend_running=0 backend_container backend_image=""
    local running_services
    running_services=$(compose ps --status running --services 2>/dev/null) || fail "unable to determine previous backend service state"
    if [[ "$running_services" == *"backend"* ]]; then
        backend_running=1
        backend_container=$(compose ps -q backend) || fail "unable to determine running backend container"
        backend_image=$(docker inspect --format '{{.Image}}' "$backend_container" 2>/dev/null) || fail "unable to determine running backend image"
    fi
    local restore_current="$SIMS_DATA_DIR/current/database.sqlite"
    local restore_rollback="$SIMS_DATA_DIR/rollback/database.sqlite"
    local restore_bundle="$SIMS_DATA_DIR/rollback/restore-state"
    local restore_had_current=0
    if [[ -e "$restore_current" || -L "$restore_current" ]]; then
        [[ -f "$restore_current" && ! -L "$restore_current" ]] || fail "current database is unsafe"
        restore_had_current=1
    fi
    validate_database_sidecars "$restore_current"
    local restore_snapshot_bytes=0
    if [[ "$restore_had_current" = 1 ]]; then
        restore_snapshot_bytes=$(file_size_bytes "$restore_current")
        [[ "$restore_snapshot_bytes" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "current database exceeds configured source limit"
    fi
    for suffix in -wal -shm -journal; do
        if [[ -e "${restore_current}${suffix}" ]]; then
            local sidecar_size
            sidecar_size=$(file_size_bytes "${restore_current}${suffix}")
            [[ "$sidecar_size" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "database sidecar exceeds configured source limit"
            restore_snapshot_bytes=$((restore_snapshot_bytes + sidecar_size))
        fi
    done
    [[ "$restore_snapshot_bytes" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "database rollback snapshot exceeds configured source limit"
    if [[ "$restore_had_current" = 0 ]]; then
        for suffix in -wal -shm -journal; do
            [[ ! -e "${restore_current}${suffix}" && ! -L "${restore_current}${suffix}" ]] || fail "database sidecar exists without database"
        done
    fi
    local restore_source_bytes restore_payload_headroom free_bytes required_free
    restore_source_bytes=$(python3 - "$restore_current" "${restore_current}-wal" "${restore_current}-shm" "${restore_current}-journal" "$SIMS_DATA_DIR/current/media" "$SIMS_DATA_DIR/retained-migration-evidence" "$ENV_FILE" <<'PY'
from pathlib import Path
import sys
total = 0
for value in sys.argv[1:]:
    path = Path(value)
    if not path.exists():
        continue
    if path.is_symlink():
        raise SystemExit("restore source contains a symbolic link")
    if path.is_file():
        total += path.stat().st_size
    elif path.is_dir():
        for child in path.rglob("*"):
            if child.is_symlink():
                raise SystemExit("restore source contains a symbolic link")
            if child.is_file():
                total += child.stat().st_size
            elif not child.is_dir():
                raise SystemExit("restore source contains a non-regular entry")
    else:
        raise SystemExit("restore source contains a non-regular entry")
print(total)
PY
    ) || fail "unable to estimate restore space"
    free_bytes=$(df -Pk "$SIMS_DATA_DIR" | awk 'NR==2 {print $4 * 1024}')
    restore_payload_headroom=$((SIMS_MAX_BACKUP_BYTES * 3))
    required_free=$((restore_payload_headroom + restore_source_bytes + SIMS_MIN_FREE_BYTES))
    [[ "$free_bytes" =~ ^[0-9]+$ && "$free_bytes" -ge "$required_free" ]] || fail "insufficient free space for restore staging and rollback"
    if [[ -L "$restore_bundle" || ( -e "$restore_bundle" && ! -d "$restore_bundle" ) ]]; then
        fail "existing restore rollback bundle is unsafe"
    fi
    clear_rollback_snapshot "$restore_rollback"
    rm -rf -- "$restore_bundle"
    write_journal_state restore "$restore_current" "" "$backend_running" "$backend_image" "" "$ENV_FILE" "$restore_had_current" "$restore_had_media" "$restore_had_evidence"
    compose stop backend || fail "unable to stop backend writer"
    local restore_bundle_tmp="" restore_env_dir=""
    if [[ "$restore_had_current" = 1 ]] && ! compose run --rm backend python -c "import sqlite3; db=sqlite3.connect('/data/database.sqlite', timeout=2); assert db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] == 0; db.close()"; then
        restore_prepare_failure "current database checkpoint failed"
    fi
    restore_bundle_tmp=$(mktemp -d "$SIMS_DATA_DIR/rollback/.restore-state.XXXXXX") || restore_prepare_failure "unable to prepare restore rollback bundle"
    chmod 0700 "$restore_bundle_tmp" || restore_prepare_failure "unable to prepare restore rollback bundle"
    if [[ "$restore_had_current" = 1 ]]; then
        if ! copy_service_file "$restore_current" "$restore_rollback"; then
            clear_rollback_snapshot "$restore_rollback" || true
            restore_prepare_failure "unable to snapshot current state"
        fi
        for suffix in -wal -shm -journal; do
            if [[ -e "${restore_current}${suffix}" ]] && ! copy_service_file "${restore_current}${suffix}" "${restore_rollback}${suffix}"; then
                clear_rollback_snapshot "$restore_rollback" || true
                restore_prepare_failure "unable to snapshot database sidecar"
            fi
        done
        fsync_directory "$(dirname -- "$restore_rollback")" || restore_prepare_failure "unable to sync database rollback state"
    write_journal_state restore "$restore_current" "$restore_rollback" "$backend_running" "$backend_image" "" "$ENV_FILE" "$restore_had_current" "$restore_had_media" "$restore_had_evidence" || restore_prepare_failure "unable to journal database rollback state"
    fi
    if [[ "$restore_had_media" = 1 ]] && ! copy_durable_tree "$SIMS_DATA_DIR/current/media" "$restore_bundle_tmp/media" "$SIMS_MAX_MEDIA_BYTES" "$SIMS_MAX_MEDIA_FILES" media; then
        restore_prepare_failure "unable to snapshot current media"
    fi
    if [[ "$restore_had_evidence" = 1 ]] && ! copy_durable_tree "$SIMS_DATA_DIR/retained-migration-evidence" "$restore_bundle_tmp/evidence" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" evidence; then
        restore_prepare_failure "unable to snapshot retained evidence"
    fi
    if ! cp -- "$ENV_FILE" "$restore_bundle_tmp/sims.env" || ! fsync_path "$restore_bundle_tmp/sims.env"; then
        restore_prepare_failure "unable to snapshot application environment"
    fi
    chmod 0600 "$restore_bundle_tmp/sims.env" || restore_prepare_failure "unable to secure environment snapshot"
    fsync_directory "$restore_bundle_tmp" || restore_prepare_failure "unable to sync restore rollback bundle"
    mv -f -- "$restore_bundle_tmp" "$restore_bundle" || restore_prepare_failure "unable to commit restore rollback bundle"
    restore_bundle_tmp=""
    fsync_directory "$(dirname -- "$restore_bundle")" || restore_prepare_failure "unable to sync restore rollback bundle"
    write_journal_state restore "$restore_current" "$restore_rollback" "$backend_running" "$backend_image" "" "$ENV_FILE" "$restore_had_current" "$restore_had_media" "$restore_had_evidence" || restore_prepare_failure "unable to journal restore rollback bundle"
    local configured_image
    configured_image=$(docker image inspect --format '{{.Id}}' "$SIMS_BACKEND_IMAGE" 2>/dev/null) || restore_prepare_failure "configured backend image is missing"
    [[ "$configured_image" = sha256:* ]] || restore_prepare_failure "configured backend image digest is invalid"
    restore_env_dir=$(mktemp -d "$SIMS_DATA_DIR/.restore-env.XXXXXX") || restore_prepare_failure "unable to prepare environment restore"
    chmod 0700 "$restore_env_dir" || restore_prepare_failure "unable to prepare environment restore"
    if [[ $(id -u) -eq 0 ]]; then chown "$SERVICE_UID:$SERVICE_GID" "$restore_env_dir" || restore_prepare_failure "unable to secure environment restore"; fi
    cp -- "$ENV_FILE" "$restore_env_dir/sims.env" || restore_prepare_failure "unable to prepare environment restore"
    chmod 0600 "$restore_env_dir/sims.env" || restore_prepare_failure "unable to secure environment restore"
    if [[ $(id -u) -eq 0 ]]; then chown "$SERVICE_UID:$SERVICE_GID" "$restore_env_dir/sims.env" || restore_prepare_failure "unable to secure environment restore"; fi
    if ! COMPOSE_BACKEND_IMAGE_OVERRIDE="$configured_image" SIMS_BACKUP_IMAGE="$configured_image" compose --profile backup run --rm --entrypoint python -v "$restore_env_dir:/run/config:rw" backup -c \
        "import os,sys; from pathlib import Path; from app.server_backup import restore_server_backup; restore_server_backup(Path('/backups') / sys.argv[1], Path('/data/database.sqlite'), Path('/data/media'), Path('/evidence'), Path('/run/secrets/backup-passphrase').read_bytes().strip(), env_file=Path('/run/config/sims.env'), expected_image=os.environ['SIMS_BACKUP_IMAGE'], max_backup_bytes=int(os.environ['SIMS_MAX_BACKUP_BYTES']), max_backup_files=int(os.environ['SIMS_MAX_BACKUP_FILES']), max_database_bytes=int(os.environ['SIMS_MAX_SOURCE_BYTES']), max_media_bytes=int(os.environ['SIMS_MAX_MEDIA_BYTES']), max_media_files=int(os.environ['SIMS_MAX_MEDIA_FILES']), max_evidence_bytes=int(os.environ['SIMS_MAX_BACKUP_BYTES']), max_evidence_files=int(os.environ['SIMS_MAX_BACKUP_FILES']))" "$archive"; then
        rm -rf -- "$restore_env_dir"
        if ! recover_interrupted >/dev/null; then
            fail "restore failed and state recovery failed; operation remains pending"
        fi
        if [[ "$backend_running" = 1 ]]; then
            if ! compose_backend_image "$backend_image" up -d --force-recreate backend || ! wait_backend_healthy; then
                fail "restore failed and backend service recovery failed; operation remains pending"
            fi
        else
            compose stop backend >/dev/null 2>&1 || fail "restore failed and service state recovery failed; operation remains pending"
        fi
        fail "restore failed; previous state restored"
    fi
    [[ -f "$ENV_FILE" && ! -L "$ENV_FILE" ]] || restore_prepare_failure "application environment file is unsafe"
    local env_promote_tmp env_uid env_gid
    env_uid=$(stat_uid "$ENV_FILE")
    env_gid=$(stat_gid "$ENV_FILE")
    env_promote_tmp=$(mktemp "$(dirname -- "$ENV_FILE")/.env.restore.XXXXXX") || restore_prepare_failure "unable to prepare environment replacement"
    if ! install -m 0600 "$restore_env_dir/sims.env" "$env_promote_tmp" || ! chown "$env_uid:$env_gid" "$env_promote_tmp" || ! fsync_path "$env_promote_tmp"; then
        rm -f -- "$env_promote_tmp"
        restore_prepare_failure "unable to prepare environment replacement"
    fi
    mv -f -- "$env_promote_tmp" "$ENV_FILE" || restore_prepare_failure "unable to promote environment replacement"
    fsync_path "$ENV_FILE" || restore_prepare_failure "unable to sync environment replacement"
    rm -rf -- "$restore_env_dir"
    restore_env_dir=""
    if [[ "$backend_running" = 1 ]]; then
        compose_backend_image "$configured_image" up -d --force-recreate backend || restore_prepare_failure "unable to recreate backend after restore"
        if ! wait_backend_healthy; then
            if ! recover_interrupted >/dev/null; then
                fail "backend health check failed and state recovery failed; operation remains pending"
            fi
            if [[ "$backend_running" = 1 ]]; then
                if ! compose_backend_image "$backend_image" up -d --force-recreate backend || ! wait_backend_healthy; then
                    fail "backend health check failed and backend recovery failed; operation remains pending"
                fi
            else
                compose stop backend >/dev/null 2>&1 || fail "backend health check failed and service recovery failed; operation remains pending"
            fi
            fail "backend health check failed after restore; previous state restored"
        fi
    fi
    write_journal_state complete "$restore_current" "$restore_rollback" "$backend_running" "$backend_image" "" "$ENV_FILE"
    rm -rf -- "$restore_bundle"
    rm -f -- "$restore_rollback" "${restore_rollback}-wal" "${restore_rollback}-shm" "${restore_rollback}-journal"
}
wait_backend_healthy() {
    local attempt container health
    for attempt in {1..30}; do
        container=$(compose ps -q backend) || container=""
        if [[ -n "$container" ]]; then
            health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$container" 2>/dev/null || true)
            if [[ "$health" = healthy ]] && compose exec -T backend python -c "import sqlite3; db=sqlite3.connect('/data/database.sqlite', uri=False, timeout=2); assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',); db.close()" >/dev/null 2>&1; then
                return 0
            fi
        fi
        sleep 2
    done
    fail "backend health check failed"
}

deploy_rollback() {
    local current=$1 rollback=$2 staging=$3 was_running=$4 backend_image=$5 suffix
    if ! compose stop backend; then
        fail "rollback failed: unable to stop backend before database restore"
        exit 1
    fi
    local active_services
    active_services=$(compose ps --status running --services 2>/dev/null) || {
        fail "rollback failed: unable to verify backend stopped"
        exit 1
    }
    [[ "$active_services" != *"backend"* ]] || {
        fail "rollback failed: backend remains running"
        exit 1
    }
    if ! write_journal_state rollback_pending "$current" "$rollback" "$was_running" "$backend_image" "$staging"; then
        fail "rollback failed: unable to journal pending restore"
        exit 1
    fi
    if [[ -f "$rollback" && ! -L "$rollback" ]]; then
        for suffix in -wal -shm -journal; do
            if [[ -e "${current}${suffix}" || -L "${current}${suffix}" ]]; then
                if ! rm -f -- "${current}${suffix}"; then
                    fail "rollback failed: unable to remove current database sidecar"
                    exit 1
                fi
            fi
        done
        if ! copy_service_file "$rollback" "$current"; then
            fail "rollback failed: unable to restore previous database"
            exit 1
        fi
        if ! fsync_directory "$(dirname -- "$current")"; then
            fail "rollback failed: unable to sync restored database"
            exit 1
        fi
    elif [[ ! -e "$staging" && ! -L "$staging" ]]; then
        rm -f -- "$current" || {
            fail "rollback failed: unable to remove promoted database"
            exit 1
        }
        for suffix in -wal -shm -journal; do rm -f -- "${current}${suffix}" || true; done
        if ! fsync_directory "$(dirname -- "$current")"; then
            fail "rollback failed: unable to sync database directory"
            exit 1
        fi
    elif ! fsync_directory "$(dirname -- "$current")"; then
        fail "rollback failed: unable to sync quiesced database"
        exit 1
    fi
    for suffix in -wal -shm -journal; do
        rm -f -- "${staging}${suffix}" || {
            fail "rollback failed: unable to remove staging database sidecar"
            exit 1
        }
    done
    if ! rm -f -- "$staging"; then
        fail "rollback failed: unable to remove staging database"
        exit 1
    fi
    if [[ "$was_running" = 1 ]]; then
        if ! compose_backend_image "$backend_image" up -d --force-recreate backend; then
            fail "rollback failed: unable to restart backend"
            exit 1
        fi
        if ! wait_backend_healthy; then
            fail "rollback failed: backend did not become healthy"
            exit 1
        fi
    elif ! compose stop backend >/dev/null 2>&1; then
        fail "rollback failed: unable to restore stopped backend state"
        exit 1
    fi
    if ! write_journal_state recovered "$current" "$rollback" "$was_running" "$backend_image" "$staging"; then
        fail "rollback failed: unable to journal recovery"
        exit 1
    fi
    if ! clear_rollback_snapshot "$rollback"; then
        fail "rollback failed: unable to remove recovery snapshot"
        exit 1
    fi
}

deploy_database() {
    local input=$1
    load_config
    prepare_paths
    check_filesystem
    check_free_space
    check_data_limits
    [[ "$input" = /* ]] || fail "database path must be absolute"
    validate_safe_path "$input" selected_database
    [[ -f "$input" && ! -L "$input" ]] || fail "database must be a regular non-symlink file"
    [[ "$(file_size_bytes "$input")" -le "$SIMS_MAX_SOURCE_BYTES" ]] || fail "database exceeds configured source limit"
    validate_database "$input"
    local current="$SIMS_DATA_DIR/current/database.sqlite"
    python3 - "$input" "$SIMS_DATA_DIR" "$SIMS_BACKUP_DIR" <<'PY'
from pathlib import Path
import sys
source = Path(sys.argv[1]).resolve(strict=True)
data = Path(sys.argv[2]).resolve()
backups = Path(sys.argv[3]).resolve()
if source.is_relative_to(data) or source.is_relative_to(backups):
    raise SystemExit("selected database must be outside managed data and backup trees")
PY
    [[ "$input" != "$current" ]] || fail "selected database is already the current target"
    local run="$SIMS_DATA_DIR/runs/$(date -u +%Y%m%dT%H%M%SZ)-$$"
    local staging="$SIMS_DATA_DIR/staging/database.sqlite"
    local rollback="$SIMS_DATA_DIR/rollback/database.sqlite"
    clear_rollback_snapshot "$rollback"
    install -d -m 0700 "$run"
    copy_service_file "$input" "$run/database.sqlite"
    cmp -s -- "$input" "$run/database.sqlite" || fail "immutable candidate copy mismatch"
    prune_runs
    for suffix in -wal -shm -journal; do
        [[ ! -L "${staging}${suffix}" ]] || fail "staging database sidecar is a symlink"
        rm -f -- "${staging}${suffix}"
    done
    rm -f -- "$staging"
    copy_service_file "$input" "$staging"
    cmp -s -- "$input" "$staging" || fail "staging candidate copy mismatch"
    local has_current=0
    [[ -f "$current" && ! -L "$current" ]] && has_current=1
    if [[ "$has_current" = 0 ]]; then
        for suffix in -wal -shm -journal; do
            [[ ! -e "${current}${suffix}" && ! -L "${current}${suffix}" ]] || fail "current database sidecar exists without database"
        done
    fi
    local previous_state previous_container previous_digest="" was_running=0
    previous_state=$(compose ps --status running --services 2>/dev/null) || fail "unable to determine previous backend service state"
    if [[ "$previous_state" == *"backend"* ]]; then
        was_running=1
        previous_container=$(compose ps -q backend) || fail "unable to determine running backend container"
        [[ -n "$previous_container" ]] || fail "running backend container is missing"
        previous_digest=$(docker inspect --format '{{.Image}}' "$previous_container" 2>/dev/null) || fail "unable to determine running backend image"
        [[ "$previous_digest" = sha256:* ]] || fail "running backend image digest is invalid"
    fi
    local backup_image
    backup_image=$(docker image inspect --format '{{.Id}}' "$SIMS_BACKEND_IMAGE" 2>/dev/null) || fail "configured backend image is missing"
    [[ "$backup_image" = sha256:* ]] || fail "configured backend image digest is invalid"
    printf '%s\n' "service-state=$previous_state" >"$run/service-state"
    printf '%s\n' "backend-image=$previous_digest" >>"$run/service-state"
    write_journal_state staged "$current" "$rollback" "$was_running" "$previous_digest" "$staging" "" "$has_current"
    if ! compose stop backend; then
        fail "failed to stop backend; no database files were changed"
        return 1
    fi
    if [[ -f "$current" && ! -L "$current" ]]; then
        validate_database_sidecars "$current"
        local rollback_source_bytes
        rollback_source_bytes=$(file_size_bytes "$current")
        [[ "$rollback_source_bytes" -le "$SIMS_MAX_SOURCE_BYTES" ]] || {
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "current database exceeds configured source limit; previous service state restored"
        }
        for suffix in -wal -shm -journal; do
            if [[ -e "${current}${suffix}" ]]; then
                local sidecar_size
                sidecar_size=$(file_size_bytes "${current}${suffix}")
                [[ "$sidecar_size" -le "$SIMS_MAX_SOURCE_BYTES" ]] || {
                    deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
                    fail "current database sidecar exceeds configured source limit; previous service state restored"
                }
                rollback_source_bytes=$((rollback_source_bytes + sidecar_size))
            fi
        done
        [[ "$rollback_source_bytes" -le "$SIMS_MAX_SOURCE_BYTES" ]] || {
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "database rollback snapshot exceeds configured source limit; previous service state restored"
        }
        if ! compose run --rm backend python -c "import sqlite3; db=sqlite3.connect('/data/database.sqlite', timeout=2); assert db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] == 0; db.close()"; then
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "current database checkpoint failed; previous service state restored"
        fi
        if ! remove_database_sidecars "$current"; then
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "current database sidecar cleanup failed; previous service state restored"
        fi
        if ! copy_service_file "$current" "$rollback"; then
            rm -f -- "$rollback"
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "rollback snapshot failed; previous service state restored"
        fi
        if ! validate_database "$rollback"; then
            rm -f -- "$rollback"
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "rollback snapshot validation failed; previous service state restored"
        fi
    fi
    if [[ "$has_current" = 1 ]]; then
        local backup_manifest
        if ! backup_manifest=$(mktemp); then
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "unable to snapshot backup output; previous service state restored"
        fi
        if ! snapshot_backup_tree "$backup_manifest"; then
            rm -f -- "$backup_manifest"
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "unable to snapshot backup output; previous service state restored"
        fi
        if ! COMPOSE_BACKEND_IMAGE_OVERRIDE="$backup_image" SIMS_BACKUP_IMAGE="$backup_image" compose --profile backup run --rm backup; then
            if ! clean_failed_backup_tree "$backup_manifest"; then
                rm -f -- "$backup_manifest"
                deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
                fail "failed to clean failed backup output; previous service state restored"
            fi
            rm -f -- "$backup_manifest"
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "backup failed; previous service state restored"
        fi
        rm -f -- "$backup_manifest"
        if ! check_bounded_tree "$SIMS_BACKUP_DIR" "$SIMS_MAX_BACKUP_BYTES" "$SIMS_MAX_BACKUP_FILES" backups; then
            if ! prune_backup_overflow; then
                deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
                fail "backup cleanup failed; previous service state restored"
            fi
            deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
            fail "backup output exceeds configured limits; previous service state restored"
        fi
    fi
    if ! compose run --rm --volume "$SIMS_DATA_DIR/staging:/data:rw" backend python -m alembic upgrade head; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "migration failed; previous service state restored"
    fi
    if ! compose run --rm --volume "$SIMS_DATA_DIR/staging:/data:rw" backend python -c "import sqlite3; db=sqlite3.connect('/data/database.sqlite', timeout=2); assert db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] == 0; db.close()"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "staging database checkpoint failed; previous service state restored"
    fi
    if ! remove_database_sidecars "$staging"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "staging database sidecar cleanup failed; previous service state restored"
    fi
    if ! validate_database "$staging"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "staging validation failed; previous service state restored"
    fi
    if ! check_staging_limits; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "staging limits failed; previous service state restored"
    fi
    if ! mv -f -- "$staging" "$current"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "database promotion failed; previous service state restored"
    fi
    if ! fsync_path "$current"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "database promotion sync failed; previous service state restored"
    fi
    if ! write_journal_state promoted "$current" "$rollback" "$was_running" "$previous_digest" "$staging"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "operation journal update failed; previous service state restored"
    fi
    if ! compose up -d --force-recreate backend || ! wait_backend_healthy; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "backend health check failed; previous database restored"
    fi
    if [[ "$was_running" = 0 ]] && ! compose stop backend; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "failed to restore stopped backend state; previous database restored"
    fi
    if ! write_journal_state complete "$current" "$rollback" "$was_running" "$previous_digest"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "operation journal update failed; previous database restored"
    fi
    if ! rm -f -- "$rollback"; then
        deploy_rollback "$current" "$rollback" "$staging" "$was_running" "$previous_digest"
        fail "rollback cleanup failed; previous database restored"
    fi
    printf 'deployed database\n'

}
check_certificate_ready() {
    local mode=$1
    command -v timeout >/dev/null 2>&1 || fail "timeout is required for certificate validation"
    command -v openssl >/dev/null 2>&1 || fail "openssl is required for certificate validation"
    local handshake cert_count leaf ca_file candidate caddy_container caddy_info caddy_state caddy_health caddy_endpoint
    caddy_container=$(compose ps -q caddy 2>/dev/null) || return 1
    [[ -n "$caddy_container" ]] || return 1
    caddy_info=$(docker inspect --format '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$caddy_container" 2>/dev/null) || return 1
    IFS='|' read -r caddy_state caddy_health <<< "$caddy_info"
    [[ "$caddy_state" = running && "$caddy_health" = healthy ]] || return 1
    caddy_endpoint=$(compose port caddy 443 2>/dev/null) || return 1
    [[ "$caddy_endpoint" = 0.0.0.0:443 ]] || return 1
    if [[ "$mode" = production ]]; then
        for candidate in /etc/ssl/cert.pem /etc/ssl/certs/ca-certificates.crt; do
            if [[ -f "$candidate" ]]; then ca_file=$candidate; break; fi
        done
        [[ -n "${ca_file:-}" ]] || fail "system CA bundle is missing"
    fi
    handshake=$(mktemp)
    if [[ "$mode" = production ]]; then
        timeout 15s openssl s_client -connect 127.0.0.1:443 -servername "$SIMS_CANONICAL_HOST" \
            -verify_return_error -verify_hostname "$SIMS_CANONICAL_HOST" -verify 5 \
            -CAfile "$ca_file" -showcerts </dev/null >"$handshake" 2>/dev/null || {
            rm -f "$handshake"
            return 1
        }
    else
        timeout 15s openssl s_client -connect 127.0.0.1:443 -servername "$SIMS_CANONICAL_HOST" \
            -verify_hostname "$SIMS_CANONICAL_HOST" -verify 5 -showcerts </dev/null >"$handshake" 2>/dev/null || {
            rm -f "$handshake"
            return 1
        }
    fi
    cert_count=$(awk '/-----BEGIN CERTIFICATE-----/{count++} END {print count + 0}' "$handshake")
    [[ "$cert_count" -ge 2 ]] || { rm -f "$handshake"; return 1; }
    leaf=$(mktemp)
    awk '/-----BEGIN CERTIFICATE-----/{capture=1} capture{print} /-----END CERTIFICATE-----/{exit}' "$handshake" >"$leaf"
    rm -f "$handshake"
    if ! openssl x509 -in "$leaf" -noout -checkend 0 -checkhost "$SIMS_CANONICAL_HOST" >/dev/null 2>&1; then
        rm -f "$leaf"
        return 1
    fi
    rm -f "$leaf"
}

ingress_bootstrap() {
    local mode=${1:-}
    [[ "$mode" = staging || "$mode" = production ]] || fail "ingress bootstrap requires staging or production"
    load_config
    [[ "$SIMS_CLOUDFLARE_API_TOKEN" != replace-* && -n "$SIMS_CLOUDFLARE_API_TOKEN" ]] || fail "Cloudflare token is missing"
    local active_services
    active_services=$(compose ps --status running --services 2>/dev/null) || fail "unable to determine active ingress state"
    [[ "$active_services" != *"caddy"* ]] || fail "cannot bootstrap ingress while Caddy is active"
    compose_mode "$mode" up -d --no-deps caddy
    local attempt
    for attempt in {1..30}; do
        if check_certificate_ready "$mode"; then
            printf 'ingress: %s certificate ready\n' "$mode"
            return 0
        fi
        sleep 2
    done
    if ! compose stop caddy; then
        fail "Caddy certificate readiness failed and Caddy could not be stopped"
        return 1
    fi
    active_services=$(compose ps --status running --services 2>/dev/null) || fail "unable to verify Caddy stopped"
    [[ "$active_services" != *"caddy"* ]] || fail "Caddy certificate readiness failed and Caddy remains active"
    fail "Caddy certificate readiness timeout"
}

mdns_start() {
    load_config
    check_network_and_limits
    command -v avahi-resolve-host-name >/dev/null 2>&1 || fail "avahi-resolve-host-name is required"
    command -v timeout >/dev/null 2>&1 || fail "timeout is required for mDNS validation"
    compose up -d --no-deps legacy-mdns
    local resolved attempt
    for attempt in {1..30}; do
        resolved=$(timeout 10s avahi-resolve-host-name -4 "$SIMS_LEGACY_HOST" | awk 'NR==1 {print $2}') || resolved=""
        if [[ "$resolved" = "$SIMS_EXPECTED_LAN_IP" ]]; then
            printf 'mdns: %s -> %s\n' "$SIMS_LEGACY_HOST" "$resolved"
            return 0
        fi
        sleep 2
    done
    fail "mDNS readiness timeout or unexpected LAN address"
}

firewall_install() {
    load_config
    prepare_paths
    validate_cidrs
    check_network_and_limits
    command -v iptables >/dev/null 2>&1 || fail "iptables is required"
    command -v iptables-save >/dev/null 2>&1 || fail "iptables-save is required"
    command -v iptables-restore >/dev/null 2>&1 || fail "iptables-restore is required"
    local previous_rules
    previous_rules=$(iptables-save) || fail "unable to snapshot firewall rules"
    command -v netfilter-persistent >/dev/null 2>&1 || fail "netfilter-persistent is required"
    local persistent_rules=/etc/iptables/rules.v4 persistent_backup="" persistent_exists=0
    if [[ -e "$persistent_rules" || -L "$persistent_rules" ]]; then
        [[ -f "$persistent_rules" && ! -L "$persistent_rules" ]] || fail "persistent firewall rules file is unsafe"
        persistent_backup=$(mktemp)
        cp -- "$persistent_rules" "$persistent_backup"
        persistent_exists=1
    fi
    restore_firewall() {
        iptables-restore <<< "$previous_rules" || return 1
        if [[ "$persistent_exists" = 1 ]]; then
            cp -- "$persistent_backup" "$persistent_rules" || return 1
        else
            rm -f -- "$persistent_rules" || return 1
        fi
    }
    firewall_abort() {
        local message=$1 restore_status=0
        restore_firewall || restore_status=$?
        [[ -z "$persistent_backup" ]] || rm -f -- "$persistent_backup"
        if [[ "$restore_status" = 0 ]]; then
            fail "$message; previous firewall state restored"
        else
            fail "$message; previous firewall state could not be restored"
        fi
        return 1
    }
    local -a cidrs
    IFS=',' read -r -a cidrs <<< "$SIMS_LAN_CIDRS"
    local cidr chain=SIMSCTL-WEB replacement="SIMSCTL-WEB-NEW-$$" input_chain=SIMSCTL-INPUT input_replacement="SIMSCTL-INPUT-NEW-$$"
    if ! iptables -N "$input_replacement"; then
        fail "unable to create firewall INPUT replacement chain"
        return 1
    fi
    if ! iptables -A "$input_replacement" -i lo -j ACCEPT ||
        ! iptables -A "$input_replacement" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT ||
        ! iptables -A "$input_replacement" -p tcp -s "$SIMS_ADMIN_CIDR" --dport 22 -j ACCEPT; then
        iptables -F "$input_replacement" || true
        iptables -X "$input_replacement" || true
        fail "unable to build firewall INPUT replacement chain"
        return 1
    fi
    for cidr in "${cidrs[@]}"; do
        if ! iptables -A "$input_replacement" -i "$SIMS_LAN_INTERFACE" -p udp --dport 5353 -s "$cidr" -j ACCEPT; then
            iptables -F "$input_replacement" || true
            iptables -X "$input_replacement" || true
            fail "unable to build firewall INPUT replacement chain"
            return 1
        fi
    done
    if ! iptables -A "$input_replacement" -j DROP; then
        iptables -F "$input_replacement" || true
        iptables -X "$input_replacement" || true
        fail "unable to finalise firewall INPUT replacement chain"
        return 1
    fi
    if ! iptables -I INPUT 1 -j "$input_replacement"; then
        iptables -F "$input_replacement" || true
        iptables -X "$input_replacement" || true
        fail "unable to activate firewall INPUT replacement chain"
        return 1
    fi
    if iptables -L "$input_chain" >/dev/null 2>&1; then
        if iptables -C INPUT -j "$input_chain" 2>/dev/null && ! iptables -D INPUT -j "$input_chain"; then
            firewall_abort "unable to remove previous firewall INPUT jump"
            return 1
        fi
        if ! iptables -F "$input_chain" || ! iptables -X "$input_chain"; then
            firewall_abort "unable to retire previous firewall INPUT chain"
            return 1
        fi
    fi
    if ! iptables -E "$input_replacement" "$input_chain"; then
        firewall_abort "unable to name firewall INPUT replacement chain"
        return 1
    fi
    if ! iptables -N "$replacement"; then
        firewall_abort "unable to create firewall replacement chain"
        return 1
    fi
    for cidr in "${cidrs[@]}"; do
        if ! iptables -A "$replacement" -p tcp -s "$cidr" --dport 80 -j ACCEPT || ! iptables -A "$replacement" -p tcp -s "$cidr" --dport 443 -j ACCEPT; then
            iptables -F "$replacement" || true
            iptables -X "$replacement" || true
            firewall_abort "unable to build firewall replacement chain"
            return 1
        fi
    done
    if ! iptables -A "$replacement" -p tcp -s "$SIMS_CADDY_IP" --dport 443 -j ACCEPT; then
        iptables -F "$replacement" || true
        iptables -X "$replacement" || true
        firewall_abort "unable to build firewall Caddy egress rule"
        return 1
    fi
    if ! iptables -A "$replacement" -p tcp -m multiport --dports 80,443 -j DROP; then
        iptables -F "$replacement" || true
        iptables -X "$replacement" || true
        firewall_abort "unable to finalise firewall replacement chain"
        return 1
    fi
    if ! iptables -I DOCKER-USER 1 -j "$replacement"; then
        iptables -F "$replacement" || true
        iptables -X "$replacement" || true
        firewall_abort "unable to activate firewall replacement chain"
        return 1
    fi
    if iptables -L "$chain" >/dev/null 2>&1; then
        if iptables -C DOCKER-USER -j "$chain" 2>/dev/null; then
            if ! iptables -D DOCKER-USER -j "$chain"; then
                firewall_abort "unable to remove previous firewall jump"
                return 1
            fi
        fi
        if ! iptables -F "$chain" || ! iptables -X "$chain"; then
            firewall_abort "unable to retire previous firewall chain"
            return 1
        fi
    fi
    if ! iptables -E "$replacement" "$chain"; then
        firewall_abort "unable to name firewall replacement chain"
        return 1
    fi
    if ! netfilter-persistent save || ! netfilter-persistent reload; then
        if ! restore_firewall; then
            fail "firewall persistence failed and previous rules could not be restored"
            return 1
        fi
        fail "firewall persistence failed; previous rules restored"
        return 1
    fi
    if ! iptables -C DOCKER-USER -j "$chain" || ! iptables -C INPUT -j "$input_chain"; then
        firewall_abort "firewall final policy verification failed"
        return 1
    fi
    printf 'firewall: installed\n'
    [[ -z "$persistent_backup" ]] || rm -f -- "$persistent_backup"
}
redact_logs() {
    python3 -c '
import re, sys
pattern = re.compile(
    r"(?i)(?P<key>(?<![A-Za-z0-9])[A-Za-z0-9_]*(?:token|secret|passphrase|password|credential|api[_-]?key|session(?:[_-]?(?:id|token|key))?)[A-Za-z0-9_-]*(?![A-Za-z0-9]))"
    r"(?P<sep>\s*[\"\x27]?\s*(?:[:=]|%3a|%3d)\s*|%3a%20|%3d%20)"
    r"(?P<quote>[\"\x27]?)(?P<value>[A-Za-z0-9._~%+/=-]{3,})(?P=quote)"
)
for number, line in enumerate(sys.stdin):
    redacted = pattern.sub(lambda match: match.group("key") + match.group("sep") + match.group("quote") + "[REDACTED]" + match.group("quote"), line.rstrip("\n"))
    if number < 200:
        print(redacted)
'
}
show_status() {
    load_config
    prepare_paths
    compose ps
}
show_logs() {
    load_config
    local service=${1:-}
    case "$service" in
        "") compose logs --tail 200 | redact_logs ;;
        caddy|legacy-mdns|frontend|backend|backup)
            compose logs --tail 200 "$service" | redact_logs
            ;;
        *) fail "unknown or unsafe log service" ;;
    esac
}

down() {
    load_config
    compose down --remove-orphans
}

main() {
    [[ $# -ge 1 ]] || { usage >&2; return 2; }
    if [[ "$1" = -h || "$1" = --help ]]; then
        [[ $# -eq 1 ]] || { usage >&2; return 2; }
        usage
        return 0
    fi
    acquire_lock
    case "$1" in
        init)
            [[ $# -eq 1 ]] || { fail "init takes no arguments"; return 1; }
            init
            ;;
        doctor)
            [[ $# -eq 1 ]] || { fail "doctor takes no arguments"; return 1; }
            load_config
            doctor
            ;;
        build)
            [[ $# -eq 1 ]] || { fail "build takes no arguments"; return 1; }
            build_images
            ;;
        backup)
            if [[ $# -eq 1 ]]; then
                backup
            elif [[ $# -eq 3 && "$2" = verify ]]; then
                backup_verify "$3"
            else
                fail "use backup or backup verify ARCHIVE"
            fi
            ;;
        restore)
            [[ $# -eq 2 ]] || { fail "restore requires ARCHIVE"; return 1; }
            restore "$2"
            ;;
        deploy)
            [[ $# -eq 3 && "$2" = --database ]] || { fail "deploy requires --database PATH"; return 1; }
            deploy_database "$3"
            ;;
        ingress)
            [[ $# -eq 3 && "$2" = bootstrap ]] || { fail "use ingress bootstrap <staging|production>"; return 1; }
            ingress_bootstrap "$3"
            ;;
        mdns)
            [[ $# -eq 2 && "$2" = start ]] || { fail "use mdns start"; return 1; }
            mdns_start
            ;;
        firewall)
            [[ $# -eq 2 && "$2" = install ]] || { fail "use firewall install"; return 1; }
            firewall_install
            ;;
        status)
            [[ $# -eq 1 ]] || { fail "status takes no arguments"; return 1; }
            show_status
            ;;
        logs)
            [[ $# -le 2 ]] || { fail "logs accepts one optional service"; return 1; }
            show_logs "${2:-}"
            ;;
        down)
            [[ $# -eq 1 ]] || { fail "down takes no arguments"; return 1; }
            down
            ;;
        -h|--help) usage ;;
        *) fail "unknown command: $1" ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" = "$0" ]]; then
    main "$@"
fi
