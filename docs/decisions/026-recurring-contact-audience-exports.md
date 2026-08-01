# Decision 026: Recurring Contact Audience Exports

Status: Review
Date: 2026-08-01
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Related: Decisions 012, 013, 017, 018, 022 and 025
Approval evidence: Pending named approver review.

## Decision Requested

Replace monthly spreadsheet manipulation for WhatsApp broadcast-list maintenance
with a first-class, policy-driven contact audience workspace. SIMS produces a
privacy-reduced Google Contacts CSV, a stable pseudonymous contact mapping and an
explainable delta against the last published audience. SIMS does not send WhatsApp
messages or claim delivery confirmation.

## Current Process and Problem

Centre operators maintain one broad team broadcast list and another list for
Property pool-team sevadars. Pool membership exceeds 1,000 people and includes many
infrequent attendees. Operators export pool assignments, combine attendance, apply a
rule such as more than two attendance days in the last 18 months, compare against
last month's contacts, review additions/removals, add management/test recipients,
deduplicate shared family mobiles, replace names with stable `*0001` labels and
import Google Contacts CSV to a phone. WhatsApp changes are then made manually.

This process is slow, hard to repeat and easy to misapply. Current SIMS has no
authoritative audience policy, international phone normalisation, stable alias,
snapshot or delta model.

## Decision

### Audience policy

Each centre configures versioned `contact_audience_policy`:

- purpose and label, such as `ALL_TEAMS` or `PROPERTY_POOL_ACTIVE`;
- selected centre/event context and effective assignment as-of date;
- selected team IDs and membership mode:
  - `ANY_SELECTED`: at least one effective as-of occupancy in selected teams, with any
    additional team allowed;
  - `ONLY_SELECTED`: at least one selected-team occupancy and no effective occupancy
    outside selected teams;
  - `SELECTED_AND_OTHER`: at least one selected-team occupancy and at least one
    effective occupancy outside selected teams;
- optional role/status inclusion;
- optional attendance criterion from Spec 07, including count unit, rolling window,
  comparison operator, threshold, event/capture/confidence filters and as-of date;
- contact purpose/preference rule, shared-number policy and unresolved-number action;
- centre-scoped supplemental management/test recipients with owner, reason,
  effective dates and review expiry;
- output adapter/version, bounds, retention and required approvers.

Team membership uses effective-dated ordinary assignments from Decision 025/Spec 06,
including `ACTIVE` open-ended and `CLOSED` rows whose end includes as-of date; it does
not mean status enum `ACTIVE`. It never uses rotation proposals or current frontend
state. Attendance criterion may be
disabled for maintained audiences where active assignment alone is sufficient.

### Phone selection and deduplication

- Source member contact keeps raw value. Export consumes validated purpose-approved
  E.164 value from Spec 03; it never strips to last digits or guesses international
  country.
- One output row represents one normalised dialable number. Shared family number is
  exported once.
- Number qualifies when at least one linked subject qualifies and contact policy
  permits use. Conflicting contact preferences, uncertain ownership/country or
  mixed centre scope enter `REVIEW_REQUIRED`; system does not choose silently.
- Invalid, missing, opted-out/suppressed and uncertain numbers appear in preview
  reason counts but not phone-operator CSV.
- Supplemental real recipients live in protected centre data, never code or Git
  fixtures. They require same communication-purpose/preference and number-level
  suppression checks as member contacts; “management” cannot bypass opt-out. Synthetic
  delivery-check recipients use reserved test sinks and are visibly classified; they
  cannot be mistaken for real people.

### Stable privacy labels

- Phone-facing name is stable pseudonymous alias such as `*0001`; real names, member
  IDs, team, attendance and qualification reason are absent from Google Contacts CSV.
- Alias belongs to centre + audience + stable recipient anchor. For an unshared
  member contact, anchor is canonical member. For a shared number or ambiguous
  continuity, alias change requires review.
- Valid phone update for same unshared anchor keeps alias and produces
  `PHONE_CHANGED`. Alias retired from an anchor is reserved and never reassigned to
  unrelated recipient; gaps are acceptable.
- Width expands before sequence exhaustion. Sorting is by numeric alias sequence,
  never name or phone.
- Pseudonym reduces casual disclosure on phone but is not anonymisation. Alias/phone
  export remains protected personal data with bounded retention and access audit.

### Monthly snapshot and delta

Audience run states:

```text
DRAFT -> EVALUATING -> REVIEW_REQUIRED | READY -> PUBLISHED
DRAFT | EVALUATING | REVIEW_REQUIRED | READY -> CANCELLED
PUBLISHED -> SUPERSEDED
```

- Evaluation freezes policy version, centre/as-of context, assignment and attendance
  revisions, contact normalisation version, supplemental-recipient revision and
  result hash.
- Preview shows counts and reason groups: qualified, below attendance threshold,
  wrong membership mode, missing/invalid/uncertain number, suppressed, shared-number
  review, supplemental and test.
- Operator resolves review items and approves exact snapshot. Policy/data change
  rejects stale approval and requires rerun.
- First publication is full baseline. Later publication compares with prior current
  snapshot under compatible policy and emits `ADDED`, `REMOVED`, `PHONE_CHANGED`,
  `UNCHANGED` and `REVIEW_REQUIRED`.
- Material policy, parser or scope change marks delta incompatible and requires full
  refresh. It must not present thousands of policy-caused changes as person updates.
