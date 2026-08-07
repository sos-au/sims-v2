# QR gated check-in flow

Status: Completed
Owner: Lead developer
Approvers: Product, Security, Centre Operations, QA
Date: 2026-08-07
Authority/spec: [Spec 07](../../product-specs/07-attendance-qr.md), [Decision 012](../../decisions/012-centre-topology-and-gated-check-in.md)
Scope label: parity/enhancement

## Outcome

Replicate v1 phone-camera QR check-in with safer, clearer v2 behaviour:

- QR opens an authenticated check-in landing page without manual token copying.
- Gate operator sees name, public reference, photo, current attendance state and
  plain-language gate results before confirmation.
- Centre administrators configure certificate and Tour assignment requirements.
- Manual and QR check-in use one authoritative gate evaluator.
- Successful check-in gives immediate, unambiguous confirmation and a fast next
  scan path for gate operations.

## Scope

Included:

- Deep-link QR value generated from opaque token and check-in route.
- Token removal from browser history after landing-page bootstrap.
- Authenticated preview endpoint with no-store responses and centre scope checks.
- Centre-scoped rules for valid certificate and active Tour assignment.
- Certificate validity by certificate type code and expiry date.
- Tour assignment check against active `Seva` rows linked to active `Event` rows
  whose `EventType.code` is `TOUR`; event and assignment date windows apply.
- Gate status for active Pool seva, shown as information only.
- Shared gate evaluation for manual and QR check-in.
- Admin settings UI for enabling, disabling and selecting certificate rules.
- Mobile-first, large-target gate workspace with camera, URL landing, manual
  fallback, blocked-state explanation and repeat-scan action.

Excluded:

- Temporary attendance subjects, temporary cards and reconciliation. Plan 07 owns
  those workflows.
- Tour EOI import, Tour allocation and Tour cycle lifecycle. Plan 13 owns those.
- Sangat headcount zones.
- Public unauthenticated profile access. Check-in preview remains authenticated.

## Decisions

- QR carries `/check-in?token=<opaque-token>` for camera compatibility. Landing
  page immediately posts token, then removes query data with `history.replaceState`.
- Token is never rendered as profile data, stored in browser storage or retained
  in URL after bootstrap. Responses use `Cache-Control: no-store`.
- A rule with no current applicable Tour event is inactive for that check-in.
- Multiple current Tour events pass when any matching active assignment exists.
- Certificate gate is valid when required certificate exists and is unexpired at
  centre-local check-in date. Missing and expired states remain distinct.
- Pool status is informational and never blocks attendance.
- Gate evaluator returns stable codes plus operator text. Frontend must not infer
  eligibility from labels.

## Data Contract

`check_in_rule` is centre-scoped and server-owned:

- `rule_type`: `REQUIRED_CERTIFICATE` or `REQUIRED_TOUR_ASSIGNMENT`.
- `certificate_type_id`: required only for certificate rules.
- `is_active`, `effective_from`, `effective_to`.
- Unique active certificate rule per centre and certificate type.

Preview returns:

- safe display name, human reference and photo URL;
- current attendance status;
- gate results: code, label, status, detail and blocking flag;
- active Pool seva label, when present;
- `can_check_in` and centre timezone.

No internal UUID is needed by landing UI to confirm attendance. Check-in request
continues to submit opaque token and selected centre; server re-resolves and
re-evaluates all gates inside same transaction.

## Implementation Packages

### Package 1: Gate policy and evaluator

- Add model, migration, API schemas and centre-scoped admin routes.
- Add evaluator with certificate, Tour assignment, Pool information and current
  session checks.
- Wire manual and QR paths to same evaluator.
- Add unit and authorisation tests for missing, valid, expired, inactive, date
  boundary, cross-centre and Tour assignment cases.

### Package 2: Deep-link preview and QR generation

- Add authenticated preview endpoint.
- Add `/check-in` frontend route and query bootstrap.
- Generate deep-link QR values from current origin.
- Preserve raw token fallback for existing printed QR values.
- Add token query scrubbing and no-store/error behaviour.

### Package 3: Gate workspace UX

- Replace token-first layout with scan-first layout.
- Show person card, public reference, photo, gate checklist and clear blocked
  actions.
- Show Pool assignment as `Pool seva: Active` or `Pool seva: None`.
- Add large `Confirm check-in`, `Scan next`, manual token fallback and retry.
- Use explicit local date/time and plain language for gate operators.

### Package 4: Evidence and QA

- Add API contract and frontend contract updates.
- Add browser tests for direct URL, camera fallback, blocked gate, success and
  repeat scan.
- Run full local gates once before push, then one hosted PR run and required
  post-merge run.

## Acceptance Criteria

- Existing opaque QR token still resolves and checks in where policy allows.
- Phone camera opening deep-link reaches check-in page and starts preview after
  authentication without token copy/paste.
- Browser URL no longer contains token after bootstrap.
- Missing White Card blocks when configured; valid and future-valid certificates
  pass; expired certificate explains required action.
- Current Tour event requires active matching assignment only during event and
  assignment date windows.
- No current Tour event does not block ordinary check-in.
- Pool status is visible but cannot block check-in.
- Manual and QR check-in return identical gate decisions.
- Duplicate/open-session, stale/revoked token, inactive Sevadar and wrong-centre
  cases remain safe and idempotent.
- Gate operator can complete repeat scans with no full-page reset.
- No token, database UUID or internal credential identifier appears in rendered
  profile card, URL after bootstrap, error text or audit display.

## Validation

- Backend focused gate, QR and attendance tests.
- Frontend unit/component tests for token bootstrap and gate status rendering.
- Full backend suite, Ruff, format, mypy, API contract.
- Frontend lint, typecheck, tests, Prettier, build.
- Browser runtime harness for mobile and desktop deep-link flows.
- Repository docs/schema/Compose checks.

## Completion evidence

- PR: [#117](https://github.com/sos-au/sims-v2/pull/117)
- Merge commit: `10924de`
- Post-merge CI: [run 31194128843](https://github.com/sos-au/sims-v2/actions/runs/31194128843)
  passed backend, frontend, browser-runtime and repository jobs.
- Local backend: 395 tests passed, Ruff check, Ruff format check and mypy passed.
- Local frontend: unit/component tests, lint, typecheck, Prettier and production
  build passed.
- API contract export and generated TypeScript contract passed drift checks.

## Handoff

Plan 07 remains active. Plan 13 remains active for Tour EOI and allocation
workflows.
