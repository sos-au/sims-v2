# Mobile Wallet ID Cards

Status: Draft
Owner: Lead developer
Approvers: Product, Centre Operations, Security, Privacy, Platform, QA
Date: 2026-07-28
Authority/spec: [Spec 05](../../product-specs/05-documents-certificates-id-cards.md),
[Spec 17](../../product-specs/17-qr-compatibility-security.md),
[Decision 006](../../decisions/006-qr-token-compatibility.md),
[Decision 015](../../decisions/015-lan-https-and-card-url-compatibility.md),
[Decision 021](../../decisions/021-id-card-batch-and-distribution-lifecycle.md),
[Plan 08](08-media-documents-reporting-runtime.md),
[Plan 09](09-attendance-provenance-and-lan-https.md),
[Plan 10](10-audit-evidence-foundation.md),
[Plan 15](15-identifiers-and-qr.md),
[Plan 18](18-testing-strategy-and-quality-gates.md)
Scope label: enhancement/security
Approval evidence:
Supersedes:
Superseded by:
Feature branch:

## Purpose

Add an optional mobile-wallet ID-card distribution channel after the physical card
and QR-credential foundations are complete. A sevadar may use a SIMS-issued pass in
Apple Wallet or Google Wallet for convenience, reducing forgotten cards and
avoidable printing or reprinting without weakening check-in or centre-scope controls.

Wallet distribution supplements plastic-card distribution. It must not remove,
delay, disable or become a prerequisite for Plan 08 physical-card issue, print,
handover, parity acceptance or release. A sevadar may hold a plastic card, a wallet
pass or both according to approved policy, but every operation retains a plastic or
manual fallback.

This is a wallet pass feature, not a payment feature. Use Apple Wallet and Google
Wallet wording only; never call the implementation Apple Pay or Google Pay.

## Progress

- [ ] Specs 05/17 approved; Decisions 006/015/021 accepted or ratified.
- [ ] Product and Centre Operations approve wallet distribution as optional,
  supplemental and non-blocking for physical-card parity/release.
- [ ] Security/Privacy approve data flow, consent, visible fields, provider handling,
  retention/deletion and residual lost-device risk.
- [ ] Platform approves provider account ownership, production connectivity,
  signing credentials, update endpoints, supported devices and support ownership.
- [ ] Plan 08 physical card/register/headshot/template handoff accepted.
- [ ] Plan 15 wallet-purpose QR credential/resolver/revocation handoff accepted.
- [ ] Plan 09 trusted HTTPS and Plan 10 audit-writer handoffs accepted.
- [ ] Plan 18 migration-driven test isolation and quality-gate handoff accepted.
- [ ] Provider format and data-classification spike completed without production
  credentials or real sevadar data.
- [ ] Package feature branch and first-red evidence recorded; plan set `Active`.
- [ ] Packages 1-6 completed with provider, migration, browser and device evidence.
- [ ] Independent QA completed on final immutable candidate; findings corrected on a
  new candidate and full required suite rerun.
- [ ] Handoff accepted without changing Plan 08 physical-card release gates.

Unchecked items remain planned until linked evidence exists.

## Discoveries

- Wallet passes and static barcodes remain copyable display artefacts. Apple passes
  may sync through iCloud and register from several devices. Google account/device
  controls and screenshot restrictions do not stop older clients or another camera.
- Provider updates do not establish current validity. Apple push delivery is not
  guaranteed; Google changes appear on later sync and expiry processing may lag.
  Every check-in must resolve the opaque QR credential against current SIMS state.
- Apple Wallet and Google Wallet have different issuance, signing, update and
  observation models. SIMS needs one domain lifecycle and separate provider adapters.
- Apple supports an approved headshot derivative as a generic-pass thumbnail, but
  it is embedded in the signed, unencrypted pass package and omitted on Apple Watch.
- Google headshot use needs provider confirmation. Ordinary Generic passes may use
  object-scoped Secure Private Images, while Generic Private Pass has a different
  payload/update model and does not use Secure Private Images.
