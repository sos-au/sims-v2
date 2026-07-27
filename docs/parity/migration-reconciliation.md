# Migration and Reconciliation Plan

Status: Draft for review
Scope: Legacy SIMS data into v2 schema

## Rules

- Never treat a successful import command as migration acceptance.
- Legacy source remains read-only during rehearsal.
- Each run writes a versioned manifest and reconciliation report.
- No destructive wipe of an approved target without explicit operator choice.
- Ambiguous people, family links, certificates, documents and QR tokens enter
  a review queue; they are not silently guessed.
- Every imported row carries source system, source identifier, migration run and
  confidence/status metadata where practical.

## Pipeline

1. Inventory source tables, counts, nulls, duplicates and orphan references.
2. Extract to immutable staging files/database with checksums.
3. Normalise names, phones, emails, dates, centre codes and lookup values.
4. Generate duplicate candidates using bounded deterministic rules plus review.
5. Map source records to target IDs and produce unresolved-reference report.
6. Dry-run imports without mutating approved target data.
7. Reconcile counts, totals, hashes, relationships and representative samples.
8. Obtain centre owner sign-off for ambiguous and merged records.
9. Execute idempotent import in dependency order.
10. Run post-import reconciliation and block cut-over on unexplained variance.

## Required Reconciliation

- row counts per entity and centre;
- source-to-target ID map completeness;
- attendance totals and date ranges;
- active/inactive status totals;
- family/member cardinality;
- sevadar/seva/area relationships;
- waitlist status and contact-attempt totals;
- rotation proposal counts and actions;
- documents/photos/card/token metadata counts;
- checksums for exported source and target manifests;
- unresolved, duplicate and skipped record counts with reason.

## Rollback and Cut-over

Rehearsals are disposable. Once live data exists, use forward correction or a
versioned import rather than editing an applied migration. Cut-over requires a
freeze window, backup, restore rehearsal, operator checklist, reconciliation
sign-off and rollback trigger.
