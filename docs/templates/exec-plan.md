# <ExecPlan outcome>

Status: Draft
Owner:
Approvers:
Date:
Authority/spec:
Scope label:
Approval evidence:
Supersedes:
Superseded by:
Feature branch:

## Purpose

## Progress

- [ ] Baseline/reproduction captured.
- [ ] Spec approved.
- [ ] Package 1 complete:
- [ ] Package 2 complete:
- [ ] Independent QA complete:
- [ ] Rerun complete:
- [ ] Handoff complete.

Update each checkpoint. Unchecked till evidence exist.

## Discoveries

Record only discoveries that change scope, design, evidence or risk.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|

## Non-goals

## Context and Contracts

## Ordered Packages

Per package: prerequisite, exact allowed files/symbols, no-touch files, first
failing command + expected failure, bounded implementation, exact verification
command + expected result, evidence path, recovery, handoff.

## Concrete Steps

1.
2.
3.

## Validation

- Focused: working directory, environment, exact command, expected result.
- Broader: working directory, environment, exact command, expected result.
- Migration/runtime: Compose service/image/configuration, exact command, expected result.
- Browser/visual: route, viewport/device, actions, evidence path.
- Security/performance: fixture/load bounds, exact command, threshold.
- Independent QA: immutable target SHA, report path, required rerun checks.

## Recovery

State idempotence, partial failure, rollback, migration recovery, data restore,
feature flags, support, incident containment.

## Artefacts and Interfaces

## Final Evidence

Delivered behaviour, commands/results, QA disposition, residual risk, skipped
checks, uncertainty, follow-up.

Before `Approved`: all headings present, decisions/specs pass approval, package
dependencies and file ownership do not overlap, red/green commands include
expected results, validation/recovery executable, named approval evidence linked.
Supersession fields blank or reciprocal backlink pair validates. Set `Active` only
from `Approved`, with populated approval evidence, feature branch, red baseline.
Set `Completed` only after independent appended `PASS` on one immutable SHA/tag/
manifest/digest target, full required rerun, accepted Final Evidence.