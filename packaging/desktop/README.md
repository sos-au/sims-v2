# SIMS desktop package

SIMS runs on one computer with no Docker, Python or Node installation. The package
holds the application. Your data lives in a separate data folder that upgrades never
touch.

Commands below are for Windows. macOS uses `start-sims.command`, `stop-sims.command`
and `~/Library/Application Support/SIMS` in place of `%LOCALAPPDATA%\SIMS`.

## Package contents

| Path | Purpose |
|---|---|
| `start-sims.cmd` | Starts SIMS and opens it in the browser. |
| `stop-sims.cmd` | Stops SIMS and saves pending database writes. |
| `backend\sims-backend.exe` | Application server, database migrations, backup and restore. |
| `backend\sims-config.env` | Your state's settings, shipped with every setting commented out. See [State configuration](#state-configuration). |
| `frontend\` | Web interface. |
| `node\` | Runtime for the web interface. |
| `docs\` | This guide and `UPGRADE.md`. |

Replace the whole package folder to upgrade. Do not store your own files in it apart
from `backend\sims-config.env`.

## Start SIMS

Double-click `start-sims.cmd`. It:

1. Creates the data folder `%LOCALAPPDATA%\SIMS` on first run.
2. Copies `backend\sims-config.env` into the data folder, when that file has at least
   one setting in use. A file with every setting commented out is not copied.
3. Refuses to start if SIMS is already running or another start or stop is in
   progress.
4. Starts the server on `http://127.0.0.1:8000`. On first run, and after an upgrade,
   the server backs up the database and then updates its structure before it accepts
   requests.
5. Waits up to 60 seconds for the server, then starts the web interface on port `3000`
   and waits up to 60 seconds for it.
6. Opens `http://localhost:3000` in the default browser.

