#!/usr/bin/env bash
# Deploy SIMS v2 on a Rocky Linux server (systemd + Apache).
#
# Run from the repository root, e.g. /data/sims-v2:
#   sudo ./deploy.sh
#   sudo ./deploy.sh <branch> <github-username> <github-password-or-token>
#
# Headless: pass branch, GitHub username, and password/PAT as the first three
# positional args (flags may still follow). That sets the deploy branch and
# credentials with no prompts. Omit them to keep the interactive / env flow.
#
# Git: if $ROOT is not a clone yet (no .git), clones
# https://github.com/sos-au/sims-v2.git (override with SIMS_GIT_REPO_URL) at
# the deploy branch into $ROOT, then continues. Later runs fetch/pull as before.
# Place this script in the target directory (or keep a prior checkout) and keep
# config/backend.env on the host (it is not shipped in the repo).
#
# Requires root (systemctl). Backend sync/migrations and frontend npm run as
# SIMS_RUNTIME_USER (default: apache). On this host Apache serves the UI, so
# tree ownership must be apache (or root). Do not use a different service
# account for file ownership unless that account is also what reads the files.
#
# Frontend: built on the host with `npm ci && npm run build` (Rocky 10 glibc
# runs current Next SWC). Requires Node 24.18.0 + npm 12.0.1 (see
# apps/frontend/package.json engines). If that toolchain is missing, the script
# downloads the official linux binary into /opt/sims-node (override with
# SIMS_NODE_PREFIX / SIMS_NODE_BIN_DIR). The previous GitHub Actions artifact
# flow remains available as a fallback via --frontend-github-artifact
# (dispatches workflow "Frontend Next artifact", waits, downloads and installs
# the .next artifact).
#
# For private GitHub HTTPS remotes, prompts on the command line for username +
# PAT (unless provided as positional args, or stdin is non-interactive and
# SIMS_GIT_* are already set). The Actions API (fallback only) additionally
# needs workflow dispatch + artifact read on the same token. Classic PAT:
# `repo` scope is enough for private repos.
#
# Environment overrides (all optional):
#   SIMS_ROOT, SIMS_CONFIG, SIMS_DEPLOY_BRANCH, SIMS_RUNTIME_USER
#   SIMS_GIT_USERNAME, SIMS_GIT_TOKEN, SIMS_GITHUB_REPO (owner/name)
#   SIMS_GIT_REPO_URL (default: https://github.com/sos-au/sims-v2.git)
#   SIMS_NODE_BIN_DIR (dir with node/npm), SIMS_NODE_PREFIX (default /opt/sims-node),
#   SIMS_NODE_VERSION, SIMS_NPM_VERSION (defaults match apps/frontend engines)
#   SIMS_FRONTEND_WORKFLOW (default: frontend-next-artifact.yml)
#   SIMS_NEXT_ARTIFACT_PREFIX (default: frontend-next-)
#   NEXT_PUBLIC_API_URL, NEXT_PUBLIC_APP_ORIGIN (else from config or defaults)
#   UV_PYTHON_INSTALL_DIR, UV_CACHE_DIR, NPM_CONFIG_CACHE
#
# Flags: --no-pull --skip-frontend --skip-backend --no-restart --sync-units
#        --frontend-github-artifact (fallback: build via GitHub Actions instead)
#        --frontend-local-build (accepted for compatibility; local build is default)
#        -h

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${SIMS_CONFIG:-$ROOT/config/backend.env}"
BRANCH="${SIMS_DEPLOY_BRANCH:-develop}"
GIT_REPO_URL="${SIMS_GIT_REPO_URL:-https://github.com/sos-au/sims-v2.git}"
RUNTIME_USER="${SIMS_RUNTIME_USER:-apache}"
# Files Apache serves / the unit process reads must be owned by this user.
BACKEND_DIR="$ROOT/apps/backend"
FRONTEND_DIR="$ROOT/apps/frontend"
BACKEND_SERVICE="${SIMS_BACKEND_SERVICE:-sims-backend}"
FRONTEND_SERVICE="${SIMS_FRONTEND_SERVICE:-sims-frontend}"
UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-/opt/uv-python}"
UV_CACHE_DIR="${UV_CACHE_DIR:-$ROOT/.cache/uv}"
NPM_CONFIG_CACHE="${NPM_CONFIG_CACHE:-$ROOT/.cache/npm}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$ROOT/.cache}"
REQUIRED_NODE_VERSION="${SIMS_NODE_VERSION:-24.18.0}"
REQUIRED_NPM_VERSION="${SIMS_NPM_VERSION:-12.0.1}"
NODE_INSTALL_PREFIX="${SIMS_NODE_PREFIX:-/opt/sims-node}"
# Set by require_frontend_toolchain once a matching node/npm pair is found.
FRONTEND_NODE_BIN_DIR=""
FRONTEND_WORKFLOW="${SIMS_FRONTEND_WORKFLOW:-frontend-next-artifact.yml}"
NEXT_ARTIFACT_PREFIX="${SIMS_NEXT_ARTIFACT_PREFIX:-frontend-next-}"
ARTIFACT_CACHE_DIR="${SIMS_ARTIFACT_CACHE_DIR:-$ROOT/.cache/frontend-artifacts}"
WORKFLOW_WAIT_SECONDS="${SIMS_WORKFLOW_WAIT_SECONDS:-1800}"
WORKFLOW_POLL_SECONDS="${SIMS_WORKFLOW_POLL_SECONDS:-15}"
# Poll until the workflow completes, or until WORKFLOW_WAIT_SECONDS elapses
# (default 1800s = 30m ceiling). Checks every WORKFLOW_POLL_SECONDS (default 15s).

