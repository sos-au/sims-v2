# Plan 16 Browser Runner Handoff

Target SHA: `1c371c7ed22ba21783de8ed3673ae3099aefdde5` (main before branch)
Branch: `docs/plan-16-browser-handoff`
Date: 2026-07-29

## Scope

- Hand generic browser runner ownership to Plan 18.
- Keep Plan 16 ownership for authentication browser scenarios and Security/QA evidence.

## Handoff

- Plan 18 owns runner selection, configuration, runtime boot probes, artefact format,
  teardown checks and generic harness command.
- Plan 16 consumes that runner for sign-in, logout, logout-all, expired-session,
  pending no-access and cross-centre denial scenarios.
- Plan 16 remains responsible for auth acceptance evidence before production release.

## Boundary

- No authentication behaviour changed.
- No browser dependency or runner added in this handoff.
- Plan 18 Package 4 still must not activate until Plan 17 supplies the reviewed seed
  command and manifest.

## Verification

- `python scripts/validate_docs.py docs`: PASS.
- `git diff --check`: PASS.