- Published snapshot stays immutable. Corrections create successor; no overwrite.

### Outputs

One publication can generate two separately authorised outputs:

1. **Phone operator package:** Google Contacts CSV with pseudonymous alias and one
   E.164 phone field, plus alias-level add/remove/change instructions. No real name,
   attendance, team or management rationale.
2. **Restricted reconciliation report:** canonical subject references, real display
   names where permitted, source teams, attendance calculation, contact state,
   shared-number links and delta reasons. Requires `sensitive.read` and is never
   supplied to phone-only operator by default.

Google Contacts headers, UTF-8 encoding, phone type/value fields and empty-value
behaviour come from versioned approved golden sample. CSV formula-leading cells are
field-specific: phone value is server-generated trusted E.164 matching
`^\+[1-9][0-9]{1,14}$` and kept unchanged for Google import; alias matches strict
`^\*[0-9]+$`. Phone package permits no untrusted free text. Restricted report
neutralises every untrusted formula-leading string. Exact-byte SHA-256, row count,
adapter version and expiry are recorded.

## Primary Operator Journey

1. Open `Contact audiences`; select saved audience and monthly as-of date.
2. Review policy summary: teams/membership mode, attendance rule, contact rule,
   supplemental recipients and prior published baseline.
3. Run evaluation. System computes complete base cohort, including zero-attendance
   people, then displays qualification and review reasons.
4. Resolve uncertain/shared-number and stale supplemental-recipient items. No CSV
   editing becomes authority.
5. Preview current list and delta. Large or policy-incompatible change triggers
   explicit full-refresh warning and second approval where configured.
6. Publish immutable snapshot; download only authorised package.
7. Phone operator imports Google Contacts, follows pseudonymous delta and records
   manual completion/exception. SIMS records attestation, not WhatsApp delivery.
8. Next month's run defaults to same approved policy with new as-of date and prior
   published snapshot.

## Security, Privacy and Reliability

- Generation requires centre-scoped `reports.read` plus dedicated
  `contact_audiences.generate`; restricted reconciliation download additionally
  requires `reports.export` and `sensitive.read`.
- Phone operator may receive only phone package through separately scoped permission.
  Role name alone grants nothing.
- Preview, review decisions, publication, download and completion attestation are
  audited without raw phones in logs.
- Row, byte, run-time and review-item limits are explicit before approval. More than
  1,000 pool members must work without unbounded in-memory generation.
- Outputs are `TRANSIENT`, encrypted where persisted, short-lived, checksum-bound,
  legal-hold aware and deleted under approved TTL. Download links expire.
- Direct WhatsApp/Google APIs, contact sync and delivery tracking are out of initial
  scope. Import remains operator-controlled.
- Checked-in `apps/backend/app/data/seva_register_tenure.json` appears to use
  low-entropy phone-derived keys. Privacy/Security must determine provenance and
  remove it from runtime authority before contact-audience implementation. Do not
  reuse or transform those keys for matching, aliasing or migration.

## Alternatives Rejected

- Export names and phones directly: rejected; exposes unnecessary identity to phone
  operator and loses stable device workflow.
- Deduplicate by raw string: rejected; `04...` and `+61...` can be same number while
  international forms need country-aware parsing.
- Reuse aliases by row number each month: rejected; removals shift every later label.
- Include unknown/ambiguous numbers automatically: rejected; risks wrong-country or
  unintended household messaging.
- Make last month's CSV authoritative: rejected; policies and source records live in
  SIMS. Prior publication is comparison baseline only.
- Automate WhatsApp updates: rejected for initial scope; no approved provider/API,
  delivery semantics or phone-device control exists.

## Migration and Open Approval Questions

- Import prior alias/phone list through one reviewed bootstrap. Match normalised
  number first, then use restricted person-assisted review; never infer identity from
  last digits.
- Approve exact Google Contacts golden sample and phone-import instructions.
- Approve contact-purpose/preference policy and treatment of unknown preference.
- Approve shared-number conflict policy and who may resolve it.
- Approve default audience definitions, team IDs and whether examples use `> 2` or
  `>= 2` distinct attendance days over 18 calendar months.
- Approve supplemental management/test recipient owners, expiry and review cadence.
- Approve maximum audience/run/output size, delta alert thresholds and TTL.

## Acceptance Evidence

- `ONLY_SELECTED`, `ANY_SELECTED` and `SELECTED_AND_OTHER` return expected subjects
  from effective-dated multi-team assignments, including future-ending `CLOSED`
  occupancy and excluding past-ended rows.
- Attendance example over 18 months includes zero-attendance cohort and handles exact
  threshold, reversals, corrections and centre timezone deterministically.
- Australian and international E.164 numbers export correctly; shared number appears
  once; uncertain/conflicting number enters review.
- Supplemental real recipient with missing preference or active suppression is
  excluded/reviewed under same policy as member contact.
- Alias remains stable month to month. Unique person's changed phone keeps alias and
  appears as `PHONE_CHANGED`; alias never moves to unrelated person.
- Phone package contains no real name, member ID, team or attendance data.
- Full baseline and compatible monthly delta reproduce from frozen revisions. Policy
  change forces full refresh.
- Stale/concurrent publication, replay and oversized run fail without partial current
  snapshot or output.
- Formula, scope, permission, audit, checksum, expiry and cleanup tests pass.
- Google import preserves validated leading `+` E.164 values; malicious/untrusted
  restricted-report cells are neutralised without changing phone package format.
