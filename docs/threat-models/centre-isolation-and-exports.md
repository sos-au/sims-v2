# Centre Isolation and Export Threat Model

Status: Draft

## Assets

Member contact data, family relationships, centre operations, reports, exports,
waitlist callers, rotation proposals and audit history.

## Required Controls

- Filter before detail, count, sort, aggregate and export.
- Validate every related ID belongs to the selected operational centre or an
  explicitly approved parent/satellite relation.
- Test unrelated centres A/B, parent/satellite scope, national, scoped, unscoped
  and expired roles.
- Do not trust frontend centre selection or client-provided role claims.
- Export only policy-shaped fields and freeze authorised scope at generation.
- Prevent CSV formula injection and unbounded export memory.
- Record export actor, scope, filters, version and result metadata.
- Return safe not-found/denied outcomes that do not leak another centre.
- Reauthorise background export workers at execution time.
