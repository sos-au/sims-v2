# Community, Members and Families

Status: Approved
Approval evidence: User approved Spec 03 on 2026-08-01 with terminology comments only; user-facing references in outcome and implementation summary use "sangat".
Primary scope label: parity/enhancement
Target phase: v1 parity

## Outcome

Operators can maintain accurate sangat, address and family records, detect likely
duplicates before creation and manage household relationships without exposing
records across centres.

## Implementation Status

- Implemented today: sangat, family and centre-linked profile foundations;
  household suburb/state/postcode owned on `family` (Decision 031); every
  sangat person must belong to a family; `birth_year` and `current_occupation`
  are person-level sources, while duplicate Sevadar columns remain in schema;
  family phone-tree forms use protected File storage with replacement history.
- Specified but not implemented: complete duplicate candidate review, provisional
  attendance-subject linking and reversible merge coverage; dedicated family
  address PATCH.
- Known gap: current identity matching and merge evidence do not yet cover every
  attendance, intake, card and temporary-subject relationship. Legacy
  `sangat_address` rows may still exist but are not the suburb authority.

## Scope

- Member profile, contact preferences, status and soft deletion.
- Contact points preserve raw values and derive purpose-scoped normalised values,
  country certainty and validation state for search, communication and export.
- Canonical person-level birth year and current occupation on Member, including
  non-sevadar and waitlist use.
- Age-band rules may use birth year for annual review windows. Exact birthday triggers
  require separately approved date-of-birth collection, purpose, access and retention;
  system must not invent day/month from birth year.
- Household address (suburb, optional state/postcode) is owned by the family
  (Decision 031). Every active sangat person belongs to exactly one current
  family. Person write paths do not set suburb on `sangat_address`.
- No new street-address capture or address-field expansion without explicit schema,
  Product and Privacy review.
- Family create, assign/move and phone-tree data with historical membership periods.
  Creating a family requires suburb; operators may create a new family and move
  members instead of in-place family address PATCH (deferred).
- Duplicate candidate search and explicit operator confirmation.
- Temporary attendance subjects remain separate from permanent members until an
  explicit reviewed link or promotion is approved.
- Guardian is explicit typed relationship/evidence where centre policy requires it;
  “Parent” contact must not be assumed to be legal guardian without reviewed state.
- Hosted multi-centre profile visibility and check-in lookup, subject to actor
  scope; local deployments do not expose another centre by default.
- Profile import/update with duplicate review before creating or moving identity.
- Guided pre-save identity search using normalised phone/email, legacy ID, name,
  family context and fuzzy name/address signals.
- Controlled merge workflow that preserves attendance, documents, cards, QR
  history, audit events and source-to-survivor mappings.

## Invariants

- Member belongs to one home centre unless an explicit multi-centre policy exists.
- Family/member centre consistency is checked at each membership write. Historical
  membership retains original centre-scope evidence after later audited home-centre
  move.
- Family membership uses `[effective_from, effective_until)` periods. Unknown legacy
  start remains null/unknown, never guessed, and is treated as unbounded past for
  overlap checks. A member has at most one household effective at any instant.
- Household move atomically closes prior and opens successor at same instant,
  preserving prior membership without gap or overlap.
- Prior household links are not deleted. Corrections need actor, reason and immutable
  before/after evidence.
- Address values for suburb/state/postcode have one explicit owner: the family.
  Legacy person `sangat_address` suburb rows are backfilled into families and are
  not independently editable. Street address remains out of scope.
- Member birth year/current occupation are canonical. Existing Sevadar duplicates
  stay retained and frozen until a separately approved reconciled removal.
- Soft-deleted members are excluded by default but retained for history.
- Duplicate candidates never merge automatically.
- Every merge records source IDs, surviving ID, actor, reason and reversible mapping.
- Contact preference and sensitive fields are policy-shaped in responses/exports.
- A member's home centre remains distinct from any authorised operational centre;
  visibility does not silently move ownership.
- Parent-managed satellite operations may use an authorised operational centre
  different from the member's home centre. The selected centre and access basis
  are recorded; home-centre ownership remains unchanged.
- Linking or promoting a temporary attendance subject across centres requires
  authorised access to both centres, an ownership decision and an audit event;
  operational visibility never moves home-centre ownership implicitly.
- First name plus mobile is never treated as a primary identity key; mobile numbers
  may be shared, reused or entered incorrectly.
- Phone storage preserves operator-entered value and records parsed E.164 value,
  country/region basis, parser version and `VALID`, `INVALID` or `UNCERTAIN` result.
  Search formatting is not export normalisation. Local default country may assist
  parsing only when source format and centre policy make that basis explicit; it must
  not guess country for ambiguous international numbers.
