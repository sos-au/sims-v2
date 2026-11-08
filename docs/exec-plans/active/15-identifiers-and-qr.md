# User Identifiers and QR Credentials

Status: Active
Owner: Lead developer
Approvers: Product, Architecture, Migration, Security, QA
Date: 2026-07-27
Authority/spec: [Spec 16](../../product-specs/16-user-facing-identifiers.md),
[Spec 17](../../product-specs/17-qr-compatibility-security.md),
[Decision 005](../../decisions/005-user-facing-identifiers.md),
[Decision 006](../../decisions/006-qr-token-compatibility.md),
[Decision 015](../../decisions/015-lan-https-and-card-url-compatibility.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 020](../../decisions/020-legacy-identifiers-and-compact-file-locators.md)
Scope label: migration/security
Approval evidence: User approved Plan 15 on 2026-07-29; authority gates resolved on 2026-07-30 and identifier/QR handoffs remain centre-policy gated.
Feature branch: `feat/plan15-qr-checkin`

## Purpose

Ship centre-namespaced human refs, kept legacy aliases, opaque revocable QR creds. Display IDs never authority.

## Progress

- [x] Decision 005 ratified; Decisions 006/015/017/020 accepted; specs 16/17 approved.
- [ ] Plans 00/01/11/12 Package 1 handoffs accepted; Decisions 007/023 accepted;
  Python 3.14 UUIDv7 baseline proved.
- [x] Package 1 schema, lease-backed allocator, scoped resolver and creation/fixture
  wiring implemented; backend red tests and migration-head gates pass.
- [x] Package 2 digest-backed QR credential history, legacy-token migration, scoped
  resolver/revocation and lifecycle tests implemented; handoff evidence remains open.
- [ ] Identifier/QR inventory and red migration/security baselines captured.
- [ ] Alias and credential packages complete with existing-card evidence.
- [ ] Plans 07/08/12 handoffs and independent QA/rerun complete.

### Current handoff

As at 2026-08-05, branch implementation includes:

- `0034_identifier_aliases`: centre-scoped human references and preserved aliases.
- `0054_qr_credentials`: digest-only opaque/legacy QR credential history; plaintext
  `sevadar.qr_code` storage is removed after migration.
- `POST /api/v1/qr-credentials/resolve`: authenticated, centre-scoped resolver with
  no-store responses and redacted access audit events.
- `POST /api/v1/qr-credentials/check-in`: resolves and confirms a token before
  recording server-owned `QR` / `CARD_SCAN` attendance, with open-session replay
  protection.
- Existing issue/regenerate/revert routes return raw tokens only on issuance; GET
  responses do not retrieve stored bearer tokens. Changed by Decision 040
  (2026-11-09): no route returns a raw token; the register entry shows the printed QR
  image from the print batch.

Local evidence: focused backend QR/provenance/authorisation tests, Ruff, formatting,
API contract and frontend contract/type/lint/test checks pass. Independent QA,
existing-card/browser evidence, migration reconciliation and Plans 07/08/12
handoffs remain open. Plan 15 stays `active/`.

## Discoveries

- Decision 020 accepted the provenance-rich alias storage and labelled dual-alias display/search contract.
- Current Package 1 lease is local single-writer fencing. Hosted/multi-database
  clone-resistant registry remains required before claiming multi-writer support.
- Plan 08 owns physical card batch/register; Plan 15 owns alias/credential history.

## Security Findings

- [ ] `P15-AUTH-001`: Package 1/2 handoffs must demonstrate that alias and QR
  resolution never bypasses centre policy. Consume the shared route authorisation
  regression suite, including `P08-AUTH-001` and Plan 12 cross-centre findings,
  before accepting a card or credential consumer. Owner: Plan 15 handoff.
- [ ] `P15-SEARCH-001`: Unified identifier/name search must not put names,
  phone numbers, legacy IDs or card codes in URLs. Use a Pydantic request body
  for autocomplete/search, require `POST` only, reject URL search parameters,
  return `Cache-Control: no-store`, avoid browser/local search history by
  default, and prove operational logs record only route template, request ID and
  safe outcome.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Split from fixture Plan 05. | Separate data and approval risks. | Identifier implementation cannot ride fixture approval. |
| 2026-07-30 | Resolve identifier/QR authority gates. | User approved Decisions 005/006/015/020 and Spec 16/17 direction. | Package 1 may implement aliases; Package 2 remains operationally gated by deferred HTTPS details. |
| 2026-07-30 | Prefer database-native unified search before Elasticsearch/OpenSearch/Meilisearch. | Local SQLite profile and centre-scale data do not justify an extra search service yet. | Exact/prefix alias search remains DB-authoritative; hosted search engine needs later benchmark and privacy approval. |
| 2026-08-04 | Store QR credentials as keyed digests with append-only lifecycle history. | New bearer tokens must not remain recoverable from database rows; legacy cards need a scoped migration path. | Issued tokens are returned only at issuance; resolver/revocation uses centre policy and Plan 08 consumes the credential interface. |

## Non-goals

- Fixture generation/publication, physical card batch/render/distribution.
- Site-placement/auth schema, attendance workflow, cross-cutting integrity sweep.
- Reissuing all legacy cards or rewriting kept legacy values.

## Context and Contracts

