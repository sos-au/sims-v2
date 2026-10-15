# Decision 036: Edit a household address in place

Status: Accepted
Date: 2026-10-16
Owner: Lead developer
Approvers: Product, Architecture
Amends: [Decision 031](031-family-owned-household-address.md) — the clause
"Family suburb edit via dedicated PATCH is deferred; operators may create a new
family with the correct suburb and move members", which withholds any direct
edit of a household address.
Approval evidence: accepted by the Lead developer on 2026-10-16, after the only
working edit path was found to be an unintended one and was closed. Sign-off
from the named approvers is not separately recorded and remains outstanding.

## Decision Requested

Decision 031 made the household address family-owned and deferred the edit,
naming a workaround: mint a replacement household with the correct suburb and
move every member across. Settle whether a household address may instead be
corrected in place.

## Problem

The deferred edit left no sanctioned way to fix a household's suburb, and the
named workaround is disproportionate to the usual cause, which is a typo or a
suburb recorded before the catalogue was tightened. Replacing a household:

- destroys its `FAM-` reference and issues a new one, so any card, export or
  report carrying the old reference no longer resolves
- detaches and reattaches every member, which writes a membership change per
  person for an address correction nobody disputes
- loses the household's own audit history, because the surviving record is a
  different row

In practice operators used a path the decision did not intend. The sevadar edit
screen offered an editable Suburb field, and `PATCH /sevadars/{id}` routes it
through `set_family_suburb_for_sangat`, so editing any member who happened to
be a sevadar rewrote the whole household's address. That satisfied the letter
of Decision 031 — the write landed on the family, not the person — while
contradicting its intent, and it was unavailable to a household with no sevadar
member. The field is now read-only on that screen, which removes the last
working path and makes the deferral untenable.

## Proposed Direction

Add `PATCH /api/v1/families/{family_id}`, accepting `suburb`, optional `state`
and optional `comments`, carrying `sangat.write` scoped to the household's
centre and recording a `family.update` audit event per changed field.

- The postcode is never accepted from the caller. It is resolved from the
  suburb catalogue through `validate_suburb`, so it cannot drift from the
  suburb it belongs to.
- An omitted `state` keeps the household's own, so correcting a spelling
  cannot silently move a household interstate.
- The household keeps its `FAM-` reference, its members and its history.
- Replacing a household remains available and is still the right action when
  the household genuinely changes, rather than when its record was wrong.

Everything else in Decision 031 stands: the address remains family-owned, a
person may not hold one, and no person may be left without a household.

## Consequences

- A household address becomes correctable by any operator holding
  `sangat.write` in that centre, where previously it took a replacement
  household or an unintended route through a sevadar record.
- The before and after of every address change is recorded against the
  household, which the replacement workaround could not provide.
- `set_family_suburb_for_sangat` keeps writing the family address from the
  sangat and sevadar create paths, where a suburb is supplied as part of
  establishing a household. That is unchanged and remains the only way a new
  household's address is set.
- `PATCH /sevadars/{id}` still accepts `suburb` and still writes it to the
  family. The screen no longer sends it, so the path is unused rather than
  closed. Removing the field from that request model is a separate change.

## Alternatives Considered

- **Keep the deferral.** Rejected: it leaves no way to correct a household with
  no sevadar member, and the cost of a replacement household is paid in lost
  references and history for what is usually a typo.
- **Re-open the sevadar screen's suburb field.** Rejected: it edits a household
  through whichever member is a sevadar, is unavailable to households without
  one, and reads as a person-level field, which Decision 031 explicitly
  forbids.
- **Accept a typed postcode alongside the suburb.** Rejected: two sources for
  one fact. The catalogue already pairs them, and accepting both invites a
  household whose postcode does not match its suburb.

## Migration Impact

None. No schema change: `family.suburb`, `family.state` and `family.postcode`
already exist and are already written by the create paths. No backfill, and
existing households are untouched until an operator edits one.

## Open Questions

- Whether `suburb` should be removed from `SevadarUpdate` and `SangatUpdate`
  altogether, so the household address has exactly one write path. Left open
  because both are also used when establishing a household, where a suburb is
  legitimately part of the request.
- Whether an address change should notify the centre, given it changes a
  household's location for every member at once. No notification is built.

## Status of Implementation

Implemented: `PATCH /api/v1/families/{family_id}`, `GET
/api/v1/families/{family_id}`, the household detail page at
`/families/{familyId}`, and the now read-only suburb field on the sevadar edit
screen. The open questions above are not implemented.
