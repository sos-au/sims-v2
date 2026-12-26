# Application Observability and Logging

Status: Draft
Owner: Lead developer
Approvers: Product, Security, Privacy, Platform, QA, Operations
Date: 2026-07-30
Authority/spec: [Spec 12](../../product-specs/12-audit-history.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[architecture security boundaries](../../architecture.md#security-boundaries)
Scope label: reliability/security
Approval evidence:
Feature branch: `fix/backend-pool-and-logging` (shared log format and request log,
December 2026)

## Purpose

Add high-signal, secure operational observability for local laptop, LAN server
profiles. Keep operational logs separate from canonical audit evidence. Default
local deployments must not send centre data to third parties. Hosted telemetry is
not part of this stage.

## Progress

- [ ] Product/Security/Privacy approve logging lanes, event taxonomy and local
  retention.
- [ ] Redaction, request correlation and logging-failure tests captured.
- [ ] Backend structured logging package complete.
- [ ] Packaged local log rotation and support-bundle evidence complete.
- [x] Remote telemetry export deferred to a future hosted-solution plan.
- [x] Shared plain-text log format, `LOG_LEVEL`, one request line per request,
  `/health` database check and the 200-connection limit delivered on
  `fix/backend-pool-and-logging` (owner decisions 3-19 Dec 2026, see Decision
  Log).

## Discoveries

- Current Docker/Uvicorn output is useful but not a stable application event
  contract.
- JSON output alone is insufficient; fields, values, lengths, severity and
  redaction must be stable.
- OpenTelemetry is the right compatibility target for correlation. Its Python
  logs SDK is still described as under development, so first package should use
  Python's standard `logging` API with an OTel-compatible schema rather than make
  OTel logs a hard dependency. Export/provider integration stays deferred.
- Sources reviewed: OWASP Logging Cheat Sheet, OpenTelemetry logs/Python/HTTP
  semantic conventions, Python logging HOWTO, Grafana Loki overview and Sentry
  breadcrumbs/logging guidance.

## Proposed Decisions Pending Approval

| Date | Proposal | Reason | Implementation impact |
|---|---|---|---|
| 2026-07-30 | Keep operational logs, audit evidence and telemetry as separate lanes for review. | They answer different support/security questions and have different retention/privacy rules. | If approved, logs may reference audit event IDs but must not replace audit writer evidence. |
| 2026-07-30 | Default local profile has no remote telemetry export. | Centre laptop/server deployments may contain sensitive local data and no cloud-processing approval exists. | If approved, remote Sentry/Loki/OTel export needs explicit profile approval. |
| 2026-07-30 | Remove telemetry export from this plan's delivery scope. | Initial local release needs safe local logging and support bundles only. | Reconsider remote export only in a future hosted-solution plan with provider, retention, tenancy and privacy approval. |

## Decision Log

Owner decisions for `fix/backend-pool-and-logging`. Where they disagree with an
earlier proposal in this plan, these decisions apply.

| Date | Decision | Reason |
|---|---|---|
| 2026-12-03 | In every deployment each record starts with one plain-text line: `<time> <LEVEL> <logger>: <message>`. A traceback or a multi-line message continues on the lines below it. Time is ISO 8601 local time with milliseconds and offset, for example `2026-12-03T19:40:12.345+11:00 INFO sims.request: GET /api/v1/users/me 200 12ms`. No JSON lines. | Docker and the Windows package get one timestamped format that an operator reads directly. |
| 2026-12-03 | A request line holds the method, the request path, the status and the time taken. The path is percent-encoded, so an encoded newline cannot write a second, forged line. No route templates. Query strings, headers, cookies and bodies are never written. | The query string can hold names and search terms. |
| 2026-12-03 | `LOG_LEVEL` is `DEBUG`, `INFO`, `WARNING` or `ERROR`, default `INFO`; case does not matter. Any other value stops start-up with the settings error. Docker sets it from `SIMS_LOG_LEVEL`. | A wrong value fails loudly instead of being ignored. |
| 2026-12-03 | A server error, a failed request or a request of 2000 ms or more is a `WARNING` line. `/health` writes a line only when it is slow or fails. `/health` runs `SELECT 1` through the application's own connection pool. | Slow and failed requests stand out, and health polling does not bury the request lines. |
| 2026-12-03 | Log times come from the machine clock, never from the database. Docker sets `TZ` from `SIMS_TZ` (default `UTC`). The Windows package uses the PC's time zone. | Log times match the server clock. |
| 2026-12-04 | The backend answers 503 at once at 200 open connections (uvicorn `limit_concurrency`). That request gets no request line; uvicorn writes a `WARNING` with `Exceeded concurrency limit.`. | The SQLite pool has no cap of its own (`max_overflow=-1`), so the server caps open connections. |
| 2026-12-05 | A download that the client stops early gets the note ` client left early` on its request line. | A stopped download can be told apart from a finished one. |
| 2026-12-12 | Windows package: an invalid setting is logged without its value, and SIMS exits with code 1. A failure in the frozen start-up preparation or in `main()` is logged and then raised again. | The package's error dialog can show input values. A hand-run `--backup` or `--restore` has no other sign that it failed. |
| 2026-12-19 | The invalid-setting message names `backend\sims-config.env`, the data-folder `.env` and a Windows environment variable with the same name. | Settings have no prefix, so a `LOG_LEVEL` set by another program overrides both files. |
| 2026-12-19 | The backend never echoes SQL, in any deployment. | SQL text and values (names, search terms) never reach a log. |

## Non-goals

- Replacing the Plan 10 audit writer or append-only audit journal.
- Sending production centre logs to a vendor by default.
- Any remote telemetry/export provider integration for the local release.
- Logging request/response bodies, document bytes, credentials, QR secrets or raw
  personal data.
- Adding alerting or incident-response workflows beyond logging evidence.

## Context and Contracts

- Application code uses module loggers or a thin typed event helper; no direct
  `print`, stdout/stderr writes or ad hoc file writes in runtime modules.
- Operational logs use the plain-text line format in the Decision Log
  (2026-12-03), not JSON fields.
- Request lines use the request path, percent-encoded, without the query string
  (Decision Log, 2026-12-03). Never log search query values, names, phone
  numbers, email, addresses, raw filenames, signed URLs, session cookies, CSRF
  values, access tokens, passwords, database URLs, encryption keys or QR/card
  bearer values.
- Generate an internal request ID if absent. Validate any supplied trace context;
  caller-controlled values never establish actor identity.
- Redaction happens before formatting and again at export boundaries. Tests cover
  nested dictionaries, exception text, URLs and headers.
- Containers write these lines to stdout/stderr. `deploy/compose.yml` caps each
  service's Docker log at 10 MiB × 5 files (`json-file` driver). The app must not
  fill the database/media disk with unbounded logs.
- Packaged profiles store rotated logs under the stable SIMS data directory: the
  Windows package writes `<data dir>/logs/sims-backend.log`, UTF-8, 10 MiB per
  file: the current file plus 5 older ones. Logs are not inside the replaceable
  app package and not inside `media/`.

## Ordered Packages

### Package 1: Taxonomy and Redaction Baseline

Allowed paths: new `apps/backend/app/observability/`, settings, tests and
runbook. No route behaviour changes except logging configuration.

First red: schema validation, duplicate handler, CR/LF injection, sensitive-field
redaction, bounded field and logging-failure tests fail against current runtime.

Implement event names, severity rules, field length caps and the redaction
registry. The shared plain-text format and the root logger set-up already exist
(`apps/backend/app/core/log_setup.py`). `apps/backend/app/serve.py` and
`apps/backend/run_backend.py` start uvicorn with `log_config=None` and no access
log. There is no JSONL renderer.

### Package 2: Request Context and Failure Visibility

Add a request ID and safe trace context. The request line with method, path,
status and duration already exists (`apps/backend/app/core/request_log.py`); it
keeps the percent-encoded request path, not a route template. Add exception,
database-lock/timeout, storage-failure and policy-denial events without changing
authorisation decisions.

### Package 3: Domain and Audit Correlation

Instrument authentication, file ingest/read, backup, import, jobs and high-risk
domain boundaries. Pass correlation IDs into the canonical audit writer. Logs may
store audit event IDs only, not duplicated sensitive audit payload.

### Package 4: Packaged Local Supportability

Add rotated local logs, retention, owner-only permission checks and a bounded
redacted support-bundle command or UI action. The support bundle excludes
database/media content by default and includes a checksum manifest. The Windows
package already rotates `sims-backend.log` (see Context and Contracts); retention,
permission checks and the support bundle remain.

### Package 5: Hosted Telemetry Export (Deferred)

No implementation in this plan. Reopen only if a hosted solution is approved.
That future plan must add traces/metrics first through an approved exporter
boundary. Log export can follow only after Python SDK maturity, privacy,
retention, tenant isolation and provider review pass. Unsafe endpoints or
credentials must fail closed.

## Concrete Steps

1. Approve three-lane model, retention, operator visibility and support-bundle
   boundary.
2. Create feature branch and capture first-red observability tests.
3. Implement Package 1 only; run full backend gates and inspect log samples.
4. Add request/domain packages one at a time, preserving route behaviour.
5. Add packaged local log/support-bundle evidence before installer RC.
6. Keep remote export out of this stage; reopen only under a hosted-solution
   plan.

## Validation

- Backend: `.env.test` migration/full pytest, Ruff, mypy and targeted
  observability tests pass with zero unexpected skips.
- Each log record starts with a line in the shared plain-text format and contains
  no known secret/PII samples under positive and negative tests.
- Request correlation exists for success, denial, validation failure and
  unhandled exception paths where a route can be determined.
- Rotation, retention, permissions, restart recovery and disk-full behaviour are
  tested for packaged profiles and container log-driver caps.
- Logging failure does not grant access or destroy normal non-security requests;
  security-critical audit failure follows the separate fail-closed audit rule.
- Support can diagnose from request ID, event name, outcome, version and safe
  error type without reading customer data.

## Recovery

If future hosted export exists, disable it first. If redaction or retention fails,
stop publication, preserve suspect logs under incident controls, rotate exposed
secrets, delete unsafe support bundles and rerun leak tests. Do not delete audit
evidence except through approved retention/legal-hold workflow.

## Artefacts and Interfaces

Event taxonomy, redaction registry, log samples, support-bundle manifest,
retention matrix, local path/permission evidence, test results and QA report.

## Final Evidence

Approval decisions, exact paths/commands/results, redaction/leak report,
rotation and support-bundle evidence, QA disposition, skipped checks, residual
risk.

## Decisions Requested

1. Approve operational logs, audit evidence and telemetry as separate lanes.
2. Choose local log retention and byte caps.
3. Approve redacted support bundle as initial diagnostic path.
4. Confirm remote error/telemetry export is deferred outside this plan until a
   hosted solution exists.
5. Confirm whether centre operators can view local operational logs or only
   export them for a restricted support role.
