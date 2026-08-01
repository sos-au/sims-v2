# Parity and Scope

The parity register is the single planning list for v1 replacement and v2
enhancement scope. It must be updated when a feature is accepted, deferred,
retired or materially changed.

## Version Definitions

- `v1`: old running Django SIMS defined by Decision 003. Machine-specific source
  folder/repository names are not canonical terminology.
- `v2`: FastAPI/React application in current `sims-v2` repository.
- Early v2 prototypes, archive docs and migrated data are supporting evidence, not
  alternative meanings of v1.
- Register uses one approved v1 baseline ID. Its manifest records full source commit
  SHA or snapshot content digest, deployed artefact/configuration digest, database
  schema/version and observed workflow evidence. If source/deployment evidence differs,
  parity stays unresolved until Product owner plus Centre representatives select
  actual running baseline and QA verifies it.
- Old Django app had limited waitlist and no rotation. Current richer waitlist and
  rotation workflows are retained v2 enhancements; rotation has no v1 parity claim.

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

Each parity row must name frozen v1 Django code/workflow evidence, target v2
spec/implementation evidence and known differences. Enhancement rows cite relevant
prior outcome where one exists, or frozen baseline evidence of absence where feature
is v2-only, plus v2 contract/implementation evidence. "Implemented" without required
evidence does not establish parity or enhancement acceptance.

Current status is proposed until product and centre representatives approve the
register.
