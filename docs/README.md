# SIMS Documentation

Status: Planning baseline for review
Date: 2026-07-26
Owner: Lead developer

## Purpose

This directory = canonical planning + delivery docs for SIMS v2. Defines what build, why, how legacy parity measured, which v2 enhancements kept, what evidence needed before feature accepted.

## Authority Order

Docs conflict? Use this order:

1. Accepted decision records in `decisions/`.
2. Approved product specs in `product-specs/`.
3. ExecPlans with `Status: Active`; `exec-plans/active/` also holds Draft, Review
   and Approved plans awaiting activation.
4. Architecture/boundary docs, threat models, role reviews, parity/migration
   registers, legacy/archive material = evidence only. Authority only when
   incorporated by accepted decision or approved spec.

Active plans execute authority but cannot change accepted decision/approved spec.

No doc claims production readiness, security, compliance or parity without scoped executable evidence.

Every revised spec must split implemented behaviour from target behaviour. Outcome, Scope or API list = intended scope unless Implementation Status section + evidence say otherwise.

## Delivery Method

Every behaviour change follows:

```text
understand -> approved spec -> red test/evaluation -> minimum implementation
-> focused green -> refactor -> integration/runtime proof -> independent QA
-> correction/rerun -> broader gates -> accepted handoff
```

Dev uses short-lived feature branches from protected `main` where the provider plan supports it. Current private monorepo uses governance controls until provider branch protection is available: no direct `main` push except approved migration/emergency with recorded evidence, pull request + applicable CI/QA evidence before merge, remote feature branch deleted after merge, local branch deleted only after confirming merge + pruning stale remote refs. Abandoned branches reviewed then deleted, or kept explicitly with owner + expiry. Release branches stay only while support line active.

## Approval Gate

Canonical states:

- Decision: `Draft -> Review -> Accepted | Rejected`; `Draft | Review | Accepted -> Superseded`.
- Product spec: `Draft -> Review -> Approved | Rejected`; `Draft | Review | Approved -> Superseded`.
- ExecPlan: `Draft -> Review -> Approved -> Active -> Completed | Abandoned`;
  any non-terminal state may become `Superseded` with replacement link.
- `Active -> Completed` needs appended QA `PASS` on one immutable target after
  full required suite/rerun, plus accepted Final Evidence. `FAIL`/`BLOCKED` cannot complete.

Legacy mapping: `Draft for review`, `Proposed direction`, `Ready for implementation`
-> `Review`; qualified `Draft - ...` -> `Draft`. None is approval. Normalise first.

Implementation starts only when all apply:

- governing decisions `Accepted`, with approval evidence or ratification when legacy
  record predates this gate;
- A retirement-only Review decision may scope-block only its explicitly named
  retirement amendment;
  unrelated work under accepted decisions remains available.
- spec `Approved` via docs-only pull request naming Product, Technical and QA approvers, plus Security/Privacy where relevant;
- ExecPlan `Approved`, then `Active` only after branch creation + red evidence capture;
- required template headings present, traceability links resolve;
- open product/security questions resolved or explicitly scoped out;
- independent reviewer did not author the implementation.

No agent self-approves. Approval metadata + pull-request evidence part of record. Empty evidence sections stay unchecked. Planned evidence never reported as passed.

Specs and plans entering `Review` must match their templates. Existing Draft artefacts may upgrade incrementally in delivery order, but cannot reach `Approved` until planned documentation-conformance CI gate passes.

Use feature specification template for bounded work. Use active ExecPlan for authentication, authorisation, files, audit, migration, deployment, cross-centre changes, reliability work, or any multi-session scope. Tour EOI + allocation work uses [`exec-plans/active/13-tour-eoi-and-event-allocation.md`](exec-plans/active/13-tour-eoi-and-event-allocation.md).

## Document Map

| Area | Canonical location | Purpose |
|---|---|---|
| Architecture | [`architecture.md`](architecture.md) | Stack, boundaries, deployment, non-goals. |
| Architecture details | [`architecture/`](architecture/) | Identity, data, tenancy, runtime contracts. |
| Decisions | [`decisions/`](decisions/) | Durable decisions + open decisions. |
| Parity | [`parity/`](parity/) | v1-to-v2 feature matrix + migration scope. |
| Feature specs | [`product-specs/`](product-specs/) | Functionality contracts + acceptance. |
| Threat models | [`threat-models/`](threat-models/) | Security, privacy, abuse, recovery controls. |
| Active plans | [`exec-plans/active/`](exec-plans/active/) | Living implementation plans. |
| Completed plans | [`exec-plans/completed/`](exec-plans/completed/) | Closed plans + evidence. |
| QA | [`role-reviews/`](role-reviews/) | Independent review findings + reruns. |
| Templates | [`templates/`](templates/) | Spec, ExecPlan, QA formats. |
| Historical material | [`archive/`](archive/) | Superseded docs kept for provenance. |

## Current Build Direction

- Local authentication canonical. Provider-neutral identity records must allow future MFA + SSO adapters without coupling RBAC to any provider.
- v1 parity required before retiring or replacing legacy workflows.
- Waitlist + rotation kept as v2 enhancements, not reverted to v1 behaviour. Their improved data model + workflows become acceptance baselines.
- Schema may change before production only via data-preserving forward migrations. Destructive or wholesale rewrites need accepted decision, reconciliation evidence, tested rollback or restore proof.
- API boundaries stay Pydantic-validated. Business rules live in services; scoped reads live in selectors; frontend state never authoritative.
- Dependency versions unfinalised until stable/LTS runtime selection, package security review, lockfile strategy + upgrade governance approved.
- SQLite laptop operation + MySQL hosted operation remain claims only where both migration + runtime evidence exists.

## Scope Labels

Each spec has one primary label:

- `parity`: v1 behaviour to preserve;
- `enhancement`: accepted v2 improvement;
- `security`: required control;
- `reliability`: failure, recovery or operational control;
- `migration`: data conversion or reconciliation;
- `deferred`: known scope outside current release;
- `retired`: intentionally not carried forward, with owner + rationale.

## Review State

These docs = planning baseline for user review. Not approval to implement, deploy, merge or change production data. Each spec must move `Draft -> Review -> Approved` before implementation.
