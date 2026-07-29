# Decision 017: Site Scope, Effective Placement and External IDs

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Security, Product, QA
Accepted: 2026-07-28 local-auth foundation approval.

## Decision Requested

Build site-scoped authorisation + stable placement/external-ID contracts now. Not stop at org-scoped context.

## Recommendation

Build foundation now. SIMS: centre = operational site boundary. Centre isolation already control members, families, sevadars, attendance, documents, catalogues, reports, migration. Org-only context prove nothing about security or data contracts these workflows need.

## Contracts In Scope Now

- `OrganisationContext`: deployment/tenant identity. One org local mode, many orgs possible hosted mode.
- `SiteContext`: current centre/site selected or resolved for request. Never inferred from arbitrary entity IDs without ownership validation.
- Effective placement: principal-to-site assignment with role/permission scope, effective-from/effective-until, active/revoked state, grant source, audit actor. Resolution use current UTC time, reject overlapping ambiguous placements.
- External ID alias: `{system, namespace, entity_type, external_id, site_scope,
  entity_uuid, valid_from, valid_to, provenance}`. External IDs serve migration, cards, integrations. Never authenticate, never grant access. Overlapping valid bindings for same org, site scope, issuer/namespace, `external_id` and entity type always rejected. Unique active scoped-alias key database-enforced. Versioned revision atomically supersede/close predecessor before successor activate. Concurrent/conflicting revision quarantine for review. Same external value reusable in distinct site scope. Every resolver key must include org and site.
- External aliases = display/migration references only. Never authenticate. QR tokens, card bearer references, temporary check-in nonces = separate credential records with own issuer, site, expiry, revocation, replay rules. Alias reuse cannot authorise scan.
- API and audit context carry org, site, principal, placement, correlation info where applicable.
- Provisioning or authentication alone grants no domain permission. Principal with no
  active placement or role stays pending with zero effective domain access.
- Role/placement delegation has explicit grant ceiling: actor may grant only
  delegable permissions and site scope actor currently holds. Rejected grant changes
  no role, placement, target effective access or success audit; separate denied-policy
  evidence must be appended.
- Parent-centre placement inherits active satellite operational scope by default
  within one deployment. A narrower placement or explicit deny may remove a child;
  satellite placement never grants parent or sibling access. Every mutation still
  requires an explicit selected site context.

## Defer

- Cross-organisation delegation and complex inherited policy graphs. The approved
  same-organisation parent-to-satellite operational inheritance remains in scope.
- SSO/SCIM provisioning implementation.
- Complex placement scheduling beyond effective validity and explicit revocation.

## Hosted Profile Contract (Deferred from Phase 0)

Hosted multi-centre activation, not local Phase 0, must implement and test the same
parent/satellite semantics plus:

- National read and centre-scoped write placements compose per permission and site.
  National read never widens a centre-only write grant.
- Missing, malformed or ambiguous requested site scope denies single-resource and
  mutation access.
- Collection selectors intersect requested scope with authorised scope. Disjoint
  scope returns an empty collection without revealing out-of-scope existence.

Local Phase 0 may ship before hosted activation with one parent-centre subtree in
one laptop/server deployment. It rejects unrelated-centre and national grants;
parent-to-satellite inherited scope and explicit selected-site entry remain active.

## Acceptance Evidence

- Two-site tests prove read/write/file/report isolation.
- Hosted multi-site access and local parent-subtree mode use the same resolver with
  different allowed context sets.
- Parent-assigned users inherit active satellite scope by default; satellite-only
  users cannot reach parent or sibling centres; narrower/deny overrides are tested.
- Placement expiry/revocation change access without changing historical records.
- External-ID collisions block import/merge, not silently rewrite IDs.
- Overlapping time-valid aliases rejected or quarantined with collision evidence. Cross-centre and time-bound collision tests mandatory.
- Card, attendance, migration flows resolve aliases only after site policy.
- Temporary-card assignments, intake rows, candidate decisions, promotions = centre/issuer-scoped. Cross-centre linking need authorised review, never change home-centre ownership implicitly.
- Grant tests cover national and centre actors, delegable-permission/site ceilings,
  pending principals and atomic rejection with no role, placement, effective-access
  or success-audit write. Denial evidence still records the failed policy action.
- Before hosted activation, mixed national-read/centre-write, malformed/missing scope
  and empty collection-intersection cases pass through real route policy.
