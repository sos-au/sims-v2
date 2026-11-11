# SIMS desktop packaging

SIMS desktop packages contain:

- PyInstaller backend executable.
- Next.js standalone frontend.
- Pinned Node `24.18.0` runtime.
- Explicit start and stop launchers.
- Migration runner and verified pre-migration backup.
- Release metadata, CycloneDX SBOM, checksums and provenance.

Docker Compose remains development/server packaging. Desktop packages use local SQLite
and local media storage. They do not require Docker, uv or Node on operator machines.

## Supported paths

- Windows data root: `%LOCALAPPDATA%\SIMS`
- macOS data root: `~/Library/Application Support/SIMS`
- Override for controlled testing: absolute `SIMS_DATA_DIR` only.

The replaceable package never stores the database or media folder. Source development
continues to use `apps/backend/.local` and `apps/backend/uploads`.

## State configuration

ID-card QR codes encode `PUBLIC_APP_ORIGIN/check-in?token=...`. Without configuration the
origin is `http://localhost:3000`, which only the machine running SIMS can open.

Each state sets its origin in `backend/sims-config.env`, beside `sims-backend.exe`:

```text
PUBLIC_APP_ORIGIN=https://vic.sims.example.org
```

- The value is an absolute origin: scheme and host, optional port, no path.
- The build writes the file with every setting commented out. The start launcher copies
  it into the data root on every start when at least one setting is active, so an
  untouched file in a new package keeps the values already in the data root.
- A `.env` in the data root overrides `sims-config.env` for a single machine.
- Cards already printed keep the origin they were printed with.

Backend and frontend listen on `0.0.0.0` ([Decision 039](../docs/decisions/039-desktop-package-lan-server.md));
launcher readiness checks and the browser launch still connect through `127.0.0.1` and
`localhost`, because Windows refuses connections to `0.0.0.0`. A package serving other
computers also sets `ALLOWED_ORIGINS` to the address users open and
`TRUSTED_PROXY_IPS=127.0.0.1`. Users open `http://<server>:3000` directly, unencrypted,
or a reverse proxy on the same host terminates HTTPS and routes `/api/*` to
`127.0.0.1:8000` and everything else to `127.0.0.1:3000`. The frontend calls `/api` on
its own origin; the packaged Next server forwards it to the backend when no proxy does.
`packaging/desktop/README.md` ships the operator steps in each package's `docs/`.

## Development package

Build on the target operating system. PyInstaller and Node do not cross-compile in this
workflow. The builder requires Node `24.18.0` and npm `12.0.1`; it resolves relative
`--output` and `--node-cache` paths from the calling directory before invoking tools.

One SQLite band applies to every target: below `3.50.4` the build is refused, `3.50.4`
to `3.51.2` uses rollback journal mode, and `3.51.3+` uses WAL. Windows CI rebuilds the
interpreter's bundled SQLite to the pinned `3.53.4` and so ships WAL; macOS runners
carry `3.50.4` and ship the rollback journal until their interpreter is rebuilt.

```sh
uv run --project apps/backend --group package --locked python scripts/build_desktop.py \
  --source-sha "$(git rev-parse HEAD)" \
  --version 0.1.0 \
  --target macos-arm64 \
  --output dist/macos-arm64
uv run --project apps/backend --locked python scripts/verify_release_manifest.py \
  dist/macos-arm64/release-manifest.json \
  --commit "$(git rev-parse HEAD)"
```

Development packages are labelled `UNSIGNED-TEST`, expire after seven days and are for
nominated internal testers only. They are not stable release inputs.

The build checks host SQLite before PyInstaller, passes same interpreter to PyInstaller,
then checks SQLite version and journal mode inside packaged backend before migration
validation. Windows CI installs the pinned SQLite over the interpreter's bundled copy;
macOS cannot, because its interpreter links SQLite statically.

Development packages do not include operator documentation by default. Add
`--include-docs` only for packages intended for operators. RC packaging enables this
option; the documentation is not copied into every development package.

The package root is intentionally limited to `backend/`, `frontend/`, `kiosk/`, `node/`,
the start/stop launcher pair and `release-metadata.json`, with optional `docs/`.
`kiosk/` is a copy of `apps/kiosk`, the Raspberry Pi scanner scripts; the launchers do
not run it. `Readme.txt` at the root is a copy of `packaging/desktop/Readme.txt`, the
operator install steps; `docs/` omits it so it ships once. PyInstaller
working and distribution directories are removed before finalisation.

The backend console is a build-time option, not a runtime `console=false` setting.
Packages hide the console by default. Use `--console` for an internal diagnostic build.
Both backend and frontend write logs to the stable data root:

- Windows: `%LOCALAPPDATA%\SIMS\logs\sims-backend.log` and `frontend.log`
- macOS: `~/Library/Application Support/SIMS/logs/sims-backend.log` and `frontend.log`

`start-sims.cmd`/`start-sims.command` starts backend, waits for migrations and health,
starts frontend, waits for frontend health, then opens the browser. The matching stop
 launcher stops both processes, checkpoints WAL data when active, and verifies database
 integrity. SQLite owns WAL and shared-memory sidecar cleanup; do not delete those files directly.

Windows uses `--target windows-x86_64`. macOS Intel uses `--target macos-x86_64`.

## Upgrade and rollback

1. Stop SIMS. Do not copy live SQLite files.
2. Run the packaged backup command or allow launcher migration to create its verified
   pre-migration backup.
3. Confirm the backup archive and its manifest checksum.
4. Install the new package without replacing the data root.
5. Start SIMS. The launcher runs Alembic migrations after backup succeeds.
6. Smoke-test sign-in, a centre-scoped read, one write and media access.
7. For rollback, stop SIMS, install the previous package and restore only from a
   verified pre-upgrade backup. Do not downgrade the database without an approved
   compatibility decision.

The packaged backend records SQLite WAL/SHM sidecars seen before backup. It uses the
SQLite backup API, not raw live-file copying, so committed data is captured safely.
Backup archives include the install secret so restored QR credentials remain valid.
Protect backup archives as credentials and do not distribute them with test packages.

## Release workflow

- `desktop-development.yml` builds unsigned target packages on demand or for approved
  packaging-sensitive changes.
- `desktop-release.yml` builds RC packages from an immutable tag, signs them on the
  native runner, verifies signatures and manifests, and uploads immutable assets.
- `promote_release.py` creates stable promotion metadata from the exact signed RC
  manifest. It never rebuilds package bytes.

Signing is mandatory for RC and stable releases. Until Apple and Microsoft developer
accounts are ready, only the `UNSIGNED-TEST` development exception may be used.

## Required signing checks

Windows: Authenticode-sign both embedded PE files with an RFC 3161 timestamp, then:

```powershell
signtool verify /pa /all /v backend\sims-backend.exe
signtool verify /pa /all /v node\node.exe
```

Release workflow must set protected variable `WINDOWS_SIGNING_CERT_THUMBPRINT` to
trusted certificate thumbprint. Finalisation rejects any other signer.

macOS: import the Developer ID certificate, sign both embedded executables and submit
the final zip with `notarytool`, then:

```sh
codesign --verify --deep --strict backend/sims-backend
codesign --verify --deep --strict node/bin/node
xcrun notarytool history --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
  --password "$APPLE_APP_PASSWORD"
```

The exact signed bytes must pass install, upgrade, migration, rollback and smoke tests
before RC approval. Approval JSON must bind `rc_manifest_sha256` by target name for
all three manifests. Stable promotion reuses those bytes.
