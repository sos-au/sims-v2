# QA: <spec/change>

Status: In review
Reviewer:
Date:
Target commit/diff:
Target tag/release:
Target manifest digest:
Installer/package digests:
Fixture digest:
Spec/acceptance:

Target must be immutable commit SHA. Diff ranges use immutable SHAs. Built-target review also binds tag/release and every manifest/package/fixture digest. SHA alone not identify artefact bytes.

## Environment

Runtime, database, fixtures, browser/device, relevant config.

## Evidence Reviewed

Diff, tests, logs, migrations, API contracts, screenshots, runtime paths.

## Findings

| Severity | Location | Requirement | Evidence | Correction |
|---|---|---|---|---|

Use P0 critical, P1 high, P2 medium. Findings before overview.

## Checks

| Check | Result | Evidence |
|---|---|---|

## Gaps

Skipped/unavailable checks with reason, owner, residual risk.

## Verdict

Append target-specific verdict; never rewrite prior verdict. `PASS`, `FAIL` or `BLOCKED`. `PASS` needs every acceptance check passed, zero open P0-P2 findings, no skipped required check. `FAIL` means tested target violates acceptance. `BLOCKED` means unavailable environment, authority or evidence blocks disposition. QA not fix files, not mark findings resolved.

## Rerun

Implementer records correction/disposition; independent reviewer verifies closure. Rerun records date, reviewer, immutable target SHA/tag/digests, prior target, finding disposition, full required acceptance suite, exact commands/evidence, result, residual risk. Never overwrite prior findings, verdict, target or evidence. Append new target verdict. PASS only after all conditions hold on one immutable target.