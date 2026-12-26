# SIMS v2 Architecture Baseline

Status: Draft for review
Date: 2026-07-26
Owner: Lead developer

## Outcome

SIMS v2 replace legacy system. Secure, maintainable ops app for Australian centres. Keep required v1 behaviour, keep proven v2 improvements, support centre-scoped work, stay deployable on approved hosted + local environments.

## Goals

- Full v1 functional parity before legacy retirement.
- Keep v2 waitlist + rotation improvements as core workflows.
- Enforce auth, authorisation, privacy, centre isolation at backend boundary.
- Domain mutations in services, scoped reads in selectors.
- Local auth provider-neutral, extensible via adapters.
- Keep auditability, migration reversibility, bounded ops, support evidence.
- Python/FastAPI/SQLModel conventions: PEP 8, strict lint, type checking, test-first.
- Support approved local + hosted DB profiles. No untested dialect claims.
- Canonical headshots + server-rendered PDFs, so client/device fidelity not define stored records.

## Non-goals

- No production deploy this planning phase.
- No broad new product modules before parity scope accepted.
- No auto account linking, role assignment or centre access from external identity claims.
- No offline data-write claim until sync, conflict, revocation, recovery contracts separately specified + tested.
- No compliance, certification, security or availability claim from planned architecture alone.

## System Boundaries

```text
Browser / local operator
         |
         v
TLS reverse proxy / LAN origin
         |
         v
Next.js frontend  ---- typed API client ---->  FastAPI backend
                                                  |
                        +-------------------------+------------------------+
                        |                          |                       |
                    SQLModel/                local/object              bounded
                    SQLAlchemy               storage adapter             jobs
                        |                          |                       |
                  SQLite / MySQL             file metadata + blob       future queue
```

Frontend derived view. Backend own users, roles, centre scope, domain records, documents, audit history, workflow state.

## Module Responsibilities

| Module | Owns | Must not own |
|---|---|---|
| `core` | Settings, database, time, errors, security primitives | Feature business rules. |
| `identity` | Principals, credentials, sessions, authentication adapters, MFA/SSO contracts | Centre roles or domain mutations. |
| `access` | Roles, permissions, centre assignments and all policy resolution | Authentication-provider implementation. |
| `community` | Members, families, addresses and duplicate review | Sevadar-only workflow state. |
| `sevadars` | Sevadar lifecycle, certificate catalogue, generic validity/expiry evidence and profile state | Retired availability and skills scope, Tour-specific requirement rules or generic file storage authority. |
| `taxonomy` | Centres, event types and hierarchical seva areas | Assignment history. |
| `seva` | Ordinary event assignments, roles, status and history; final handoff target for approved cross-module assignments | Tour allocation authority or rotation decisions. |
| `waitlist` | Entries, types, restrictions, caller assignments and contact history | Direct rotation mutation. |
| `rotation` | Cycles, proposals, roster decisions, feedback and finalisation requests | Direct assignment mutation or unscoped member/sevadar lookup. |
| `attendance` | Sevadar check-in/out, QR resolution and Sangat aggregates | Identity issuance. |
| `documents` | File metadata, validation, storage lifecycle and policy-enforced delivery | Domain authorisation or policy-resolution decisions. |
| `media` | Headshot crop/normalisation and deterministic derivatives | Identity matching or biometric inference. |
| `pdf` | Versioned templates, server rendering and immutable generation metadata | Client-side canonical record generation. |
| `tour` | Tour cycles, EOI source/snapshot/reconciliation, attendance eligibility, tour-specific requirements, capacity and versioned allocations | Ordinary assignment authority, generic certificate validity, attendance or unrestricted cross-centre access. |
| `audit` | Append-only change/access evidence and retention | Replacing domain history projections. |
| `reports` | Policy-filtered read models and bounded exports | Direct unrestricted table scans. |
| `migration` | Legacy extraction, staging, reconciliation and approval reports | Silent data correction. |

Each module own models, migrations, services, selectors, API contracts, tests. `tour` own versioned allocations. Publish CAS write durable handoff outbox + advance allocation-set fence atomically. Idempotent `seva` consumer create assignments keyed by immutable handoff ID; operational reads need current fence + `APPLIED` handoff. Retry cannot create second assignment. Successor publish fence prior assignments immediately + emit durable invalidation; consumer mark prior handoff `SUPERSEDED`. `rotation` submit approved proposals through same `seva` mutation boundary, cannot write assignment rows direct.