The window closes when the script ends, including after a failure. To read a failure
message, open Command Prompt in the package folder and run `start-sims.cmd` there.
Both ports listen on every network connection of this computer. On a laptop, allow
SIMS through Windows Defender Firewall for private networks only. To let other
computers use SIMS, see [Serve other computers](#serve-other-computers).

## Stop SIMS

Double-click `stop-sims.cmd` before shutting down, upgrading, backing up or restoring.
It:

1. Stops only the server and web interface that `start-sims.cmd` started. It checks
   each process ID against its recorded start time, so it never ends an unrelated
   program.
2. Confirms that no SIMS process is left running.
3. Writes pending database changes into `sims.db` (SQLite checkpoint) and checks the
   database.

`SIMS stopped and SQLite checkpoint completed.` means the data is safe to copy or back
up. Any other message names the step that failed; read the log before restarting.

Closing the browser does not stop SIMS.

## Data folder

Everything you must keep is in `%LOCALAPPDATA%\SIMS`. Paste that path into File
Explorer's address bar to open it.

| Path | Contents |
|---|---|
| `sims.db` | Database. `sims.db-wal` and `sims.db-shm` may appear beside it while SIMS runs; never delete them by hand. |
| `media\` | Photos and uploaded documents. |
| `backups\` | Verified backups, `sims-backup-<date-time>.zip`. The last five are kept. |
| `logs\` | `sims-backend.log` (server) and `frontend.log` (web interface). |
| `sims-config.env` | Copy of `backend\sims-config.env`, refreshed on every start. |
| `.env` | Optional settings for this computer only. Overrides `sims-config.env`. |
| `backend.pid`, `frontend.pid`, `startup.lock` | Used by the start and stop scripts while SIMS runs. |

To keep data somewhere else, set the `SIMS_DATA_DIR` environment variable to an
absolute path before starting. Every start and stop must use the same value.

Back up by stopping SIMS and running `backend\sims-backend.exe --backup` from the
package folder. `UPGRADE.md` covers backup, restore, upgrade and rollback.

## State configuration

`backend\sims-config.env` holds settings that apply to every computer in a state.
It is a plain text file with one `NAME=value` setting per line. Lines starting with
`#` are comments and are ignored. Each package ships the file with every setting
commented out and a comment explaining each one; delete the `# ` in front of a
setting to use it.

| Setting | Use | Without it |
|---|---|---|
| `PUBLIC_APP_ORIGIN` | Address printed in ID-card QR codes. | `http://localhost:3000` |
| `ALLOWED_ORIGINS` | Address users open SIMS at, when it serves other computers. Saves from any other address are refused. | `http://localhost:3000` |
| `TRUSTED_PROXY_IPS` | Set to `127.0.0.1` when a reverse proxy on this computer serves other computers. | Not set |
| `LOG_LEVEL` | Detail written to `logs\sims-backend.log`: `DEBUG`, `INFO`, `WARNING` or `ERROR`. Use `DEBUG` only while you investigate a problem. Any other value, or a blank one, stops SIMS from starting, and the log says why. | `INFO` |

A single PC needs none of them, apart from `PUBLIC_APP_ORIGIN` for cards that other
devices scan:

```text
PUBLIC_APP_ORIGIN=https://vic.sims.example.org
```

### What `PUBLIC_APP_ORIGIN` does

Every ID card carries a QR code containing a link:

```text
<PUBLIC_APP_ORIGIN>/check-in?token=<card token>
```

A phone or kiosk scanner opens that link to check the sevadar in. The origin must be
an address those devices can reach. Without the file, the origin is
`http://localhost:3000`, which only the computer running SIMS can open. Cards printed
with it fail when scanned on any other device.

The value is an origin only:

- Scheme and host, with an optional port: `https://vic.sims.example.org` or
  `https://sims.example.org:8443`.
- No path, query or `#`. A trailing `/` is removed.
- Use `https://` for any address other devices open.

An invalid value stops the server from starting; see `logs\sims-backend.log`.

### Set or change the value

1. Run `stop-sims.cmd`.
2. Open `backend\sims-config.env` in the package folder with Notepad.
3. Delete the `# ` in front of `PUBLIC_APP_ORIGIN=` and set your address. Save with
   encoding **UTF-8**, not "UTF-8 with BOM": SIMS ignores the first line of a file
   saved with a BOM.
4. Run `start-sims.cmd`.
5. Print one test card and scan it with a phone. The phone must open the SIMS check-in
   page at your address.

Edit the file in the package folder, not the copy in the data folder: every start
overwrites the data-folder copy.

### What happens on upgrade

A new package carries a fresh `backend\sims-config.env` with every setting commented
out. Start does not copy it, so the copy in the data folder keeps your values and
cards stay correct after the upgrade. You do not need to edit the new package. To
change a value later, set every line you use in the new package's file, because start
then replaces the whole data-folder copy with it.

### Override on one computer

Add `PUBLIC_APP_ORIGIN=...` to `%LOCALAPPDATA%\SIMS\.env`. It wins over
`sims-config.env` on that computer only.

### Return to the default

Comment out every setting in `backend\sims-config.env`, delete
`%LOCALAPPDATA%\SIMS\sims-config.env`, and remove any `PUBLIC_APP_ORIGIN` line from
`%LOCALAPPDATA%\SIMS\.env`. Commenting out the package file alone leaves the
data-folder copy in use.

### Cards already printed

A card keeps the link it was printed with. Changing `PUBLIC_APP_ORIGIN` affects new
cards only. Reprint cards that carry an address their scanners cannot reach.

## Serve other computers

SIMS can run on a Windows server that other computers open in their browser. SIMS
listens on every network connection of the computer it runs on.

### Direct, without HTTPS

Traffic is **not encrypted**: anyone on the same network can read passwords and
personal data. Use this only on a network you trust.

1. Run `stop-sims.cmd`.
2. In `backend\sims-config.env`, delete the `# ` in front of all three settings and
   use the server's name or IP address:

   ```text
   PUBLIC_APP_ORIGIN=http://192.168.1.50:3000
   ALLOWED_ORIGINS=http://192.168.1.50:3000
   TRUSTED_PROXY_IPS=127.0.0.1
   ```

3. Run `start-sims.cmd`. When Windows Defender Firewall asks about `node.exe` and
   `sims-backend.exe`, allow **private networks** only.
4. From another computer, open `http://192.168.1.50:3000`, sign in, save one change,
   then print and scan one test card.

On the server itself, also open `http://192.168.1.50:3000`. Saves from
`http://localhost:3000` are refused because that address is not in `ALLOWED_ORIGINS`.

### With HTTPS (recommended)

A reverse proxy on the same server receives HTTPS connections from the network and
passes them to SIMS, so passwords and personal data are encrypted.

You need:

- A hostname, such as `sims-mel.sosau.org`, that resolves to the server's network
  address for every user's computer.
- A reverse proxy with a trusted HTTPS certificate for that hostname. The steps below
  use Caddy for Windows, which obtains and renews certificates itself. A server that
  the internet cannot reach needs Caddy's DNS-challenge setup; ask your IT contact.

Steps:

1. Run `stop-sims.cmd`.
2. In `backend\sims-config.env`, delete the `# ` in front of all three settings and
   use your hostname:

   ```text
   PUBLIC_APP_ORIGIN=https://sims-mel.sosau.org
   ALLOWED_ORIGINS=https://sims-mel.sosau.org
   TRUSTED_PROXY_IPS=127.0.0.1
   ```

3. Install Caddy and give it this `Caddyfile`:

   ```text
   sims-mel.sosau.org {
   	handle /api/* {
   		reverse_proxy 127.0.0.1:8000
   	}
   	handle {
   		reverse_proxy 127.0.0.1:3000
   	}
   }
   ```

   `/api` goes straight to the SIMS server program so it sees each user's own
   address. Login throttling relies on that.
4. In Windows Defender Firewall, allow inbound TCP ports `80` and `443`. When Windows
   asks about `node.exe` and `sims-backend.exe`, choose **Cancel**, so ports `3000`
   and `8000` stay closed and users can only reach SIMS through HTTPS.
5. Run `start-sims.cmd`, then start Caddy.
6. From another computer, open `https://sims-mel.sosau.org`, sign in, save one
   change, then print and scan one test card.

Use the HTTPS address on the server too. With `ALLOWED_ORIGINS` set to the HTTPS
address only, saves from `http://localhost:3000` are refused, and sign-in cookies are
sent over HTTPS only.

## Troubleshooting

| Symptom | Check |
|---|---|
| `SIMS backend is already running.` | SIMS is already open; use `http://localhost:3000`, or run `stop-sims.cmd` first. |
| `SIMS startup is already in progress.` | Wait for the other start to finish. If none is running, run `stop-sims.cmd`, then start again. |
| `SIMS backend did not become ready.` | Read `logs\sims-backend.log`. Migration and configuration errors appear there. |
| `SIMS could not copy backend\sims-config.env ...` | The data folder is read-only or full, or the file is open in another program. |
| Scanned card opens `localhost` | The card was printed without `PUBLIC_APP_ORIGIN`. Set it, then reprint the card. |
| New cards still show the old address | Restart SIMS after editing. Check the file encoding is UTF-8 without BOM, and that `%LOCALAPPDATA%\SIMS\.env` does not override the value. |
| Scanned card does not open | The scanning device cannot reach the address in `PUBLIC_APP_ORIGIN`. Check its network and DNS. |
| Other computers can sign in, but saving signs them out | `ALLOWED_ORIGINS` does not exactly match the address in their browser, including `https://` and any port. |
| One user's failed sign-ins lock out every user | `TRUSTED_PROXY_IPS=127.0.0.1` is missing, or Caddy sends `/api` through port `3000` instead of straight to `8000`. |
| Other computers cannot open SIMS at all | Check DNS for the hostname, the firewall rules, and that Caddy is running. |

Send `logs\sims-backend.log` and `logs\frontend.log` when reporting a problem.
