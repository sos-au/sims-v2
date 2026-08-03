# Plan 18 Mutation Gate Exception

Target SHA: `172f373a6b8df5fcaf28ece810024bb2c21807fe` (main)
Recorded: 2026-08-02
Disposition: proposed exception; mutation gate remains fail-closed and inactive

## Evidence

- `mutmut==3.4.0` generated 224 mutants; all mutant processes returned `-11`.
- `mutmut==3.7.0` generated 224 mutants; all mutant processes returned `-11`.
- Clean selected authentication tests passed for both attempts.
- No mutation score, survivor claim or killed-mutant claim is made.
- Existing records:
  - `evidence/testing/plan-18-mutation-pilot-233ce8d/summary.md`
  - `evidence/testing/plan-18-mutation-pilot-a0632a5/summary.md`

## Tool Assessment

The pinned Python 3.14.6 stack does not produce trustworthy mutmut execution
results. Mutmut 3.7.0 exposes `--max-children` but no supported multiprocessing
start-method control and defaults to `fork`. The import-time SQLite engine
hypothesis was not changed or accepted as a production refactor; changing
runtime lifecycle only to satisfy an incompatible mutator would add unverified
behaviour risk.

## Proposed Exception

- Reason: two pinned mutmut versions fail closed with SQLite/CPython `-11`
  subprocess errors on the required Python 3.14.6 stack; no score exists.
- Compensating verification: 60% backend coverage floor, strict warnings and
  skip/xfail handling, migrated SQLite integration tests, real-cookie
  authorisation matrices, browser denial coverage, generated contract checks and
  independent QA review of high-risk decision paths.
- Owner: Lead developer.
- Approver: Security and QA approval required before exception activation.
- Expiry: 2026-11-01, or earlier when a supported mutator/runtime combination
  produces bounded non-error results.

This record does not activate an exception or close Package 5. Pull-request,
scheduled and release mutation gates must not claim a score while approval is
absent. Tool errors continue to fail closed.