## Security Boundaries

1. Auth establish internal principal + assurance level.
2. Access policy resolve role/permission + centre scope from DB state.
3. Domain selectors filter records before detail, count or export ops.
4. Services re-check policy + related-record ownership before mutation. Every centre-scoped table has non-null centre key + DB-enforced foreign keys; same-centre links use composite `(record_id, centre_id)` constraints, cross-centre links use explicit approved relation records. Parent/satellite inherited scope is an approved relation, not a same-centre shortcut. Transactions lock or compare-and-swap related revisions; direct-SQL/concurrency tests are release gates. SQLite enable foreign-key enforcement every connection; MySQL validate equivalent constraints at startup. Both profiles fail closed when enforcement disabled, cover denied cross-centre SQL tests.
5. Sensitive fields shaped by policy. UI hiding not security.
6. Files need policy-checked, authenticated, centre-scoped access. Any signed URL use opaque non-PII token, max 15-minute lifetime, revocable indirection or storage deny check, access audit. URL issuance never bypass policy resolution. Reads after revocation must fail.
7. Canonical app access need HTTPS on supported deployment profiles. HTTP redirect-only for legacy card links, must not expose second unauthorised app route.
8. Audit/access evidence append-only, redacted, retention-bound. App DB role cannot update or delete audit rows; targeted guards, atomic audit writes, restore/integrity tests protect maintenance paths. Separate audited maintenance principal may redact or purge only after hold checks, dual approval, retention evidence; maintenance actions create protected audit checkpoint before deletion. SQLite audit rows only projection: each event also enter separate append-only journal with signed hash chain + protected volume/object boundary. Direct SQLite edits, journal truncation, restore tampering fail integrity tests. DB triggers reject audit UPDATE/DELETE except audited maintenance principal; domain writes + audit outbox records commit together, journal relay reconcile signed checkpoints before access counted healthy.
9. Local SQLite + audit volumes use owner-only permissions. Signed audit checkpoints copied to independently protected storage; restore + tamper-detection tests must fail closed before local profile supported.

## Access Contract

`access` sole authority for role, permission, centre assignment, policy resolution. External identity claims may identify or authenticate principal but must not create accounts, grant roles or widen centre scope.

- Provisioning create unprivileged pending principal. Authorised administrator approve each role + centre assignment through audited workflow.
- Fresh deployment has one out-of-band bootstrap command or token needing host/console operator auth or one-time enrolment secret bound to instance. Can create exactly one first administrator, records operator + reason, self-locks after use. Both command and token modes expire after 15 minutes, consume one nonce atomically, rate-limit failed attempts, reject replay/races. Existing-admin deployments reject bootstrap; zero-admin recovery needs separately approved break-glass procedure.
- Assignments carry explicit permission scope, issuer, reason, created time, mandatory expiry for temporary access. Temporary assignments expire within 90 days, need new approval to renew; permanent access needs explicit reason. Revocation/expiry tests are acceptance gates.
- Grantor may assign only permissions + scope within own grant ceiling; Centre Admin cannot grant national scope or elevate own access. Privilege elevation needs independent approver, atomic no-self-grant checks, immutable audit record.
- Revocation checked synchronously every policy decision, denies next request, no grace period; signed URLs do same check before serving bytes. Record actor, reason, effective time. Fail closed if revocation state unavailable.
- Permission codes explicit: `identity.manage`, `access.assign`,
  `centre.manage`, `community.write`, `sevadars.write`, `seva.write`,
  `attendance.qr`, `attendance.manual`, `attendance.edit`,
  `temporary_profile.read`, `temporary_profile.write`, `temporary_profile.manual`,
  `todays_count.breakdown`,
  `attendance.approve`, `attendance.delete`, `attendance.export`, `documents.write`, `waitlist.write`, `rotation.write`,
  `community.read`, `sevadars.read`, `seva.read`, `attendance.read`,
  `documents.read`, `waitlist.read`, `rotation.read`, `reports.read`,
  `tour.read`, `tour.manage`, `eoi.reject`, `eoi.match.revise`, `eligibility.override`,
  `tour.cancel`, `allocation.publish`, `allocation.override`, `reports.export`, `sensitive.read`
  and `audit.read`.
  Each route declare its required code; selectors + export services enforce assignment scope.
