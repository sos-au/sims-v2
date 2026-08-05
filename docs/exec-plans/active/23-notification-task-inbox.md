# In-App Notification Task Inbox

Status: Draft
Owner: Lead developer
Approvers: Product, Centre Operations, Privacy, Security, Platform, QA
Date: 2026-08-01
Authority/spec: [Spec 14](../../product-specs/14-notifications-alerts.md)
Scope label: enhancement/reliability
Approval evidence:
Feature branch:

## Purpose

Deliver centre-scoped, offline-capable task evaluation and inbox for actionable
document, certificate and age/guardian follow-up. External delivery stays deferred.

## Progress

- [ ] Spec 14 and source metadata/permission contracts approved.
- [ ] Source-owner implementation handoffs complete: Plan 02 guardian relationship/
  evidence and team/compliance-tag selectors, Plan 07 scoped profile visibility,
  Plan 08 document/certificate/report selectors,
  Plan 10 audit writer and Plan 20 redacted health logging.
- [x] Spec 10 compliance report + live dashboard WWCC/induction summary shipped
  (report authority). Task-inbox evaluator still replaces attention with owned
  task counts in Package 3.
- [ ] Static dashboard baseline and evaluator failure cases captured.
- [ ] Packages 1-3 complete with restart/browser evidence.
- [ ] Independent QA and rerun complete.

## Discoveries

- 2026-08-05 Spec 10 closed the stakeholder induction/WWCC **report** gap via
  `/reports/compliance` and dashboard summary. Plan 23 remains responsible for
  persisted task occurrences; do not treat the compliance report as task state.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-01 | Build persisted task inbox before external notifications. | Operators need ownership/resolution; provider is not approved. | ACS/SES absent from initial package and release gate. |
| 2026-08-01 | Evaluate locally with lease/fence and startup catch-up. | Local laptop/server may be offline or stopped overnight. | No cloud scheduler dependency. |

## Non-goals

- ACS, SES, email/SMS/push/webhook delivery or provider credentials.
- Digital form builder/submission runtime.
- Owning person, document, certificate, assignment or report source records.
- Automatic legal/safety/eligibility approval.

## Context and Contracts

- Consume Specs 03/04 age/guardian, Spec 05 document/certificate codes/state, Spec 06
  effective assignment/compliance tags, Spec 10 report selectors and Plan 10 audit.
- Own alert rule/version, task occurrence/owner/history, evaluator run/chunk/lease and
  inbox API/UI only.
- Plan 12 adds final integrity after owner schema handoff. Plan 20 consumes evaluator
  health logs but does not own task/audit evidence.
- All routes use Pydantic models and site/field permissions. Jobs use typed bounded
  payloads and reauthorise service scope.
- Plan cannot become `Active` from approved schemas alone. Each source-owner handoff
  needs executable selector tests, schema/API revision, permission matrix and
  immutable completion evidence accepted by Plan 23 owner/QA.
- Plan cannot become `Active` from approved schemas alone. Each source-owner handoff
  needs executable selector tests, schema/API revision, permission matrix and
  immutable completion evidence accepted by Plan 23 owner/QA.

## Ordered Packages

### Package 1: Rule and Task State

Add stable typed rule configuration, effective periods, approval, occurrence/owner/
history schema and permissions. First red: `test_alert_rules.py` fails overlap,
unknown source, state transition, mutation replay/race, suppression/reopen, role
removal, retention/legal-hold/purge and cross-centre cases. Handoff: schema/state/
permission/retention matrix and Plan 12 constraints.
Allowed new paths: `app/models/alerts.py`, `app/services/alert_rules.py`,
`app/api/routes/alerts.py`, forward migration and matching tests. No source-domain
table edits.

### Package 2: Offline Evaluator

Add WWCC/certificate and age/form/guardian evaluators, source revision snapshots,
lease/fence/chunks, startup catch-up and health state. First red:
`test_alert_evaluator.py` fails timezone boundary, duplicate occurrence, crash,
takeover, long outage and source correction cases. Handoff: run manifests and health.
Allowed new paths: `app/services/alert_evaluator.py`, bounded job runner/CLI wiring and
tests, plus root `docker-compose.alerts-test.yml` isolated test override. Source
selectors are consumed interfaces; no document/person/assignment writes. Pause/short-
lease hooks hard-fail unless `APP_ENV=test` and guarded disposable DB is active.

