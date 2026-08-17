# Decision 032: Retire sevadar skills

Status: Accepted
Date: 2026-08-17
Supersedes: the skill scope in Specs 02 and 04 and PAR-004
Approval evidence: Product decision confirmed in the implementation request.

## Decision

Sevadar skills are not part of the v2 product. The `skill` catalogue and
`sevadar_skill` relation are removed from the operational schema. Existing skill
rows are not migrated into another structure.

## Consequences

- API requests and responses contain no skill fields.
- No admin catalogue, fixture seed, legacy import or migration writer may create
  skill rows.
- Historical migration revisions remain archive evidence and are not rewritten.
- The retirement migration fails when existing skill rows need explicit disposal;
  it must not silently lose or copy those rows.
- Compose development startup explicitly disposes retired rows from approved
  `.local/sims-dev.db` before migration; other environments remain fail-closed.
- Languages, certificates, documents, experience and seva history remain supported
  through their existing paths.
