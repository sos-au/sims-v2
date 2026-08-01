# Plan 18 Supply-Chain Baseline

Target SHA: `b0d79d9e9d7f8b053a7dc757a198c7c8fd5d3175` (main)
Recorded: 2026-08-02
Hosted target run: [Application CI 30704525869](https://github.com/sos-au/sims-v2/actions/runs/30704525869)
Disposition: partial Decision 023 baseline PASS; full supply-chain gate remains open

## Commands

- `uv export --locked --no-dev --no-emit-project --format requirements.txt` for
  production backend dependencies.
- `uv export --locked --no-emit-project --format requirements.txt` for full
  backend dependencies.
- `uv export --locked --no-emit-project --format cyclonedx1.5` for production
  and full backend SBOMs.
- `uvx --from pip-audit==2.10.1 pip-audit --strict -r <export> --format json`.
- `npx --yes npm@12.0.1 ci --ignore-scripts --audit=false`.
- `npx --yes npm@12.0.1 audit --audit-level=high --json`.
- `npx --yes npm@12.0.1 audit --omit=dev --audit-level=high --json`.
- `npx --yes npm@12.0.1 sbom --package-lock-only --sbom-format cyclonedx`.

## Results

- Backend production export: 40 dependencies, zero pip-audit vulnerabilities.
- Backend full export: 55 dependencies, zero pip-audit vulnerabilities.
- Frontend full and production npm audits: zero info, low, moderate, high or
  critical vulnerabilities.
- Backend SBOMs: 42 production and 58 full components.
- Frontend SBOM: 784 components.
- Raw requirements, audit JSON and SBOM files are stored beside this summary.
- Target CI run passed backend, frontend, browser-runtime and repository jobs
  using pinned CI runtimes. It confirms npm `12.0.1` under target CI Node `24.18.0`;
  local scriptless installation used Node `26.5.0` and records an engine warning.

## Target Identity

- `apps/backend/uv.lock`: `d92bc147b5c397ee40da350ff969ea9ccfd4530d966764b63b4dc04d7e2169e0`.
- `apps/frontend/package-lock.json`:
  `210728e456476d87745c577f5cefd333e00dcab18ac2459ece0df80c7a987fcd`.
- Backend Dockerfile:
  `ad9f78ea2f53a27e443c5b2910307eebc8cac2447fb9c0cb214d13679c08e3c9`.
- Frontend Dockerfile:
  `be79010c7cb0fb892ed1abe289d87a8a6725e541ba020059b4533e16d92edc43`.

## Residual Risk

This baseline does not close Decision 023 or Plan 18. OSV-Scanner `2.2.4` and
Trivy releases/images still need exact immutable image identities and source/
image scans. Licence policy, SBOM review, exception-register matching, backend
scanner execution in CI and scheduled drift monitoring remain incomplete.
