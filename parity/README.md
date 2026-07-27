# Parity and Scope

The parity register is the single planning list for v1 replacement and v2
enhancement scope. It must be updated when a feature is accepted, deferred,
retired or materially changed.

- [`v1-v2-register.md`](v1-v2-register.md): feature-by-feature disposition.
- [`migration-reconciliation.md`](migration-reconciliation.md): data quality,
  dry-run and cut-over controls.
- [`acceptance-matrix.md`](acceptance-matrix.md): cross-cutting release gates.

## Disposition Rules

- `Keep`: v1 outcome retained; acceptance test required.
- `Enhance`: v1 outcome retained with an approved v2 improvement.
- `Defer`: not required for current release; hidden from release claims.
- `Retire`: intentionally removed; owner, reason and user communication required.
- `Replace`: different implementation with equivalent or stronger outcome.

Current status is proposed until product and centre representatives approve the
register.