DO_PULL=1
DO_BACKEND=1
DO_FRONTEND=1
DO_RESTART=1
DO_SYNC_UNITS=0
FRONTEND_GITHUB_ARTIFACT=0

usage() {
  sed -n '2,52p' "$0" | sed 's/^# \{0,1\}//'
}

log() {
  printf '[deploy] %s\n' "$*" >&2
}

die() {
  printf '[deploy] ERROR: %s\n' "$*" >&2
  exit 1
}

require_root() {
  [[ "$(id -u)" -eq 0 ]] || die "run as root: sudo $0"
}

require_runtime_user() {
  id "$RUNTIME_USER" >/dev/null 2>&1 || die "runtime user does not exist: $RUNTIME_USER"
}

run_as_user() {
  local user="$1"
  shift
  if [[ "$(id -un)" == "$user" ]]; then
    "$@"
  else
    sudo -u "$user" -- "$@"
  fi
}

load_config() {
  [[ -f "$CONFIG" ]] || die "config not found: $CONFIG"
  set -a
  # shellcheck disable=SC1090
  source "$CONFIG"
  set +a
  [[ -n "${DB_URL:-}" ]] || die "DB_URL is not set in $CONFIG"
}

git_actor() {
  if [[ "$(id -u)" -eq 0 ]]; then
    echo root
  else
    echo "$(id -un)"
  fi
}

