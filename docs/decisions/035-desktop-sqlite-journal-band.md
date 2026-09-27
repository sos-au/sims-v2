# Decision 035: One desktop SQLite journal band for every target

Status: Accepted
Date: 2026-09-25
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA, Product
Amends: [Decision 023](023-stable-dependency-baseline-and-upgrade-governance.md) —
the clause "Native packages use WAL with SQLite `3.51.3+`; Windows packages may
use rollback journal mode with SQLite `3.50.4` to `3.51.2`", which grants the
rollback fallback to Windows alone.
Approval evidence: accepted by the Lead developer on 2026-09-25, on the
diagnostic evidence recorded below, after macOS packaging was found unbuildable
on every available runner. Sign-off from the named approvers is not separately
recorded and remains outstanding.

## Decision Requested

Decision 023 allows a rollback-journal fallback for Windows packages and holds
every other native package to WAL. No macOS runner can satisfy that, so macOS
packages cannot be built at all. Extend the same version band to every target.

## Problem

The build host's SQLite is the SQLite a desktop package ships, because
PyInstaller bundles the interpreter's own copy. What the runners actually offer:

| Runner | SQLite | Under Decision 023 |
|---|---|---|
| `windows-2022` | 3.50.4 | builds, rollback journal |
| `macos-14`, `macos-13` | 3.50.4 | refused |

Those macOS labels were retired by GitHub shortly afterwards and replaced with
`macos-15` and `macos-15-intel`. The versions above are what was measured at the
time; the replacements have not been measured, and if either carries `3.51.3` or
newer that target gains WAL on its own.

Two diagnostic runs established why macOS cannot simply be raised to the WAL
floor:

- The python.org framework build compiles SQLite **statically** into
  `_sqlite3.cpython-314-darwin.so`. `otool -L` lists only `libSystem.B.dylib`,
  and `/usr/lib/libsqlite3.dylib` is absent. There is no library to replace.
- uv's managed interpreters carry SQLite 3.53.1, above the WAL floor, but link
  it into the interpreter binary itself and offer no 3.14.7 build for macOS.
  Adopting one would break the exact Python pin in Decision 023.

Raising macOS to WAL therefore requires rebuilding the `_sqlite3` extension or
CPython itself. That work is worth doing and is not in scope here.

## Proposed Direction

- One version band applies to every desktop target:
  - below `3.50.4` — refuse to build;
  - `3.50.4` to `3.51.2` — build with the rollback journal;
  - `3.51.3` and above — build with WAL.
- Windows behaviour is unchanged at every version.
- macOS gains the rollback fallback it previously lacked.
- The pinned SQLite for the backend image stays exactly `3.53.4`. This record
  does not touch it.

## Consequences

- macOS packages become buildable, shipping the rollback journal until the
  runner's SQLite reaches `3.51.3`.
- Windows packages build on `3.53.4` and ship WAL, so the two platforms run
  different journal modes until macOS is raised. That is a deliberate, temporary
  asymmetry, not an oversight.
- Two places where the implementation was **stricter** than Decision 023 are
  corrected rather than loosened:
  - non-Windows targets previously required the pinned version *exactly*, so
    `3.51.3` to `3.53.3` were refused despite Decision 023 admitting them;
  - any SQLite *newer* than the pin was also refused, so a runner image upgrade
    would have broken packaging silently.
- Rollback journal means writers block readers and writes are slower. On a
  single-operator desktop install this is tolerable; it is not equivalent to WAL.

## Alternatives Considered

- **Leave Decision 023 unchanged.** Honest to the existing record, but macOS
  packaging stays impossible with no date for a fix. Rejected.
- **Rebuild the `_sqlite3` extension against the pinned SQLite.** Gives macOS
  WAL and exact alignment with the image. Preferred end state, but it is a day
  or more of work and blocks macOS packages meanwhile. Deferred, not rejected.
- **Adopt uv's managed interpreter.** Yields WAL through SQLite 3.53.1 with no
  compilation, but breaks Decision 023's exact Python `3.14.7` pin and would put
  the two platforms on different interpreters. Rejected.
- **Relax only the WAL floor, not the rollback band.** Matches Decision 023's
  wording, but macOS runners sit at 3.50.4 and would still be refused. Rejected
  as not solving the problem.

## Migration Impact

- No schema, migration or API change. Packaging policy only.
- No change for anyone running a Windows package.
- macOS packages ship with a `-journal` sidecar rather than `-wal` and `-shm`.
  Operator upgrade notes should say so once macOS packages are distributed.
- When macOS later reaches `3.51.3`, its packages switch to WAL. Existing macOS
  databases convert on first write, so that transition needs its own operator
  note at the time.

## Open Questions

- Which route raises macOS to WAL: rebuilding the `_sqlite3` extension, or
  building CPython from source? Not decided here.
- Should the pinned SQLite version, now recorded in `apps/backend/Dockerfile`
  and both packaging workflows, be enforced by a drift check rather than by
  comments?

## Status of Implementation

Implemented on branch `fix/windows-sqlite-3534` alongside the Windows alignment
work: `sqlite_journal_policy` applies one band to all targets, and the runtime
check reports the real floor. Tests cover the macOS rollback case and the
newer-than-pinned case. Unmerged at the time of acceptance.
