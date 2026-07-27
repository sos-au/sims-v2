# Data, Identifiers and Time

## Identifiers

- Internal IDs are opaque and globally unique.
- Tokens are separate opaque secrets and never substitute for IDs.
- Human references are domain-specific and immutable after publication.
- Legacy IDs remain in migration mappings, not new domain authority.

## Time

- Persist instants as timezone-aware UTC.
- Persist centre-local business date separately when date boundaries matter.
- Store timezone/locale context for generated reports and cards.
- Test DST gaps/folds, Australian date boundaries and historical timestamps.

## State

State transitions are explicit services with allowed transition tables,
idempotency where retried, append-only history where required and correction
paths rather than destructive edits.