### Package 3: Inbox and Oversight

Add task API/selectors, top-bar authorised count, queue/detail/actions, bulk outcomes
and report handoff. Remove static dashboard attention values. First red: backend
permission tests plus frontend critical flow fail claim/resolve/stale/denied/mobile/
keyboard cases. Handoff: browser/accessibility and report evidence.
Allowed paths: `app/api/routes/alerts.py`, alert selectors/schemas, generated client,
`apps/frontend/src/app/(app)/tasks/`, top-bar/sidebar task indicator and tests. No
static dashboard replacement outside task-count integration.

## Concrete Steps

1. Approve source codes, age/guardian policy, rules, permissions and catch-up bounds.
2. Create package branch, capture red evidence, then set plan `Active`.
3. Implement one package/atomic PR; reconcile state/migration before next.
4. Exercise offline stop/restart and evaluator failures in Compose.
5. Independent QA reruns state, scope, restart and browser matrices.

## Validation

- `apps/backend`: `uv run --env-file .env.test python -m app.cli
  verify-test-database`; then `uv run --env-file .env.test alembic upgrade head`.
- `apps/backend`: `uv run --env-file .env.test pytest
  app/tests/test_alert_rules.py app/tests/test_alert_evaluator.py
  app/tests/test_alert_routes.py -q`; expected zero failures/skips.
- `apps/backend`: `uv run --env-file .env.test pytest`, `uv run ruff check .`,
  `uv run mypy app`; expected zero failures/warnings/unexpected skips.
- `apps/frontend`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`; expected clean generated client and zero failures.
- Browser: tasks route plus top-bar count at desktop/mobile, keyboard-only and screen
  reader labels; capture evidence under approved immutable QA path.
- Compose stop across centre-local due boundary, restart/catch-up and concurrent lease
  takeover uses `docker-compose.alerts-test.yml`: `APP_ENV=test`, `.env.test`, isolated
  named SQLite volume, no development `db.sqlite3`, and test-only five-second
  lease/pause hook. From repository root, seed then run Terminal A/B concurrently:

```text
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml up -d --build
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test python -m app.cli verify-test-database
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test alembic upgrade head
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test python -m app.cli seed demo

# Terminal A (test profile only): pause after acquiring lease.
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test python -m app.cli alerts evaluate --centre MEL --as-of 2026-10-04 --lease-seconds 5 --pause-after-lease

# Terminal B: start after Terminal A reports lease acquired and after six seconds.
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test python -m app.cli alerts evaluate --centre MEL --as-of 2026-10-04

docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml restart backend
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml exec backend uv run --env-file .env.test python -m app.cli alerts evaluate --centre MEL --as-of 2026-10-04
docker compose -p sims-alerts-test -f docker-compose.yml -f docker-compose.alerts-test.yml down -v
```

  First paused worker must fail stale-fence commit after second takes over. Restart
  must replay current rule/source generation. Expected: one current successful run
  per partition/date/revision/generation, one stale-fence result and one task/history
  effect per occurrence key. Same-day source revision creates one successor run and
  supersedes prior current evaluation.
- Permission/field-shaping matrix and no PII in logs/health output.
- Independent QA binds target SHA, migration head, rule/source versions and run hash.

## Recovery

Disable evaluator without deleting task history. Restore backup on migration mismatch.
Rebuild current tasks through successor evaluator run and compare source/task counts;
never mutate old occurrence evidence. Last successful state stays marked stale during
failure.

## Artefacts and Interfaces

Rule/state/permission matrices, migration reports, evaluator manifests, health and
restart evidence, task API/client, report handoff, browser/accessibility and QA.

## Final Evidence

Approvals, commands/results, migrations, evaluator bounds, restart/concurrency proof,
dashboard replacement, browser/accessibility, QA disposition, skips and risks.