- Apple pass updates require a publicly reachable HTTPS web service and production
  APNs. Google save/update flows also need provider connectivity. LAN-only/offline
  centres cannot receive a wallet-support claim merely from split-DNS LAN HTTPS.
- Provider registration/callback signals are observations, not authoritative proof
  that a person installed, retained, viewed or removed a pass.
- Neither provider guarantees issuer-driven remote deletion of an already
  distributed pass, screenshot, forwarded package or cached image.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-28 | Treat mobile wallet as a supplemental distribution channel. | Plastic cards remain needed for accessibility, offline operation and fallback. | Wallet failure/refusal never changes physical-card eligibility, state or parity acceptance. |
| 2026-07-28 | Use provider adapters behind a provider-neutral SIMS wallet service. | Apple and Google formats, credentials and update APIs differ. | Domain lifecycle, consent, audit and QR authority remain in SIMS. |
| 2026-07-28 | Use a distinct wallet QR credential for each provider pass instance. | Lost-device, sharing or provider compromise should not force plastic-card reissue. | Channel-specific loss revokes that wallet credential; subject/security ineligibility may revoke all credentials. |
| 2026-07-28 | Treat provider passes as multi-device artefacts, not device-bound credentials. | Apple sync and Google account/device policies do not provide reliable universal device binding. | One provider pass/object may appear on several devices; selective device revocation is never promised. |
| 2026-07-28 | Keep visible pass fields minimal and versioned. | Passes can appear on lock screens, screenshots, backups and account sync. | No birth date, address, phone, email, emergency contact, internal ID or broad profile data is allowed. |
| 2026-07-28 | Keep SIMS QR resolution authoritative. | Provider display/update state can be stale or offline. | A displayed active status or valid provider signature cannot authorise check-in. |

## Non-goals

- Replacing plastic cards, removing printable workflows or making wallet support a
  physical-card parity/release gate.
- Payment, Apple Pay, Google Pay, NFC access control or stored-value behaviour.
- Treating phone possession, provider account, provider signature, callback or pass
  display as SIMS identity, authentication or authorisation.
- Public self-service onboarding, broad profile access or account recovery.
- SMS/email delivery unless an approved notification plan owns it.
- Reusing plastic-card QR token secrets for wallet passes.
- Storing provider issuer credentials in Git, logs, fixtures or pass packages.
- Claiming screenshot prevention, anti-copying, remote wipe, selective-device
  revocation or guaranteed provider update delivery.
- Shipping organisation-wide issuer secrets to centre laptops or offline instances.
- General mobile-app development or App Store/Play Store application scope.

## Context and Contracts

### Ownership and Supplemental Invariants

- Plan 08 owns physical card register, batch, output, print, handover, headshot and
  template foundations. This plan consumes them and never writes physical print or
  handover state as a side effect of wallet operations.
- Plan 15 owns QR credential schema, issuance, digest, resolver and revocation
  history. Before Package 2, its handoff must define wallet purpose, provider-pass
  linkage and multiple independent credentials without transferring token authority.
- Plan 09/Decision 015 own trusted HTTPS and card URL compatibility. Package 1 must
  choose a publicly reachable hosted issuer/update profile or explicitly mark
  LAN-only/offline profiles unsupported for wallet issuance and updates.
- Plan 10 owns canonical audit writing. This plan supplies wallet event contracts,
  not a competing audit store.
- Wallet configuration is disabled by default. Base app startup, CI, fixture seed,
  physical card issue/print/distribution and release must pass with no provider
  credentials, issuer accounts or provider network access.
- Wallet consent refusal, withdrawal, provider denial, unsupported device/account,
  outage or revocation never suppresses plastic-card issue, reprint or manual
  verification.
- Plastic loss/damage/reprint affects plastic credential state only. Wallet loss or
  consent withdrawal affects wallet state only. Sevadar deactivation, expiry,
  centre-transfer policy or subject-level security revocation may invalidate every
  applicable channel through an explicit reason-based policy.

### Provider Baseline