- Consume Plan 01 principal + Plan 12 Package 1 centre/site placement contracts.
- Consume Plan 00 approved Python 3.14/UUIDv7 runtime under Decisions 007/023.
- Plan 15 owns `external_identifier_alias`, human-reference allocator,
  `qr_credential`/token history migrations, resolver services, API contracts.
- Keep Decision 005 centre namespace. Clone-resistant external centre registry issues
  one time-bounded writer lease/monotonic epoch per namespace. No allocation after
  expiry; restore takeover fences/revokes old writer before incremented epoch writes.
- Runtime alias allocation/QR issue/revoke/resolve needs Plan 10 canonical writer;
  domain mutation + audit event commit transactionally.
- Plan 08 consumes resolver for card workflow; Plan 12 may add owner-approved FKs/
  checks only after handoff. No other plan creates these tables.
- Refs/aliases/QR never authenticate or authorise; every lookup applies centre policy.

## Ordered Packages

### Package 1: Human References and External Aliases

Prerequisite: all identifier/runtime gates above. Existing member/sevadar/family
models read-only inventory except Plan-15-owned alias relationship/serialisation
symbols in package ownership manifest; Plan 07 owns all profile fields/
workflow. New `app/models/identifier_alias.py`,
`app/services/identifiers.py`, migration/tests, API/client contract. Plan 07 alone
owns labelled frontend lookup/export.
No-touch auth/session/site-placement/card-batch schema. First red:
`uv run --env-file .env.test pytest app/tests/test_identifiers.py -q` fails width,
namespace, collision, provenance, concurrent allocation, leading-zero, rollback.
Tests reject overlapping lease/epoch, expired lease, cloned-writer allocation,
restore takeover before old writer fenced.
Handoff: migration counts/collisions, alias map, API/client contract to Plan 07;
Plan 07 returns Product-approved display/search browser evidence.

### Package 1A: Unified Identifier Search Review

Prerequisite: Package 1 alias model and Product-approved dual-alias labels. Add a
single search component/API that accepts a bounded Pydantic body over `POST`, not
a query-string URL, for terms that may contain names, phone numbers, legacy IDs,
new human refs or card codes. All match modes require authenticated centre scope,
a reviewed minimum term length, result cap, rate limit and no-store cache
headers. Search order: exact active alias, prefix alias, normalised name/
preferred-name, then restricted phone search where permission allows. Exact
identifier matches outrank name matches. Ambiguous exact aliases return a
reviewable collision state, not an arbitrary person. UI displays entity type,
centre and matched identifier label, for example `Legacy Sangat ID: 0012` or
`SIMS ref: SGT-MEL-000012`.

No Elasticsearch/OpenSearch/Meilisearch in the initial local profile. SQLite
FTS5 may be added only after measured fixture evidence shows current bounded
queries are insufficient; any FTS index is derived and rebuildable, never
authoritative.

### Package 2: QR Credential Compatibility

Prerequisite: Package 1 + accepted Decisions 006/015. New owned paths:
`app/models/qr_credential.py`, `app/services/qr_credentials.py`, resolver route/
schemas/tests; card UI only through Plan 08 interface. No physical card batch tables.
First red: `uv run --env-file .env.test pytest app/tests/test_qr_credentials.py -q`
fails plaintext/internal-ID, issuer/centre, expiry, revocation, replay, existing-
card compatibility cases. Handoff: token/legacy resolution report, revocation/history
evidence, Plan 08/09 interface contract.

## Concrete Steps

1. Resolve/ratify authorities and Product display/search rule.
2. Create branch, capture red migration/security tests, set plan `Active`.
3. Implement alias migration/allocation; reconcile every legacy value before QR work.
4. Implement opaque credential/digest/revocation history and scoped resolver;
   block handoff until the shared centre-authorisation regression suite passes.
5. Hand schemas/interfaces to Plans 07/08/09/12; run independent QA/rerun.

## Validation

- Guard creates unique temp SQLite path, then `uv run --env-file .env.test
  python -m app.cli verify-test-database`; reject persistent/non-temp paths,
  `db.sqlite3`, dev URL. Teardown verifies temp DB/WAL/SHM removed.
- Backend: targeted commands above, fresh/upgrade/rollback migration, full pytest/
  ruff/mypy; zero unexplained collisions, stale paths or warnings.
- Frontend: `npm ci`, lint/type/test/build; exact legacy/new lookup and labels.
- Runtime: two-centre concurrent allocation, existing printed card, wrong-centre,
  revoked/expired/replayed credential, rollback flows.
- Independent QA: `docs/role-reviews/plan-15-<sha>.md` binds one corrected target SHA, migration
  head, fixture digest; rerun executes full required suite before PASS.

## Recovery

Before package, record start/end revisions plus encrypted backup path/hash and
rehearse `uv run --env-file .env.test python -m app.cli db restore --input <backup>`.
Stop on count/collision/provenance mismatch. Keep raw legacy values and mapping
evidence. Restore pre-migration backup or forward-fix under write freeze; prove row
counts/checksums and prior lookup/card smoke match. Never
delete aliases, reuse credential secret or silently reissue card. Revoke compromised
credentials, keep append-only history.

## Artefacts and Interfaces

Schema/API/client diffs, alias/collision maps, token resolver contract, migration/
rollback reports, existing-card/browser evidence, QA report.

## Final Evidence

Approval/ratification, exact paths/commands/results, migration counts, alias/token
maps, browser/runtime evidence, QA disposition, skipped checks, residual risk.
