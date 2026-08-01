# Plan 18 Mutation Pilot Compatibility Evidence

Target SHA: `233ce8d042eebde3f8f1586df9d9db97bf8b4d4d` (main before branch)
Branch: `main` (local compatibility pilot; no feature branch created)
Date: 2026-08-01

## Scope

- Candidate engine: `mutmut==3.4.0`.
- Runtime: Python 3.14.6, pytest 9.1.1, pinned project lock.
- Target: `app/services/auth.py`.
- Selection: covered lines and `app/tests/test_auth_service.py` unit tests.
- Bound: two workers, then one-worker single-mutant retry.

## Compatibility Result

- Mutant generation: PASS, 224 mutants generated.
- Clean selected tests: PASS.
- Mutant execution: FAIL CLOSED. All mutant processes returned `-11` and were
  classified as `segfault`, including one selected mutant with one worker.
- Mutation score: not produced. No survivor or killed-mutant claim made.

## Decision

Mutmut is not retained in project dependencies or CI. Select another pinned
engine, or isolate and resolve the Python 3.14 subprocess/runtime fault, before
activating mutation gates. Tool errors remain blocking under Plan 18 policy.