remote_is_https() {
  local remote_url
  remote_url="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
  [[ "$remote_url" == https://* || "$remote_url" == http://* ]]
}

github_repo_slug() {
  if [[ -n "${SIMS_GITHUB_REPO:-}" ]]; then
    printf '%s\n' "$SIMS_GITHUB_REPO"
    return 0
  fi
  local remote_url owner_repo
  remote_url="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
  [[ -n "$remote_url" ]] || die "cannot determine GitHub repo (set SIMS_GITHUB_REPO=owner/name)"
  owner_repo="$(printf '%s\n' "$remote_url" | sed -E 's#^(git@github\.com:|https://github\.com/|http://github\.com/)##; s#\.git$##')"
  [[ "$owner_repo" == */* ]] || die "unrecognised origin remote: $remote_url (set SIMS_GITHUB_REPO)"
  printf '%s\n' "$owner_repo"
}

prompt_git_credentials() {
  # Already collected earlier in this run (positional args, env, or prior prompt).
  if [[ -n "${SIMS_GIT_USERNAME:-}" && -n "${SIMS_GIT_TOKEN:-}" ]]; then
    return 0
  fi

  if [[ ! -t 0 ]]; then
    die "non-interactive run requires <branch> <username> <password> args, or SIMS_GIT_USERNAME and SIMS_GIT_TOKEN"
  fi

  log "GitHub credentials required (git pull and/or Actions artifact)"
  local username token
  read -r -p "GitHub username: " username
  read -r -s -p "GitHub personal access token: " token
  echo
  [[ -n "$username" && -n "$token" ]] || die "GitHub username and token are required"
  SIMS_GIT_USERNAME="$username"
  SIMS_GIT_TOKEN="$token"
  export SIMS_GIT_USERNAME SIMS_GIT_TOKEN
}

git_https_auth_needed() {
  # Existing checkout with an HTTPS origin, or a command that names an http(s) URL
  # (first-time `git clone https://...`).
  if remote_is_https; then
    return 0
  fi
  case " $* " in
    *" https://"* | *" http://"*) return 0 ;;
  esac
  return 1
}

ensure_git_safe_directory() {
  # After chown to RUNTIME_USER, root-owned git commands need an exception.
  [[ "$(id -u)" -eq 0 ]] || return 0
  if ! git config --global --get-all safe.directory 2>/dev/null | grep -Fxq "$ROOT"; then
    git config --global --add safe.directory "$ROOT"
  fi
}

git_in_root() {
  # Prefer -c so logging still works even before ensure_git_safe_directory runs.
  git -c "safe.directory=$ROOT" -C "$ROOT" "$@"
}

prepare_git_repo() {
  local actor
  actor="$(git_actor)"
  [[ -d "$ROOT/.git" ]] || die "not a git repository: $ROOT"
  ensure_git_safe_directory
  if [[ "$(id -u)" -eq 0 ]]; then
    chown -R "$actor:$actor" "$ROOT/.git"
  fi
}

clone_repository() {
  local actor tmp
  actor="$(git_actor)"
  command -v git >/dev/null 2>&1 || die "git is required to clone the repository"
  prompt_git_credentials
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/sims-clone.XXXXXX")"
  # shellcheck disable=SC2064
  trap 'rm -rf "'"$tmp"'"' RETURN

  log "first-time setup: cloning $GIT_REPO_URL (branch $BRANCH) into $ROOT"
  mkdir -p "$ROOT"
  # Clone into an empty temp dir, then sync into ROOT so a pre-placed deploy.sh
  # (and host-only files like config/backend.env) can already exist there.
  if ! git_with_auth "$actor" git clone --branch "$BRANCH" --single-branch "$GIT_REPO_URL" "$tmp/repo"; then
    die "git clone failed for $GIT_REPO_URL @ $BRANCH (check branch exists and the PAT can read the private repo)"
  fi
  [[ -d "$tmp/repo/.git" ]] || die "git clone did not create $tmp/repo"

  if command -v rsync >/dev/null 2>&1; then
    rsync -a "$tmp/repo/" "$ROOT/"
  else
    # Portable fallback when rsync is unavailable.
    (
      shopt -s dotglob nullglob
      cp -a "$tmp/repo"/. "$ROOT"/
    )
  fi
  rm -rf "$tmp"
  trap - RETURN

  [[ -d "$ROOT/.git" ]] || die "clone did not create $ROOT/.git"
  ensure_git_safe_directory
  if [[ "$(id -u)" -eq 0 ]]; then
    chown -R "$actor:$actor" "$ROOT/.git"
  fi
  log "cloned $(git_in_root rev-parse --short HEAD) ($(git_in_root log -1 --format='%s'))"
}

git_with_auth() {
  local actor="$1"
  shift
  if [[ -n "${SIMS_GIT_USERNAME:-}" && -n "${SIMS_GIT_TOKEN:-}" ]] && git_https_auth_needed "$@"; then
    local askpass_script status=0
    askpass_script="$(mktemp)"
    cat >"$askpass_script" <<EOF
#!/bin/sh
case "\$1" in
  *Username*) printf '%s' "$SIMS_GIT_USERNAME" ;;
  *Password*) printf '%s' "$SIMS_GIT_TOKEN" ;;
esac
EOF
    chmod 700 "$askpass_script"
    # Preserve git's exit code; cleaning up askpass must not mask failures
    # (otherwise a failed clone continues into rsync).
    run_as_user "$actor" env GIT_ASKPASS="$askpass_script" GIT_TERMINAL_PROMPT=0 "$@" || status=$?
    rm -f "$askpass_script"
    return "$status"
  else
    run_as_user "$actor" "$@"
  fi
}

github_api() {
  local method="$1"
  local path="$2"
  shift 2
  local repo url
  repo="$(github_repo_slug)"
  url="https://api.github.com/repos/${repo}${path}"
  [[ -n "${SIMS_GIT_TOKEN:-}" ]] || die "SIMS_GIT_TOKEN is required for GitHub Actions API"
  curl -fsS -X "$method" \
    -H "Authorization: Bearer ${SIMS_GIT_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "$@" \
    "$url"
}

service_exists() {
  local state
  state="$(systemctl show -p LoadState --value "$1" 2>/dev/null || printf 'not-found\n')"
  [[ "$state" != "not-found" ]]
}

stop_services() {
  local unit
  for unit in "$FRONTEND_SERVICE" "$BACKEND_SERVICE"; do
    if service_exists "$unit"; then
      log "stopping $unit"
      systemctl stop "$unit" || true
    else
      log "skipping stop: $unit not installed yet"
    fi
  done
}

start_services() {
  local unit started=0
  for unit in "$BACKEND_SERVICE" "$FRONTEND_SERVICE"; do
    if service_exists "$unit"; then
      log "starting $unit"
      systemctl start "$unit"
      started=1
    else
      log "skipping start: $unit not installed (install units with --sync-units, then re-run)"
    fi
  done
  [[ "$started" -eq 1 ]] || log "no systemd services started (units not present yet)"
}

verify_services() {
  local unit any=0
  for unit in "$BACKEND_SERVICE" "$FRONTEND_SERVICE"; do
    if service_exists "$unit"; then
      any=1
      systemctl is-active --quiet "$unit" || die "$unit is not active"
    else
      log "skipping verify: $unit not installed yet"
    fi
  done
  [[ "$any" -eq 1 ]] || return 0
  command -v curl >/dev/null 2>&1 || return 0
  # Bypass HTTP(S)_PROXY: under sudo/root a corporate proxy often returns 400
  # for loopback URLs even though a manual curl (no proxy) succeeds.
  if service_exists "$BACKEND_SERVICE"; then
    for i in 1 2 3 4 5; do
      curl -fsS --noproxy '*' "http://127.0.0.1:8000/health" && break
      sleep 5
    done
    curl -fsS --noproxy '*' "http://127.0.0.1:8000/health" \
      || die "backend health check failed"
  fi
  if service_exists "$FRONTEND_SERVICE"; then
    curl -fsS --noproxy '*' -o /dev/null "http://127.0.0.1:3000" \
      || die "frontend health check failed"
  fi
  log "health checks passed"
}

sync_systemd_units() {
  local backend_unit="$ROOT/SIMS-v2-Backend.service"
  local frontend_unit="$ROOT/SIMS-v2-Frontend.service"
  [[ -f "$backend_unit" ]] || die "missing $backend_unit"
  [[ -f "$frontend_unit" ]] || die "missing $frontend_unit"
  install -m 644 "$backend_unit" "/etc/systemd/system/${BACKEND_SERVICE}.service"
  install -m 644 "$frontend_unit" "/etc/systemd/system/${FRONTEND_SERVICE}.service"
  systemctl daemon-reload
  log "systemd units installed from repository"
}

pull_latest() {
  local actor freshly_cloned=0
  actor="$(git_actor)"
  if [[ ! -d "$ROOT/.git" ]]; then
    clone_repository
    freshly_cloned=1
  else
    prepare_git_repo
  fi
  prompt_git_credentials
  if [[ "$freshly_cloned" -eq 0 ]]; then
    log "fetching and fast-forwarding $BRANCH as $actor"
    git_with_auth "$actor" git -c "safe.directory=$ROOT" -C "$ROOT" fetch --prune origin
    git_with_auth "$actor" git -c "safe.directory=$ROOT" -C "$ROOT" checkout "$BRANCH"
    git_with_auth "$actor" git -c "safe.directory=$ROOT" -C "$ROOT" pull --ff-only "origin" "$BRANCH"
  fi
  # Tree must be readable by the service user; mark safe.directory so root can
  # still inspect the repo after this chown (avoids "dubious ownership").
  ensure_git_safe_directory
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$ROOT" 2>/dev/null || true
  log "now at $(git_in_root rev-parse --short HEAD) ($(git_in_root log -1 --format='%s'))"
}

build_backend() {
  command -v /usr/local/bin/uv >/dev/null 2>&1 || die "uv not found on PATH (install per SIMS-v2-Backend-Deploy.md)"
  mkdir -p "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR" "$XDG_CACHE_HOME"
  # Runtime user runs uv; /opt/uv-python must be writable by that user too.
  chown -R "$RUNTIME_USER:$RUNTIME_USER" \
    "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR" "$XDG_CACHE_HOME" 2>/dev/null || true
  log "syncing backend dependencies (uv sync --locked)"
  run_as_user "$RUNTIME_USER" env \
    PATH="/usr/local/bin:/usr/bin:/bin" \
    UV_PYTHON_INSTALL_DIR="$UV_PYTHON_INSTALL_DIR" \
    UV_CACHE_DIR="$UV_CACHE_DIR" \
    XDG_CACHE_HOME="$XDG_CACHE_HOME" \
    bash -lc "cd '$BACKEND_DIR' && uv sync --locked"
  [[ -x "$BACKEND_DIR/.venv/bin/alembic" ]] || die "backend venv missing after uv sync"
}

run_migrations() {
  log "running alembic upgrade head"
  run_as_user "$RUNTIME_USER" env DB_URL="$DB_URL" APP_ENV="${APP_ENV:-production}" \
    bash -lc "cd '$BACKEND_DIR' && set -a && source '$CONFIG' && set +a && .venv/bin/alembic upgrade head"
}

frontend_public_api_url() {
  printf '%s\n' "${NEXT_PUBLIC_API_URL:-http://127.0.0.1:8000}"
}

frontend_public_app_origin() {
  printf '%s\n' "${NEXT_PUBLIC_APP_ORIGIN:-http://127.0.0.1:3000}"
}

dispatch_frontend_workflow() {
  local repo ref api_url app_origin body tmp
  prompt_git_credentials
  command -v curl >/dev/null 2>&1 || die "curl is required to dispatch GitHub Actions"
  command -v python3 >/dev/null 2>&1 || die "python3 is required to parse GitHub API JSON"
  repo="$(github_repo_slug)"
  ref="$BRANCH"
  api_url="$(frontend_public_api_url)"
  app_origin="$(frontend_public_app_origin)"
  log "dispatching workflow $FRONTEND_WORKFLOW on $repo@$ref"
  log "  NEXT_PUBLIC_API_URL=$api_url"
  log "  NEXT_PUBLIC_APP_ORIGIN=$app_origin"
  body="$(API_URL="$api_url" APP_ORIGIN="$app_origin" REF="$ref" python3 - <<'PY'
import json, os
print(json.dumps({
    "ref": os.environ["REF"],
    "inputs": {
        "ref": os.environ["REF"],
        "api_url": os.environ["API_URL"],
        "app_origin": os.environ["APP_ORIGIN"],
    },
}))
PY
)"
  tmp="$(mktemp)"
  local http_code
  http_code="$(curl -sS -o "$tmp" -w '%{http_code}' -X POST \
    -H "Authorization: Bearer ${SIMS_GIT_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    -H "Content-Type: application/json" \
    -d "$body" \
    "https://api.github.com/repos/${repo}/actions/workflows/${FRONTEND_WORKFLOW}/dispatches")"
  if [[ "$http_code" != "204" ]]; then
    cat "$tmp" >&2 || true
    rm -f "$tmp"
    die "workflow dispatch failed (HTTP $http_code). Is $FRONTEND_WORKFLOW on branch $ref? Token needs Actions write."
  fi
  rm -f "$tmp"
  log "workflow dispatched"
}

wait_for_frontend_workflow() {
  local repo since_epoch deadline run_json selected status conclusion
  repo="$(github_repo_slug)"
  since_epoch="$(($(date +%s) - 120))"
  deadline="$(($(date +%s) + WORKFLOW_WAIT_SECONDS))"
  log "waiting for workflow run (poll every ${WORKFLOW_POLL_SECONDS}s, give up after ${WORKFLOW_WAIT_SECONDS}s)…"
  while [[ "$(date +%s)" -lt "$deadline" ]]; do
    run_json="$(mktemp)"
    if github_api GET "/actions/workflows/${FRONTEND_WORKFLOW}/runs?event=workflow_dispatch&per_page=5" \
      >"$run_json"; then
      selected="$(SINCE="$since_epoch" python3 - "$run_json" <<'PY'
import json, os, sys
from datetime import datetime, timezone
since = int(os.environ["SINCE"])
with open(sys.argv[1], encoding="utf-8") as f:
    payload = json.load(f)
best = None
for run in payload.get("workflow_runs") or []:
    created = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    ).timestamp()
    if created < since:
        continue
    if best is None or run["id"] > best["id"]:
        best = run
if not best:
    raise SystemExit(0)
print(best["id"])
print(best.get("status") or "")
print(best.get("conclusion") or "")
PY
)" || true
      if [[ -n "$selected" ]]; then
        local run_id
        run_id="$(printf '%s\n' "$selected" | sed -n '1p')"
        status="$(printf '%s\n' "$selected" | sed -n '2p')"
        conclusion="$(printf '%s\n' "$selected" | sed -n '3p')"
        log "run $run_id status=$status conclusion=${conclusion:-pending}"
        if [[ "$status" == "completed" ]]; then
          rm -f "$run_json"
          [[ "$conclusion" == "success" ]] || die "frontend workflow run $run_id failed (conclusion=$conclusion)"
          printf '%s\n' "$run_id"
          return 0
        fi
      else
        log "run not listed yet…"
      fi
    else
      log "could not list workflow runs yet…"
    fi
    rm -f "$run_json"
    sleep "$WORKFLOW_POLL_SECONDS"
  done
  die "timed out waiting for frontend workflow after ${WORKFLOW_WAIT_SECONDS}s"
}

download_and_install_next_artifact() {
  local run_id="$1"
  # Strip any accidental whitespace/newlines from command substitution
  run_id="$(printf '%s' "$run_id" | tr -d '[:space:]')"
  [[ "$run_id" =~ ^[0-9]+$ ]] || die "invalid workflow run id: [$run_id]"
  local repo artifacts_json artifact_id zip_path extract_dir next_src
  repo="$(github_repo_slug)"
  mkdir -p "$ARTIFACT_CACHE_DIR"
  artifacts_json="$(mktemp)"
  github_api GET "/actions/runs/${run_id}/artifacts" >"$artifacts_json"
  artifact_id="$(PREFIX="$NEXT_ARTIFACT_PREFIX" python3 - "$artifacts_json" <<'PY'
import json, os, sys
prefix = os.environ["PREFIX"]
with open(sys.argv[1], encoding="utf-8") as f:
    payload = json.load(f)
arts = payload.get("artifacts") or []
match = [a for a in arts if a.get("name", "").startswith(prefix) and not a.get("expired")]
if not match:
    raise SystemExit("no matching artifact")
match.sort(key=lambda a: a["id"], reverse=True)
print(match[0]["id"])
print(match[0]["name"], file=sys.stderr)
PY
)" || die "no artifact named ${NEXT_ARTIFACT_PREFIX}* on run $run_id"
  log "downloading artifact id=$artifact_id"
  zip_path="$ARTIFACT_CACHE_DIR/next-${run_id}.zip"
  curl -fsSL \
    -H "Authorization: Bearer ${SIMS_GIT_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    -o "$zip_path" \
    "https://api.github.com/repos/${repo}/actions/artifacts/${artifact_id}/zip"
  [[ -s "$zip_path" ]] || die "downloaded artifact zip is empty"
  extract_dir="$ARTIFACT_CACHE_DIR/extract-${run_id}"
  rm -rf "$extract_dir"
  mkdir -p "$extract_dir"
  command -v unzip >/dev/null 2>&1 || die "unzip is required to extract the .next artifact"
  unzip -q -o "$zip_path" -d "$extract_dir"
  if [[ -f "$extract_dir/BUILD_ID" || -d "$extract_dir/server" ]]; then
    next_src="$extract_dir"
  elif [[ -d "$extract_dir/.next" ]]; then
    next_src="$extract_dir/.next"
  else
    # single top-level dir from zip
    next_src="$(find "$extract_dir" -mindepth 1 -maxdepth 1 -type d | head -1)"
  fi
  [[ -n "$next_src" && -d "$next_src" ]] || die "could not locate .next contents in artifact"
  [[ -f "$next_src/BUILD_ID" ]] || die "artifact missing BUILD_ID (not a Next build?): $next_src"
  if [[ -d "$FRONTEND_DIR/.next" ]]; then
    mv "$FRONTEND_DIR/.next" "$FRONTEND_DIR/.next.bak.$(date +%Y%m%d%H%M%S)"
  fi
  mkdir -p "$FRONTEND_DIR"
  cp -a "$next_src" "$FRONTEND_DIR/.next"
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$FRONTEND_DIR/.next"
  log "installed .next from artifact (BUILD_ID=$(cat "$FRONTEND_DIR/.next/BUILD_ID"))"
  prepare_frontend_standalone
  rm -f "$artifacts_json"
}

prepare_frontend_standalone() {
  local stand="$FRONTEND_DIR/.next/standalone"
  [[ -f "$stand/server.js" ]] || die "missing $stand/server.js (build must use output: standalone)"
  log "wiring public + .next/static into standalone server"
  rm -rf "$stand/public" "$stand/.next/static"
  mkdir -p "$stand/.next"
  if [[ -d "$FRONTEND_DIR/public" ]]; then
    cp -a "$FRONTEND_DIR/public" "$stand/public"
  else
    mkdir -p "$stand/public"
  fi
  [[ -d "$FRONTEND_DIR/.next/static" ]] || die "missing $FRONTEND_DIR/.next/static"
  cp -a "$FRONTEND_DIR/.next/static" "$stand/.next/static"
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$stand"
}


frontend_path_env() {
  # Prefer the resolved Node 24 bin dir; keep system bins as fallbacks.
  # Do not rely on login-shell PATH — profiles often clobber this.
  printf '%s\n' "${FRONTEND_NODE_BIN_DIR}:/usr/local/bin:/usr/bin:/bin"
}

frontend_npm() {
  printf '%s\n' "${FRONTEND_NODE_BIN_DIR}/npm"
}

frontend_node() {
  printf '%s\n' "${FRONTEND_NODE_BIN_DIR}/node"
}

# Run a non-login shell as RUNTIME_USER so /etc/profile and ~/.bashrc cannot
# rewrite PATH and pick up a broken system npm (seen as: env: 'npm': Permission denied).
run_frontend_user() {
  local path_env
  path_env="$(frontend_path_env)"
  run_as_user "$RUNTIME_USER" env -i \
    PATH="$path_env" \
    HOME="$(getent passwd "$RUNTIME_USER" 2>/dev/null | cut -d: -f6 || printf '/tmp')" \
    LANG="${LANG:-C.UTF-8}" \
    NPM_CONFIG_CACHE="$NPM_CONFIG_CACHE" \
    "$@"
}

frontend_bin_dir_usable() {
  local bin_dir="$1"
  [[ -x "$bin_dir/node" && -x "$bin_dir/npm" ]] || return 1
  # Must actually run as RUNTIME_USER — test -x is not enough when parents are
  # mode 700 (/root/.nvm) or when npm's #!/usr/bin/env node fails.
  local node_ver npm_ver
  node_ver="$(
    run_as_user "$RUNTIME_USER" env -i PATH="$bin_dir:/usr/bin:/bin" \
      "$bin_dir/node" -v 2>/dev/null | sed 's/^v//' || true
  )"
  npm_ver="$(
    run_as_user "$RUNTIME_USER" env -i PATH="$bin_dir:/usr/bin:/bin" \
      "$bin_dir/npm" -v 2>/dev/null || true
  )"
  [[ "$node_ver" == "$REQUIRED_NODE_VERSION" ]] || return 1
  [[ "$npm_ver" == "$REQUIRED_NPM_VERSION" ]] || return 1
  return 0
}

discover_frontend_node_bin_dir() {
  local candidates=()
  local d home ver="$REQUIRED_NODE_VERSION"

  if [[ -n "${SIMS_NODE_BIN_DIR:-}" ]]; then
    candidates+=("${SIMS_NODE_BIN_DIR}")
  fi
  candidates+=(
    "${NODE_INSTALL_PREFIX}/v${ver}/bin"
    "/usr/local/bin"
    "/opt/node/bin"
    "/opt/nodejs/bin"
    "/usr/local/nvm/versions/node/v${ver}/bin"
    "/opt/nvm/versions/node/v${ver}/bin"
    "$ROOT/.nvm/versions/node/v${ver}/bin"
  )
  for home in /root "$(getent passwd "$RUNTIME_USER" 2>/dev/null | cut -d: -f6)" "$HOME"; do
    [[ -n "$home" ]] || continue
    candidates+=("$home/.nvm/versions/node/v${ver}/bin")
  done

  for d in "${candidates[@]}"; do
    if frontend_bin_dir_usable "$d"; then
      printf '%s\n' "$d"
      return 0
    fi
  done
  return 1
}

node_dist_arch() {
  case "$(uname -m)" in
    x86_64 | amd64) printf 'x64\n' ;;
    aarch64 | arm64) printf 'arm64\n' ;;
    *) die "unsupported CPU arch for Node install: $(uname -m) (need x86_64 or arm64)" ;;
  esac
}

install_frontend_toolchain() {
  local ver="$REQUIRED_NODE_VERSION"
  local prefix="${NODE_INSTALL_PREFIX}/v${ver}"
  local arch tarball url tmp expected actual
  arch="$(node_dist_arch)"
  tarball="node-v${ver}-linux-${arch}.tar.xz"
  url="https://nodejs.org/dist/v${ver}/${tarball}"

  command -v curl >/dev/null 2>&1 || die "curl is required to download Node ${ver}"
  command -v tar >/dev/null 2>&1 || die "tar is required to install Node ${ver}"
  [[ "$(id -u)" -eq 0 ]] || die "installing Node under ${NODE_INSTALL_PREFIX} requires root"

  tmp="$(mktemp -d "${TMPDIR:-/tmp}/sims-node.XXXXXX")"
  # shellcheck disable=SC2064
  trap 'rm -rf "'"$tmp"'"' RETURN

  log "downloading Node ${ver} (${arch}) from nodejs.org"
  curl -fsSL "$url" -o "$tmp/$tarball"
  if command -v sha256sum >/dev/null 2>&1; then
    expected="$(curl -fsSL "https://nodejs.org/dist/v${ver}/SHASUMS256.txt" \
      | awk -v f="$tarball" '$2 == f { print $1; exit }')"
    [[ -n "$expected" ]] || die "could not find SHA256 for $tarball"
    actual="$(sha256sum "$tmp/$tarball" | awk '{ print $1 }')"
    [[ "$actual" == "$expected" ]] || die "Node tarball checksum mismatch (got $actual, want $expected)"
  fi

  log "installing Node ${ver} into $prefix (readable by $RUNTIME_USER)"
  mkdir -p "$NODE_INSTALL_PREFIX"
  # Parent dirs must be traversable by the runtime user.
  chmod a+rx "$NODE_INSTALL_PREFIX" 2>/dev/null || true
  chmod a+rx /opt 2>/dev/null || true
  rm -rf "$prefix"
  tar -xJf "$tmp/$tarball" -C "$tmp"
  mv "$tmp/node-v${ver}-linux-${arch}" "$prefix"
  chmod -R a+rX "$prefix"
  rm -rf "$tmp"
  trap - RETURN

  [[ -x "$prefix/bin/node" ]] || die "Node install missing $prefix/bin/node"
  log "upgrading bundled npm to ${REQUIRED_NPM_VERSION}"
  PATH="$prefix/bin:/usr/bin:/bin" \
    "$prefix/bin/npm" install -g "npm@${REQUIRED_NPM_VERSION}" \
    || die "failed to install npm@${REQUIRED_NPM_VERSION}"
  chmod -R a+rX "$prefix"

  frontend_bin_dir_usable "$prefix/bin" \
    || die "Node install at $prefix/bin is not usable by $RUNTIME_USER (node $("$prefix/bin/node" -v), npm $("$prefix/bin/npm" -v))"
  FRONTEND_NODE_BIN_DIR="$prefix/bin"
}

require_frontend_toolchain() {
  local bin_dir node_ver npm_ver
  if bin_dir="$(discover_frontend_node_bin_dir)"; then
    FRONTEND_NODE_BIN_DIR="$bin_dir"
  else
    log "Node ${REQUIRED_NODE_VERSION} + npm ${REQUIRED_NPM_VERSION} not found for $RUNTIME_USER; installing"
    install_frontend_toolchain
  fi

  # Verify as RUNTIME_USER (root can often see nvm installs apache cannot run).
  node_ver="$(
    run_as_user "$RUNTIME_USER" env -i PATH="$(frontend_path_env)" \
      "$(frontend_node)" -v | sed 's/^v//'
  )"
  npm_ver="$(
    run_as_user "$RUNTIME_USER" env -i PATH="$(frontend_path_env)" \
      "$(frontend_npm)" -v
  )"
  [[ "$node_ver" == "$REQUIRED_NODE_VERSION" && "$npm_ver" == "$REQUIRED_NPM_VERSION" ]] \
    || die "frontend toolchain mismatch after setup: node v${node_ver} / npm ${npm_ver} at $FRONTEND_NODE_BIN_DIR"
  log "frontend toolchain: node v${node_ver}, npm ${npm_ver} ($FRONTEND_NODE_BIN_DIR)"
}

install_frontend_runtime_deps() {
  require_frontend_toolchain
  mkdir -p "$NPM_CONFIG_CACHE"
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$NPM_CONFIG_CACHE" 2>/dev/null || true
  # Keep frontend owned by apache (or configured runtime user) so npm ci and
  # the web server can read/write; root-owned leftovers from manual installs break npm.
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$FRONTEND_DIR"
  log "installing frontend runtime dependencies (npm ci --omit=dev) as $RUNTIME_USER"
  run_frontend_user bash -c \
    "cd '$FRONTEND_DIR' && set -a && source '$CONFIG' && set +a && '$(frontend_npm)' ci --omit=dev"
  [[ -d "$FRONTEND_DIR/node_modules/next" ]] || die "frontend node_modules/next missing after npm ci"
  # next start loads next.config.*; a .ts config forces SWC (broken on glibc 2.28).
  if [[ -f "$FRONTEND_DIR/next.config.ts" && ! -f "$FRONTEND_DIR/next.config.mjs" && ! -f "$FRONTEND_DIR/next.config.js" ]]; then
    log "WARNING: next.config.ts present — convert to next.config.mjs so next start does not need SWC"
  fi
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$FRONTEND_DIR"
}

build_frontend_local() {
  require_frontend_toolchain
  log "building frontend on host ($("$(frontend_node)" --version), npm $("$(frontend_npm)" --version))"
  local api_url app_origin
  api_url="$(frontend_public_api_url)"
  app_origin="$(frontend_public_app_origin)"
  log "  NEXT_PUBLIC_API_URL=$api_url"
  log "  NEXT_PUBLIC_APP_ORIGIN=$app_origin"
  mkdir -p "$NPM_CONFIG_CACHE"
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$NPM_CONFIG_CACHE" 2>/dev/null || true
  # Keep frontend owned by apache (or configured runtime user) so npm and the
  # web server can read/write; root-owned leftovers from manual installs break npm.
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$FRONTEND_DIR"
  log "installing frontend dependencies (npm ci)"
  run_frontend_user bash -c \
    "cd '$FRONTEND_DIR' && set -a && source '$CONFIG' && set +a && env -u NODE_ENV '$(frontend_npm)' ci"
  log "building frontend (npm run build)"
  run_frontend_user bash -c \
    "cd '$FRONTEND_DIR' && set -a && source '$CONFIG' && set +a && \
     export NODE_ENV=production \
       NEXT_PUBLIC_API_URL='$api_url' \
       NEXT_PUBLIC_APP_ORIGIN='$app_origin' && \
     '$(frontend_npm)' run build"
  [[ -d "$FRONTEND_DIR/.next" ]] || die "frontend build output missing: $FRONTEND_DIR/.next"
  prepare_frontend_standalone
}

build_frontend() {
  if [[ "$FRONTEND_GITHUB_ARTIFACT" -eq 1 ]]; then
    local run_id
    prompt_git_credentials
    dispatch_frontend_workflow
    run_id="$(wait_for_frontend_workflow)"
    download_and_install_next_artifact "$run_id"
    install_frontend_runtime_deps
    [[ -d "$FRONTEND_DIR/.next" ]] || die "frontend .next missing after artifact install"
    return 0
  fi
  build_frontend_local
}

fix_ownership() {
  log "ensuring runtime tree is owned by $RUNTIME_USER"
  chown -R "$RUNTIME_USER:$RUNTIME_USER" "$ROOT"
}

POS_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-pull) DO_PULL=0 ;;
    --skip-frontend) DO_FRONTEND=0 ;;
    --skip-backend) DO_BACKEND=0 ;;
    --no-restart) DO_RESTART=0 ;;
    --sync-units) DO_SYNC_UNITS=1 ;;
    --frontend-github-artifact) FRONTEND_GITHUB_ARTIFACT=1 ;;
    --frontend-local-build) FRONTEND_GITHUB_ARTIFACT=0 ;;
    -h | --help)
      usage
      exit 0
      ;;
    -*)
      die "unknown argument: $1 (try --help)"
      ;;
    *)
      POS_ARGS+=("$1")
      ;;
  esac
  shift
done

# Headless: ./deploy.sh <branch> <username> <password-or-token> [flags...]
# Sets branch + credentials and skips interactive prompts. Partial args error.
if [[ ${#POS_ARGS[@]} -eq 3 ]]; then
  BRANCH="${POS_ARGS[0]}"
  SIMS_GIT_USERNAME="${POS_ARGS[1]}"
  SIMS_GIT_TOKEN="${POS_ARGS[2]}"
  export SIMS_GIT_USERNAME SIMS_GIT_TOKEN
  log "headless mode: branch=$BRANCH user=$SIMS_GIT_USERNAME"
elif [[ ${#POS_ARGS[@]} -gt 0 ]]; then
  die "headless mode needs exactly 3 args: <branch> <username> <password-or-token> (got ${#POS_ARGS[@]}; try --help)"
fi

require_root
require_runtime_user
load_config

# Collect GitHub credentials once for pull + Actions artifact steps.
# Skipped automatically when username/token came from positional args or env.
if [[ "$DO_PULL" -eq 1 || ( "$DO_FRONTEND" -eq 1 && "$FRONTEND_GITHUB_ARTIFACT" -eq 1 ) ]]; then
  prompt_git_credentials
fi

if [[ "$DO_RESTART" -eq 1 ]]; then
  stop_services
fi

if [[ "$DO_PULL" -eq 1 ]]; then
  pull_latest
fi

if [[ "$DO_SYNC_UNITS" -eq 1 ]]; then
  sync_systemd_units
fi

if [[ "$DO_BACKEND" -eq 1 ]]; then
  build_backend
  run_migrations
fi

if [[ "$DO_FRONTEND" -eq 1 ]]; then
  build_frontend
fi

fix_ownership

if [[ "$DO_RESTART" -eq 1 ]]; then
  start_services
  verify_services
fi

log "deploy complete"
