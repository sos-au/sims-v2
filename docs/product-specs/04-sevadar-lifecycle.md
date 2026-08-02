# Sevadar Lifecycle and Profile

Status: Approved
Approval evidence: User approved Spec 04 on 2026-08-01 under Decision 019; current defaults remain in force pending implementation evidence.
Retirement amendment: Decision 028 (`Review`) retires unintended availability scope;
current approved contract is unchanged until decision acceptance. No further
availability development is authorised.
Primary scope label: parity/enhancement
Target phase: v1 parity

## Outcome

Operators can register, verify, update, search and retire sevadars with complete
skills, languages, certificates, weekday availability, emergency contacts and seva
history while preserving member identity and centre boundaries until Decision 028 is
accepted. After Decision 028 acceptance and AV-02-07 `RETIREMENT_ACTIVE`, the
retirement target removes weekday availability.

## Scope

- Register from existing member or create new member after duplicate review.
- Status, initiation, induction and verification.
- Skills, languages, certificate metadata and expiry queries.
- Emergency contacts and person-level attributes.
- Until Decision 028 acceptance, weekday availability remains in current approved
  scope; no new availability development is authorised.
- Retirement target, effective only after Decision 028 acceptance and AV-02-07
  `RETIREMENT_ACTIVE`: availability is
  removed from v2 target scope. After acceptance, existing backfill rows are migration
  evidence only and must not be shown, edited, imported or used operationally.
- Active seva history, explicit operational-centre placement and centre-aware search.
- Derived current, scheduled, ending, past and cancelled seva presentation from
  authoritative assignment dates/status; routine allocation hands off to team-wise
  workflow.
- Certificate-gated check-in requirements as an enhancement.
- Parameterised certificate-gated check-in by centre, event, seva area or role,
  with explicit missing/expired/waived outcomes.

## Invariants

- Sevadar references exactly one member.
- Member and sevadar home-centre ownership cannot drift. A separately recorded
  operational placement may allow authorised parent-centre maintenance of a
  satellite sevadar without changing home ownership.
- Certificate expiry and required fields are validated by service rules.
- Catalogues are typed and centre-scoped where configured.
- A retired/deactivated sevadar cannot receive new assignments or check-in.
- Historical attendance and assignments remain readable.
- Sevadar profile is assignment history/correction view, not ordinary allocation
  authority. Routine add/move/replace/end actions use Spec 06 team transition so old
  assignment closure and resulting vacancies cannot be missed.
- Sevadar lifecycle status and seva assignment lifecycle status are separate. Retiring
  a sevadar blocks new assignments but does not rewrite assignment history. Retirement
  with current or scheduled assignments must preview and close/cancel them through
  one bounded all-or-nothing Spec 06 retirement transition. If affected assignments
  exceed interactive bound, retirement is blocked until separate Ends complete; it
  must not use partial-success bulk chunks.
- "Current seva" is derived for selected centre-local as-of date. UI must not choose
  only most recently created active row or hide other valid assignments/conflicts.
- Check-in policy evaluates current certificate state at the authoritative service
  boundary, not only in the UI.

## UX

- Guided registration with duplicate candidates.
- Until Decision 028 acceptance, sections include identity, contacts, skills,
  languages, certificates, weekday availability and emergency contacts. After
  Decision 028 acceptance and AV-02-07 `RETIREMENT_ACTIVE`, the retirement target has
  no availability section.
- Clear required/expired/missing document indicators.
- Until Decision 028 acceptance, search includes area, skill, certificate,
  availability and status. After Decision 028 acceptance and AV-02-07
  `RETIREMENT_ACTIVE`, availability is removed.
- Read-only roles never receive misleading write controls.
- Profile shows each assignment's team, post, inclusive dates and derived display
  state. Routine allocation opens `Seva allocation` with sevadar preselected;
  permission-gated correction remains separate and records reason/history.

## Acceptance

- [ ] v1 profile fields and workflows have parity coverage.
- [ ] Registration cannot create an unreviewed likely duplicate.
- [ ] Certificate expiry and required-at-check-in rules are deterministic.
- [ ] Centre can configure which certificate types gate which check-in contexts.
- [ ] Missing, expired, pending-review and approved-waiver states have distinct
  outcomes and audit evidence.
- [ ] Cross-centre profile access follows policy and audit rules.
- [ ] Sevadar records retain explicit home and operational centre context;
  parent-inherited satellite access cannot silently move ownership.
- [ ] Search is paginated and bounded.
- [ ] Skills remain available in UI or an explicit retirement decision is approved.
- [ ] All profile mutations have change history.
- [ ] Profile, team board and assignment report agree on scheduled/current/ending/
  past/cancelled assignments, including future-ending `CLOSED` rows.
- [ ] Retirement cannot leave current or scheduled assignments occupying posts; one
  bounded atomic preview resolves them or retirement is rejected without partial
  changes. Above bound, separate Ends must complete before retirement.
- [ ] Profile routine move/replace cannot save independent role, end date or status
  changes outside Spec 06 transition command.
- [ ] After Decision 028 acceptance and `RETIREMENT_ACTIVE` handoff, availability tab,
  section, input, API field, filter and operational read are removed; old backfill
  rows remain only in reconciled migration evidence.

## Plan

1. Sweep member/sevadar schema ownership and stale fields.
2. Add service-layer registration, import and profile mutation commands.
3. Add catalogue/admin and certificate requirement rules.
4. Model check-in policy context and waiver/review state.
5. Add API, UI and export field-shaping contracts.
6. Add state, expiry, centre and audit tests.
7. Replace profile-first routine allocation with team-workflow handoff and retain
   explicit correction/history view.
8. Apply Decision 028 availability retirement and remove unintended backfill paths;
   do not add replacement scheduling capability.
