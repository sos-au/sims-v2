# Notifications, Digital Forms and Criteria Alerts

Status: Draft
Primary scope label: deferred/enhancement
Target phase: After reports and documents

## Outcome

Operators can receive bounded, explainable alerts about missing/expiring
documents and other approved criteria, while digital forms can supplement but
not silently replace required document evidence.

## Scope

- Rule definitions and versioning.
- Missing/expired document checks, age/eligibility conditions and centre scope.
- In-app and email delivery adapters.
- Provider adapters for approved SES or ACS delivery without provider calls in
  domain routes.
- Document metadata needed to evaluate missing, expiring and age-based rules.
- Delivery status, retry, suppression and unsubscribe policy.
- Digital form definitions, submissions, validation and versioning.
- Audit of rule evaluation and notification outcomes.

## Non-goals

- No unbounded notification fan-out.
- No automated safety/eligibility decision without review policy.
- No AI-generated domain mutation.
- No email provider choice before delivery/security approval.

## Acceptance

- [ ] Rules are typed, versioned, bounded and centre-scoped.
- [ ] Rules can query document type, expiry, completion, age and centre/satellite
  scope using authoritative metadata.
- [ ] A repeated run is idempotent and does not spam recipients.
- [ ] Delivery failure becomes visible terminal state after bounded retries.
- [ ] Suppression/privacy preferences are respected.
- [ ] Digital forms preserve submitted version and audit trail.
- [ ] Missing data is reported as unknown, not silently assumed complete.

## Plan

1. Complete document metadata, certificate state and report selectors first.
2. Define rule and notification contracts, including age/form-version inputs.
3. Add in-app delivery and bounded job state.
4. Add SES/ACS adapter only after provider/security decision; keep route handlers
   provider-neutral.
5. Add forms as a separate versioned vertical slice.
