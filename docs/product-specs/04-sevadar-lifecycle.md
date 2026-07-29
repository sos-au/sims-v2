# Sevadar Lifecycle and Profile

Status: Draft
Primary scope label: parity/enhancement
Target phase: v1 parity

## Outcome

Operators can register, verify, update, search and retire sevadars with complete
skills, languages, certificates, availability, emergency contacts and seva
history while preserving member identity and centre boundaries.

## Scope

- Register from existing member or create new member after duplicate review.
- Status, initiation, induction, verification and availability.
- Skills, languages, certificate metadata and expiry queries.
- Emergency contacts and person-level attributes.
- Active seva history, explicit operational-centre placement and centre-aware search.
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
- Check-in policy evaluates current certificate state at the authoritative service
  boundary, not only in the UI.

## UX

- Guided registration with duplicate candidates.
- Sections for identity, contacts, skills, languages, certificates, availability
  and emergency contacts.
- Clear required/expired/missing document indicators.
- Search by area, skill, certificate, availability and status.
- Read-only roles never receive misleading write controls.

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

## Plan

1. Sweep member/sevadar schema ownership and stale fields.
2. Add service-layer registration, import and profile mutation commands.
3. Add catalogue/admin and certificate requirement rules.
4. Model check-in policy context and waiver/review state.
5. Add API, UI and export field-shaping contracts.
6. Add state, expiry, centre and audit tests.
