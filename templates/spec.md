# <Feature outcome>

Status: Draft
Owner:
Approvers:
Last reviewed:
Approval evidence:
Supersedes:
Superseded by:
Primary scope label: parity | enhancement | security | reliability | migration | deferred | retired
Domain labels:
Target phase:

## Outcome

User/business result. Observable terms.

## Authority

- v1 evidence or requirement:
- Current v2 evidence:
- Decision/ADR:
- Resolved decision state + approval/ratification evidence:
- Owning ExecPlan links + reciprocal matrix row:
- Open product questions:
- Implementation blockers:

## Implementation Status

- Implemented today:
- Specified but not implemented:
- Evidence links/commands:
- Known gaps or misleading UI:

## Scope

- In:
- Out:
- Roles and surfaces:
- Data affected:

## Contracts

- Domain/data invariants:
- API/request/response/event:
- Authentication/authorisation/centre scope:
- Privacy/safety/audit:
- Bounds/timeouts/retries/failure/fallback:
- Migration/compatibility/rollback:
- Localisation/accessibility:
- Observability/support/runbook:

## Acceptance

- [ ] Happy-path observable outcome.
- [ ] Negative and permission outcome.
- [ ] Boundary and invalid-input outcome.
- [ ] Concurrency/retry/partial-failure outcome where relevant.
- [ ] Migration and rollback outcome where relevant.
- [ ] Accessibility/responsive outcome where user-facing.

## Test First

- Baseline/reproduction:
- First failing tests/evaluations:
- Unit/service/API/integration tests:
- Contract/OpenAPI/client tests:
- Browser/runtime/visual evidence:
- Coverage/mutation evidence:
- Explicit exception and owner:

## Implementation Plan

Each ordered package: name prerequisite, exact paths/symbols, no-touch paths, first failing test/evaluation, change, exact verification command, expected result, evidence, recovery, handoff.

1. `path`: symbol/schema change; red command/result; verification command/result.
2. `path`: service/selector/API change; red command/result; verification command/result.
3. `path`: frontend/contract change; red command/result; verification command/result.
4. `path`: tests and evidence; exact artefact location.

## Verification

- Targeted commands: working directory, environment, exact command, expected result.
- Broader commands: working directory, environment, exact command, expected result.
- Runtime environment: Compose service/image/configuration and bounded test data.
- Independent QA:

## Recovery

Idempotence, data recovery, rollback, feature flag, support and communication.

## Final Evidence

Done, verified, remaining, skipped, uncertain, changed files, checks, QA, runtime proof, next action.

Before `Review`: decision and owning-plan links resolve reciprocally in matrix; supersession fields blank or backlink pair validates.
Before `Approved`: every heading present; authority decisions accepted/ratified; open blockers resolved or explicitly out of scope; package dependencies and file ownership non-overlapping; exact red/green commands executable; named approval evidence links to docs-only pull request. Planned evidence must not be marked complete.