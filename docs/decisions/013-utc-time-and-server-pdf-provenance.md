# Decision 013: UTC Time and Server PDF Provenance

Status: Review
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Security, QA, Product

## Decision Requested

Make attendance/audit time unambiguous and make generated profile sheets and
cards canonical, reproducible and auditable.

## Proposed Direction

- Store every instant as timezone-aware UTC in application and persistence
  contracts. Store centre-local business date separately where reporting needs it.
- Reject or normalise naive API datetime input at the boundary; never infer a
  timezone from the browser silently.
- Generate profile sheets and ID cards on the server from versioned templates and
  approved fonts/assets.
- Record actor, UTC generation time, template version, effective data snapshot
  identifier/hash, output checksum and resulting file ID.
- Store the rendered PDF as an immutable file artefact subject to access policy;
  later profile changes do not rewrite historical output.
- Support field redaction/visibility at template policy level, not ad-hoc client
  code.

## Current Evidence

Current models use naive `datetime.utcnow()` defaults and some route/service code
does the same. Existing report planning mentions PDF output but does not yet
define canonical generation provenance or immutable artefacts.

## Open Decisions

- PDF rendering engine and supported font bundle.
- Which profile-sheet/card outputs must be retained versus regenerated.
- Snapshot representation: revision ID, canonical JSON hash or both.
- Redaction rules for each role and document/template type.

## Acceptance Evidence

- Database round-trips preserve UTC offsets or normalise to UTC by explicit rule.
- DST and cross-centre tests preserve the same instant and correct business date.
- Identical input/template/assets produce byte-stable or equivalently checksummed
  output under documented renderer constraints.
- Generation audit evidence identifies actor, template, data state and artefact.
