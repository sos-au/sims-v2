# Plan 18 Mutation Pilot Compatibility Evidence

Target SHA: `a0632a599d4f535d60de9c5af97ccb70cb72b6ba` (main)
Execution: disposable detached worktree; no project dependency or CI change
Date: 2026-08-02

## Scope

- Candidate engine: `mutmut==3.7.0`.
- Runtime: Python 3.14.6, pytest 9.1.1, pytest-cov 6.2.1 and Coverage.py 7.15.2.
- Target: `app/services/auth.py`.
- Selection: covered lines and `app/tests/test_auth_service.py`.
- Bound: one worker with `--max-children 1`; temporary timeout and process-title
  settings; generated workspace removed after the run.

## Compatibility Result

- Clean selected tests: PASS, 9 tests.
- Mutant generation: PASS, 224 covered mutants generated.
- Mutant execution: FAIL CLOSED. All 224 mutant processes returned `-11` and
  were classified as `segfault`.
- Trace location: SQLite connection setup through SQLAlchemy, including
  `sqlalchemy.engine.default.connect` and CPython `_sqlite3`.
- Mutation score: not produced. No survivor or killed-mutant claim made.

## Decision

Mutmut 3.7.0 is not retained in project dependencies or CI. The second pinned
candidate does not provide a trustworthy mutation result on the exact Python
3.14.6 stack. Mutation gates remain blocked until an engine and execution
environment produce bounded, non-error results. Tool errors fail closed under
Plan 18 policy.