- Primary and alternate phone purpose are explicit. A communication export selects
  only approved phone purpose and contact-preference state; missing preference or
  uncertain number follows policy-defined review/exclusion, never silent inclusion.
- Normalised phone is not unique. Shared family/reused numbers remain linked to each
  source member. Conflicting preferences, countries or ownership enter review rather
  than choosing one person silently.
- Phone changes keep prior normalised value and effective history needed for audited
  recurring-contact deltas. Old values are not identity aliases or login credentials.
- Missing guardian/form data follows centre policy as block, review task or not
  applicable. Frontend warning alone cannot claim requirement enforcement.

## UX

- Search by name, phone, email and known legacy ID.
- Show likely matches before save with reason and confidence.
- Require explicit "none of these are the same person" confirmation.
- Family roster supports add/remove with clear centre and relationship context.
- Family record supports one current phone-tree form with replacement and removal.
- Family roster shows current and historical household periods; move closes current
  period instead of erasing it.
- Forms preserve entered values after validation errors.
- Contact fields show raw value, interpreted international form and country basis
  before save when interpretation changes dialling meaning. Shared-number warning
  names no out-of-scope person.

## Acceptance

- [ ] v1 member/family workflows have API and browser parity tests.
- [ ] Cross-centre family assignment is denied.
- [ ] Family moves preserve prior links and enforce maximum one active/time-
  overlapping household per member under boundary and concurrent writes.
- [ ] Existing current family links migrate to open-ended periods without inventing
  history; unknown start stays unknown and available source history keeps provenance.
- [ ] Interval tests cover `[start, end)` boundaries, null/unknown legacy start,
  same-instant move, concurrency and historical centre scope after home-centre move.
- [ ] Member/sevadar API and UI use Member birth year/current occupation. Sevadar
  duplicate columns remain frozen and reconciliation reports disagreements.
- [ ] Legacy shared addresses fan out to independently owned values/rows. No new
  street-address field or capture workflow enters this scope.
- [ ] Hosted multi-centre lookup exposes only fields permitted by profile-visibility
  policy and records the access.
- [ ] Local profile rejects cross-centre lookup unless an explicit local mode
  enables it.
- [ ] Import/update cannot change home centre without an audited review action.
- [ ] Duplicate warning appears before creating a likely duplicate.
- [ ] Strong candidate matches require selecting an existing profile or an audited
  override reason before creation.
- [ ] Possible matches show explainable reasons and a clear "not the same person"
  confirmation.
- [ ] Merge transaction re-links attendance, documents, cards, QR history, intake
  rows, candidate decisions and temporary subjects/assignments, or produces a
  quarantined exception; it never silently drops records.
- [ ] Merge is reviewed, audited and reversible in pre-production.
- [ ] Merge conflicts involving active cards or QR tokens revoke/void the old
  credential before replacement and cannot leave two active credentials.
- [ ] Cross-home-centre merges and temporary-subject promotions require explicit
  authorised review of both centres, preserve home-centre ownership and produce
  dual-centre audit evidence; default behaviour is deny.
- [x] Family/phone-tree document is uploaded, replaced, protected and removed through
  the family-scoped API and Sangat screens.
- [ ] Sensitive contact data is masked for roles without permission.
- [ ] Australian local and `+61` forms resolve to same E.164 value only under explicit
  Australian parsing basis; valid Indian/other international numbers retain their
  country code and ambiguous values stay `UNCERTAIN`.
- [ ] Shared phone values remain legal. Exports can deduplicate by normalised number
  without merging people, leaking family membership or discarding conflicting
  contact preferences.
- [ ] Raw, normalised, country basis, parser version, preference and effective phone
  history survive audited correction and support deterministic snapshot deltas.
- [ ] Birth-year age rules identify annual threshold cohort without claiming exact
  birthday; exact-date rule returns `UNKNOWN` unless approved full date exists.
- [ ] Guardian requirement distinguishes parent/guardian/unknown and is enforced by
  service or creates explicit task according to versioned centre policy.
- [ ] Lists paginate, filter and return stable empty/error states.

## Plan

1. Confirm canonical Member person fields and freeze duplicate Sevadar writes; do not
   drop columns in this scope.
2. Define canonical member identity and duplicate signal weights; do not use name
   plus mobile as a key.
3. Add candidate service, pre-save search and review endpoint.
4. Add field-level validation and audited override workflow.
5. Implement reversible merge service covering all dependent records.
6. Add effective-dated family membership, close/move workflow and no-overlap guard.
7. Fan legacy shared addresses out to owners after schema review; add no new street
   capture.
8. Add the approved family phone-tree document relationship and protected file flow.
9. Add two-centre and migration reconciliation tests.
10. Add versioned phone parsing, purpose/preference and shared-number review contract;
    migrate raw values without inventing country codes.
