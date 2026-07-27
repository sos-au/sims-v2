# User Identifiers and QR Credentials

Status: Draft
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
Approval evidence:
Feature branch:

## Purpose

Ship centre-namespaced human refs, kept legacy aliases, opaque revocable QR creds. Display IDs never authority.

## Progress

- [ ] Decision 005 ratified; Decisions 006/015/017/020 accepted; specs 16/17 approved.
- [ ] Plans 00/01/11/12 Package 1 handoffs accepted; Decisions 007/023 accepted;
  Python 3.14 UUIDv7 baseline proved.
- [ ] Identifier/QR inventory and red migration/security baselines captured.
- [ ] Alias and credential packages complete with existing-card evidence.
- [ ] Plans 07/08/12 handoffs and independent QA/rerun complete.

## Discoveries

- Decision 020 blocks alias storage/display contract + all identifier migrations.
- Plan 08 owns physical card batch/register; Plan 15 owns alias/credential history.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Split from fixture Plan 05. | Separate data and approval risks. | Identifier implementation cannot ride fixture approval. |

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
4. Implement opaque credential/digest/revocation history and scoped resolver.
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