- Default role matrix:

  | Role | Permission set | Scope |
  |---|---|---|
  | National Admin | All normal assignable codes, including access administration; excludes `eoi.match.revise`, `eligibility.override`, `allocation.override` and maintenance-principal powers | All assigned national scope |
  | National Viewer | `community.read`, `sevadars.read`, `seva.read`, `attendance.read`, `documents.read`, `waitlist.read`, `rotation.read`, `reports.read`, `tour.read`, `reports.export`, `audit.read` | All centres; sensitive fields excluded unless separately assigned |
  | Centre Admin | Centre-scoped read/write codes, identity/access assignment, `tour.manage`, `tour.cancel`, `eoi.reject`, `allocation.publish`; no review/eligibility/allocation override by default | Assigned centre plus active satellites inherited by topology policy; narrower/deny scope may override |
  | Coordinator | `community.read`, `community.write`, `sevadars.read`, `sevadars.write`, `seva.read`, `seva.write`, `attendance.read`, `attendance.qr`, `attendance.manual`, `documents.read`, `documents.write`, `waitlist.read`, `waitlist.write`, `rotation.read`, `rotation.write`, `tour.read` | Assigned centre plus permitted inherited satellites and event scope |
  | Viewer | `community.read`, `sevadars.read`, `seva.read`, `attendance.read`, `waitlist.read`, `rotation.read`, `tour.read` | Assigned centre only |

  Permissions + scope evaluated independently; role names do not bypass policy checks. Route-to-permission and role-to-scope matrix is executable QA fixture; each module read route declare matching `*.read` code, export routes need `reports.export`.
- `eoi.match.revise`, `eligibility.override`, `allocation.override` need separate scoped, time-bound approval assignment. Never inherited from base role.
- Raw EOI reconciliation use separately approved `sensitive.read` assignment scoped to operator centre/site + tour operation. Not implicit in Centre Admin or Coordinator access. Allow + deny cases tested.
- `eoi.match.revise` is separately scoped identity-review permission; `tour.manage` alone cannot reverse a match. Centre, cycle, self-approval deny cases tested.
- Route, resource, field, export decisions use same assignment + scope contract. Cross-centre access needs explicit assignment, not UI flag.
- Parent-centre assignment includes active satellite centres in effective operational
  scope by default. Every mutation and report/export requires an explicit selected
  centre context; parent inheritance never includes unrelated centres. Satellite-only
  assignments do not expand to parent or siblings.

Audit maintenance principal non-assignable, held by deployment owner under dual control, cannot be granted through role or permission changes.

## Runtime Profiles

| Profile | Database | Required evidence |
|---|---|---|
| Local development | SQLite via Compose | Proposed until fresh migration, smoke flow, bounded single-writer and recovery evidence pass. |
| Hosted development | Remote MySQL profile | Fresh migration and integration suite; no local Compose MySQL claim. |
| Test | Disposable isolated SQLite | Configuration loaded before app import; migration-driven; never development DB. |
| Production | Explicit approved database/storage/runtime profile | Backup, restore, secrets, monitoring, rollback and support runbook. |

SQLite support is proposed test + local-runtime contract until migration, single-writer, recovery evidence passes. MySQL stays optional hosted compatibility profile, needs own migration + runtime evidence before advertised. PostgreSQL not a retained profile.

## Dependency and Toolchain Baseline

- Python + Node use supported stable/LTS release lines with recorded end dates. Python follow published security-support window, Node use LTS.
- Libraries use maintained stable versions in approved major lines. "LTS" not assumed where upstream publish no such channel.
- Direct versions, lockfiles, Docker base images, build tools exact + reproducible after Decision 023 approval.
- Security, licence, SBOM, provenance, compatibility, rollback, upgrade cadence are release gates, not post-release housekeeping.
- Toolchain locking wait for dependency baseline review. uv not authoritative until Poetry/build-system migration approved + evidenced.

## Cross-Cutting Standards

- PEP 8 formatting + import order; Ruff and Black-equivalent formatting gate.
- Type annotations on public functions, strict type checking where tooling supports it.
- Functions target ~60 lines; longer functions need reason.
- Every loop, retry, page, payload, upload, export, queue, cleanup op has numeric bound.
- Every external, database, worker op has timeout or bounded lease.
- Every request, webhook, file, config boundary validates input.
- Exceptions classified + surfaced. No broad silent catches.
- API errors use stable codes + safe recovery messages.
- Datetimes timezone-aware UTC unless domain contract explicitly stores centre-local business date alongside instant.
- Client-side crop/PDF output is preview input only. Server output canonical.