- Apple target: `generic` pass style with QR barcode. Do not use `storeCard`, which
  is intended for loyalty, discount, points or gift-card accounts.
- Google target: `GenericClass`/`GenericObject` with `GENERIC_OTHER`, only after
  Google confirms classification and permitted handling of display name, sevadar
  reference and headshot. Do not use `LoyaltyObject` without a genuine rewards
  programme.
- Pass wording identifies a SIMS-issued sevadar membership/ID presentation. It must
  not imply Apple/Google issued or verified a government ID, campus ID, corporate
  badge or person identity.
- QR is the shared barcode format. Value stays short, opaque and server resolved.
  Provider-specific rotating/security barcodes may be evaluated later but cannot
  create different check-in authority.
- Apple signing needs an Apple Developer account, Pass Type ID, matching certificate
  and private key, Team ID and current Apple trust chain. Updatable passes also need
  random serial/authentication values, public HTTPS registration/update endpoints
  and APNs handling.
- Google needs an approved Wallet issuer, Issuer ID, enabled API and least-privilege
  service identity. Prefer provider-supported keyless/workload identity where the
  approved hosting profile permits; otherwise use a rotated server-held key.
- Google production access requires provider review. Apple has no equivalent shared
  pass sandbox; use isolated test identifiers/certificates and approved test devices.
- Reverify current provider contracts before Plan approval because pass formats,
  policy, APIs and review requirements can change.

Official provider research baseline:

- [Apple generic pass](https://developer.apple.com/documentation/walletpasses/creating-a-generic-pass)
- [Apple pass build](https://developer.apple.com/documentation/walletpasses/building-a-pass)
- [Apple distribution and updates](https://developer.apple.com/documentation/walletpasses/distributing-and-updating-a-pass)
- [Apple update web service](https://developer.apple.com/documentation/walletpasses/adding-a-web-service-to-update-passes)
- [Google Generic passes](https://developers.google.com/wallet/generic)
- [Google Secure Private Images](https://developers.google.com/wallet/generic/use-cases/secure-private-images)
- [Google Generic Private Pass](https://developers.google.com/wallet/generic-private-pass)
- [Google publishing access](https://developers.google.com/wallet/generic/test-and-go-live/request-publishing-access)

### Domain and Lifecycle Contract

- Each provider pass instance references exactly one immutable Plan 15 wallet QR
  credential reference. The credential may become active, revoked or expired; pass
  history is never relinked to a different credential or deleted.
- A provider pass instance is not a device instance. Apple serial registrations and
  Google account/device copies are observations attached to one provider pass/object.
- Apple serial numbers, per-pass web-service authentication values, Google object
  suffixes, enrolment operation IDs and provider references use random opaque values.
  No payload identifier embeds a SIMS UUID, display ID, centre, email or other PII.
- Local eligibility states are `REQUESTED`, `ACTIVE`, `FAILED`, `EXPIRED` and
  `REVOKED`. Consent withdrawal or security action may move every non-revoked state
  to `REVOKED`; local QR revocation takes effect before provider invalidation.
- Provider synchronisation is separate:
  `NOT_CREATED -> CREATE_PENDING -> CURRENT | CREATE_RETRYABLE | TERMINAL_FAILURE`;
  `CREATE_RETRYABLE -> CREATE_PENDING` only after provider-reference reconciliation;
  `CURRENT -> UPDATE_PENDING -> CURRENT | UPDATE_FAILED`;
  `UPDATE_FAILED -> UPDATE_PENDING` on bounded retry; any created/pending state may
  move to `INVALIDATION_PENDING -> INVALIDATED | INVALIDATION_UNCONFIRMED`.
  A late provider create/update completion after local revocation schedules
  compensating invalidation and can never reactivate the QR credential.
- A timed-out or lost create response is treated as possibly created. Reconciliation
  queries the deterministic provider reference before retry; local revocation moves
  `CREATE_PENDING`, `CREATE_RETRYABLE` and uncertain `TERMINAL_FAILURE` operations to
  invalidation/reconciliation until absence or provider invalidation is evidenced.
- Provider observations are separate append-only events such as link created,
  package downloaded, Apple registration/unregistration, Google object created and
  best-effort Google add/delete callback. They include source/confidence and never
  assert verified human installation.
- Every provider mutation uses a bounded operation record with idempotency key,
  payload hash and states `PENDING`, `IN_PROGRESS`, `SUCCEEDED`,
  `RETRYABLE_FAILURE` or `TERMINAL_FAILURE`. Local commits and provider calls use an
  outbox/reconciliation boundary; they are never presented as one atomic transaction.
- Lost responses return the existing result for the same key/hash. A reused key with
  different payload is a conflict. Retry count, backoff, timeout and retained
  operation rows are bounded.
- Issue eligibility is versioned and reason based. Minimum checks: active sevadar,
  approved centre relationship, active versioned consent, approved visible-field
  policy, active wallet QR credential, approved template/provider profile and no
  conflicting provisioning/revocation operation.
- Consent withdrawal revokes wallet credentials and requests provider invalidation;
  it does not revoke or suppress plastic cards. Consent records policy/template/data
  version, actor, time and withdrawal.
- Centre transfer, subject expiry/deactivation and security incident follow an
  approved matrix defining update, channel-only revocation or all-channel revocation.

### Pass Data and Privacy Contract

- Candidate visible fields are approved display name, centre, sevadar display
  reference, status/expiry, QR and headshot. Package 1 decides required/optional
  fields separately for Apple and Google; templates cannot hard-code unapproved data.
- Apple uses the approved Plan 08 headshot derivative as a generic-pass thumbnail.
  It is absent on Apple Watch and remains visible inside a copied `.pkpass` package.
- Google headshot release is blocked until Google confirms whether SIMS may use an
  ordinary Generic pass with one object-scoped Secure Private Image. If Google
  requires Generic Private Pass, revise and reapprove Packages 3-5 because image,
  payload and update contracts differ.
- Never put headshot, QR secret or other PII in a Google save URL/JWT. Pre-create the
  object and use a minimal ID-only save JWT where supported.
- Omit Apple location, beacon and relevant-date metadata unless separately approved,
  because those fields can surface a pass on the lock screen. For Google, require
  unlock-to-view and request screenshot ineligibility where supported, while
  documenting older-client and external-camera limits.
- Raw `.pkpass`, Google JWT or provider object payloads contain credentials and/or
  approved PII. Return them only through authorised issuance, do not include them in
  evidence/test artefacts, and delete transient server copies after bounded expiry.
  If operational retention is later required, it needs encrypted restricted storage,
  access audit, hard retention/deletion and credential revocation rules. Evidence
  stores only redacted metadata, version, provider reference and digest.

## Risks and Concerns

- **Privacy exposure:** passes can appear on locked phones, screenshots, backups and
  account sync. Mitigation: explicit consent, minimal fields, no relevance metadata,
  unlock controls where available and clear residual-risk wording.
- **Cloning and sharing:** QR codes, install links and packages can be photographed or
  forwarded. Mitigation: server validation, authorised staff/kiosk confirmation,
  separate revocable credentials, rate limits and no bearer-token identity claim.
- **Stale display:** text/photo/status can lag SIMS. Mitigation: resolver trusts SIMS
  state; freshness SLA, provider-error queue and operator warning are explicit.
- **Lost phone:** server revocation does not erase cached name/photo or all copies.
  Mitigation: revoke across every known/unknown copy, request Apple void/minimal
  update or Google inactive/expired state, and state remote-deletion limits in consent.
- **Provider dependency:** accounts, APIs, certificates and policy can change.
  Mitigation: provider-neutral domain, pinned integrations, policy review, expiry
  monitoring and permanent plastic/manual fallback.
- **Credential compromise:** Apple signing/update credentials and Google service
  identity can issue/update passes. Mitigation: central secret custody, environment
  separation, least privilege, provenance, rotation overlap and revoke-all fallback
  when blast radius cannot be proved.
- **Connectivity mismatch:** local centres may lack public update reachability or
  provider internet. Mitigation: approved hosted issuer/update boundary and an
  explicit unsupported status for offline-only wallet profiles.
- **Equity/accessibility:** not every sevadar has a supported phone/account or wants
  provider disclosure. Mitigation: voluntary consent, plastic availability, plain
  instructions and no wallet-only operational dependency.
- **Operational burden:** platform accounts, provider reviews and support can expire
  or fail. Mitigation: named legal owner/admin/custodian roles, offboarding, pilot
  centres, support runbook and renewal alerts.
- **Provider observation uncertainty:** callbacks/registrations are incomplete and
  best effort. Mitigation: record source/confidence and reconcile without asserting
  exact device inventory or installation.

## Ordered Packages

Every package must shrink its allowed paths to exact files before activation, name
no-touch paths, first failing command/evaluation, verification result, evidence path,
recovery and handoff.

### Package 1: Product, Privacy and Provider Decision

Prerequisite: none beyond this Draft. Allowed paths: wallet decision/privacy docs,
`docs/templates/wallet-provider-decision.md`,
`scripts/validate_wallet_provider_decision.py`, validator fixtures, Spec 05/17
references and this plan only. No-touch: application code, schemas, provider
accounts/credentials, fixtures and release workflows.

Checklist schema requires explicit value, approver and evidence link for: provider
classification, supplemental/plastic fallback, data fields/regions/subprocessors,
consent/withdrawal, account/legal owner, admins/custodians/offboarding, hosted and
unsupported connectivity profiles, visible-field policy, retention/deletion,
credential recovery, stale-display SLA and incident/revoke-all response. Missing,
blank, `TBD` or unapproved required values fail closed.

First red:
`python scripts/validate_wallet_provider_decision.py docs/wallet-cards/provider-decision.md`;
expected exit 1 with each missing/unapproved field named. Validator fixture tests
must also prove malformed, duplicate, unknown and expired approval entries fail.

Decide:

- supplemental channel policy, plastic/manual fallback and pilot centres;
- supported iOS/Android/Wallet/browser and hosted/LAN/offline profiles;
- active versioned consent, refusal, withdrawal and operator-assisted enrolment;
- Apple/Google visible fields, headshot requirement and lock-screen policy;
- every SIMS/provider data field, region, sync/backup, retention/deletion,
  subprocessors and provider account access;
- legal account owner, provider admins, secret custodians, support, recovery and
  offboarding;
- Google confirmation: ordinary Generic plus Secure Private Image versus Generic
  Private Pass, with written provider evidence;
- production issuer/update boundary; centre instances never hold organisation-wide
  issuer secrets;
- stale-display/update SLA and unsupported-profile behaviour.

Verify the dedicated command returns exit 0, then
`python scripts/validate_docs.py docs`; expected approved decision/privacy records
and no unresolved provider/data-flow blocker. Evidence:
`evidence/wallet-cards/package-1-provider-decision-<sha>/`. Recovery: create no
provider account or key until approval; abandon plan without affecting plastic cards.
Handoff: exact provider models, fields, profiles and account custody to Packages 2-4.

### Package 2: Domain Model and QR Handoff

Prerequisite: accepted Package 1 decision plus Plan 08 card/headshot handoff, Plan 15
wallet-purpose QR handoff and Plan 10 audit handoff. Allowed backend paths:
`app/models/wallet_pass.py`, `app/services/wallet_passes.py`,
`app/api/routes/wallet_passes.py`, forward migration and
`app/tests/test_wallet_pass_lifecycle.py`; API/client paths only as generated by the
approved contract workflow. No-touch: Plan 08 physical print/handover transitions,
Plan 15 QR schema/resolver authority, auth/session schema and provider adapters.

First red:
`uv run --locked --env-file .env.test pytest app/tests/test_wallet_pass_lifecycle.py -q`;
expected failures for independent channel revocation, immutable credential linkage,
consent, eligibility, state transitions, idempotency, wrong centre, concurrent issue/
revoke, transfer/deactivation and opaque provider identifiers.

Implement provider-neutral pass, operation, consent link and observation-event
models with bounded states and reconciliation. Plastic loss/reprint remains plastic
only; wallet loss/withdrawal remains wallet only; subject/security policy can revoke
all channels. Verify targeted tests, fresh/upgrade/rollback migration and Plan 08
physical-card regression tests. Evidence:
`evidence/wallet-cards/package-2-domain-<sha>/`. Recovery: downgrade before provider
objects exist or forward-fix while wallet remains disabled. Handoff: stable domain
and event contract to Packages 3-5.

### Package 3: Template and Payload Contract

Prerequisite: Packages 1-2 and Plan 08 approved headshot derivative/template
contract. Allowed paths: provider-neutral payload builders, versioned wallet template
assets/config and `app/tests/test_wallet_pass_payloads.py`. No-touch: raw source photo,
physical print templates, provider network clients and QR resolver.

First red:
`uv run --locked --env-file .env.test pytest app/tests/test_wallet_pass_payloads.py -q`;
expected failures for forbidden fields, internal/provider identifier leakage,
unapproved/missing required field, public Google headshot URL, QR/PII in save JWT,
oversized/malformed image, stale template and raw payload in logs/evidence.

Implement Apple generic-pass payload with approved thumbnail and conditional Google
Generic payload from Package 1 policy. Validate Apple Watch no-thumbnail layout,
provider dimensions, localisation, contrast, QR readability and offline/stale labels.
Verify deterministic redacted manifest/digest without retaining raw pass/JWT.
Evidence: `evidence/wallet-cards/package-3-payload-<sha>/`. Recovery: withdraw template
version, revoke affected wallet credentials if exposed and keep plastic flow active.
Handoff: immutable payload/template contract to Package 4.

### Package 4: Provider Adapters and Secret Boundary

Prerequisite: Packages 1-3 and approved hosted issuer/update boundary. Exact service
paths must be added before activation based on Package 1 architecture. Allowed scope:
dedicated wallet provider adapters, public Apple update-web-service endpoints, fake
provider tests and provider configuration. No-touch: route-inline provider calls,
centre-local issuer secrets, physical-card services, QR authority, trusted release
publisher and unrelated notifications.

Apple contract: signed generic package; random serial and separate web-service auth
value; device registration/unregistration; many-to-many registration state; APNs
push-token lifecycle; push as update hint only; changed-serials endpoint returning a
full current serial list plus opaque `lastUpdated` when `passesUpdatedSince` is absent,
only changed serials for a supplied opaque token, and 204 when no serial matches;
authenticated latest-pass fetch with separate `Last-Modified` and
`If-Modified-Since`/304 semantics; provider-prescribed device-library/pass
authorisation; 401/404 handling; certificate rotation/expiry. Collection
`lastUpdated` and pass-resource `Last-Modified` are not interchangeable.

Google contract: class/object creation; minimal ID-only save JWT; PATCH/PUT update;
inactive/expired state instead of delete; optional public-HTTPS add/delete callbacks
as best-effort observations; current provider-documented ECv2 signature verification;
expired `expTimeMillis` rejection; nonce/event deduplication; safe duplicate/retry
handling; issuer/service identity rotation and publishing-access status.

First red:
`uv run --locked --env-file .env.test pytest app/tests/test_wallet_providers.py -q`;
expected failures for unsigned/tampered Apple pass, missing/wrong auth token, duplicate
registration, changed-serial/update-tag/304 errors, forged/expired/replayed Google
callback, lost response, 401/403/404/409/429, timeout, quota, key overlap/expiry,
Google inactive update and secret/token logging.

Provider calls use dedicated wrappers with bounded timeout/retry and fake-provider
contract tests. Test and production accounts/keys are separate; access and key
version provenance are audited. Verify isolated Apple test identifier/device and
Google demo-mode/test-account evidence; do not call either a shared sandbox.
Evidence: `evidence/wallet-cards/package-4-providers-<sha>/`. Recovery: disable adapter,
rotate credential and reconcile operation/provider states. Handoff: provider
capabilities and uncertainty contract to Package 5.

### Package 5: Authorised Enrolment, Update and Revocation

Prerequisite: Packages 2-4 and approved public HTTPS profile. Allowed paths: wallet
Pydantic request/response models, centre-scoped API/service/UI, outbox worker and
`test_wallet_pass_workflow.py`; no general notification, profile search, auth bypass
or physical-card state writes.

Create an authenticated or operator-witnessed enrolment operation bound to eligible
sevadar, centre, provider, consent/template/data versions, actor/session or witnessed
device flow, idempotency key, payload hash and short expiry. A same-actor retry may
retrieve same result within expiry; another actor/account or conflicting payload is
denied. Do not claim downloaded Apple packages or Google save links become
uncopyable/single-use after delivery. Prefer pre-created Google object plus minimal
ID-only save JWT.

First red:
`uv run --locked --env-file .env.test pytest app/tests/test_wallet_pass_workflow.py -q`;
expected failures for consent refusal/withdrawal, inactive sevadar, centre transfer,
unsupported profile/device/account, copied/expired link, two-actor/two-device race,
duplicate operation, lost response, stale update, provider outage and concurrent
revoke/update.

Revocation immediately rejects QR resolution, then requests best-effort Apple
void/minimal update or Google inactive/expired state. It never claims remote removal.
Verify outbox crash/replay/reconciliation and physical-card regression tests.
Evidence: `evidence/wallet-cards/package-5-workflow-<sha>/`. Recovery: disable new
enrolment, drain/quarantine operations and preserve plastic/manual fallback. Handoff:
supported workflows and operator warnings to Package 6.

### Package 6: Device QA, Pilot and Operational Handoff

Prerequisite: Packages 1-5. Allowed scope: device/browser tests, support/incident
runbooks, monitoring and pilot configuration. No product feature expansion or
production rollout beyond approved pilot.

Test approved iOS/Android/Wallet/browser versions, Apple Watch layout where supported,
hosted and centre network profiles, install/add, QR scan/confirmation, update,
consent withdrawal, channel-only and all-wallet revocation, centre transfer, lost
phone, multiple devices, copied artefact/link, offline/stale display, provider outage,
account sync/removal callback uncertainty and key/certificate expiry.

First red evaluation fails if wallet issue/refusal/disablement/outage suppresses Plan
08 physical issue, print, distribution or reprint; if scanner accepts revoked/stale
wallet QR; or if operators cannot use plastic/manual fallback. Verify provider update
SLA and document residual failure without claiming update delivery or remote erase.
Evidence: `docs/role-reviews/plan-19-<final-sha>.md` plus redacted device/provider
artefacts. Recovery: stop pilot/issuance and retain physical/manual operation.
Handoff: named platform/support owners, renewal schedule, provider-account recovery,
privacy response and production recommendation.

## Concrete Steps

1. Approve governing specs/decisions and Package 1 provider/privacy/data-flow record.
2. Obtain Plan 08/09/10/15 handoffs; define exact package files and hosted boundary.
3. Create feature branch, capture Package 2 first-red evidence and set plan `Active`.
4. Implement provider-neutral lifecycle and migration while wallet remains disabled.
5. Implement approved templates/payloads without production keys or real user data.
6. Implement fake-tested provider adapters, then isolated Apple/Google test evidence.
7. Implement authorised enrolment, outbox reconciliation, update and revocation.
8. Run device QA and pilot; resolve findings on new immutable candidate and rerun.

## Validation

- Docs/provider decision, repository root: `python scripts/validate_docs.py docs`;
  expected approved authority links and no unresolved provider/data-flow blocker.
- Test DB/migration, repository root, after Plan 18 handoff:
  `python scripts/run_migration_runtime_tests.py --profile sqlite --database
  <unique-temp>/wallet-tests.db --fresh --upgrade --rollback-or-restore --workdir
  <unique-temp>`; launcher must bind one DB URL across test-database guard, Alembic and
  migration tests. Expected unique disposable path, successful migration/recovery and
  removed DB/WAL/SHM files.
- Negative DB/migration, repository root:
  `python scripts/run_migration_runtime_tests.py --profile sqlite --database
  apps/backend/.local/sims-dev.db --fresh --upgrade --workdir <unique-temp>`;
  expected non-zero refusal before Alembic starts, no development DB mutation and no
  generated migration artefact.
- Focused backend, `apps/backend`: run Package 2-5 test files named above; expected
  all lifecycle, payload, provider and workflow cases pass with no external calls
  outside fake/isolated provider lanes.
- Migration, `apps/backend`: fresh upgrade, representative upgrade and reviewed
  downgrade or backup/restore for wallet migration; expected row counts, FKs,
  credential references and operation states reconcile.
- Full backend, `apps/backend`: `uv run --locked ruff check .`,
  `uv run --locked ruff format --check .`, `uv run --locked mypy app`,
  `uv run --locked --env-file .env.test pytest`; expected zero failures, warnings or
  unexpected skips.
- Frontend, `apps/frontend`: `npm ci`, `npm run format`, `npm run lint`,
  `npm run typecheck`, `npm test`, `npm run build`; expected wallet disabled and
  enabled UI paths both pass without provider secrets in client bundles.
- Disabled-default/runtime, repository root: `docker compose config --quiet`,
  `docker compose build`; start base profile with all wallet config/network absent;
  expected health, plastic-card workflow and release gates unaffected.
- Apple: signed generic pass on approved test devices; registration/unregistration,
  production-APNs update path, stale/offline, certificate rotation and no-thumbnail
  Watch rendering evidence. Never use real sevadar data in test passes.
- Google: demo-mode class/object/save-JWT/update/inactive tests with approved test
  accounts, then publishing-access review; headshot path matches written provider
  classification.
- Security/privacy: secret and log scans, redacted manifests/evidence, random opaque
  identifiers, consent withdrawal, key rotation, revoke-all fallback and no raw pass/
  JWT retention.
- Browser/device: approved mobile viewports/devices, authorised and denied enrolment,
  QR staff/kiosk confirmation, copied-link race, multiple-device uncertainty, lost
  phone and plastic/manual fallback.
- Independent QA: reviewer targets immutable SHA plus template, migration, provider
  account/class and key-version identities. Any fix creates a new candidate; full
  required suite reruns before final `PASS`.

## Recovery

Wallet support stays disabled by default and can be disabled without affecting
plastic cards. Provider outage or unsupported profile produces explicit warning and
plastic/manual fallback; it never changes physical card state.

On lost phone or unknown copies, immediately revoke selected or all wallet
credentials according to verified blast radius, attempt provider invalidation/
minimisation and issue replacement only after identity check and new consent. Never
promise selective-device revocation, remote deletion, remote wipe, update delivery or
removal of cached headshots/screenshots.

On signing/service-identity compromise, stop issuance, identify affected provider
account/class, key version, pass instances and operation window. If provenance cannot
bound exposure, revoke all wallet credentials for that provider/environment. Rotate
keys with approved overlap, preserve redacted logs and resume only after Security/
Privacy approval. Never silently reuse a QR credential, relink pass history or patch
generated payloads by hand.

## Artefacts and Interfaces

Provider/channel decision, data-flow inventory, privacy notice/consent, field
allowlist, profile/device matrix, provider account/custody register, Plan 08/09/10/15
handoffs, wallet schema/API/client diffs, Apple generic template, approved Google
model/template, fake-provider harness, redacted payload manifests/digests, operation/
outbox reconciliation, device QA, support runbook, key/certificate expiry register,
incident runbook and non-blocking physical-card regression evidence.

## Final Evidence

Approved authority/provider decision; exact files/commands/results; migration counts;
template/provider/key versions; Apple isolated-device and Google demo/publishing
evidence; consent/field approval; QR resolver/audit samples; no raw pass/JWT evidence;
iOS/Android/Watch install/update/revoke traces; stale/offline and multiple-device
results; lost-phone recovery; plastic-card/manual fallback; key rotation/revoke-all
test; independent QA disposition; skipped checks; residual risks; accepted handoffs.
