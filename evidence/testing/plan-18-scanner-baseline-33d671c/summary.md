# Plan 18 Scanner Baseline

Target SHA: `33d671cfe788517090b9c3e158a4e4d363a4f828` (main)
Recorded: 2026-08-02
Disposition: OSV lock/export scan PASS; Trivy identity PASS; full scanner gate remains open

## Immutable Scanner Identities

- OSV-Scanner `2.4.0`: `ghcr.io/google/osv-scanner@sha256:bcb04b6bab5ab578898b3ff8b81b381e7961b1eac6aa87639b53aaea0d266003`.
  Docker manifest was resolved for Linux amd64. Container reported OSV-Scanner
  `2.4.0` and osv-scalibr `0.4.5`.
- Trivy `0.72.0`: `docker.io/aquasec/trivy@sha256:c6e969c5662a546ad5de4a73c2a6b7a7c627f86d916903e175aa623af5b97ada`.
  Docker manifest was resolved for Linux amd64. Container reported Trivy
  `0.72.0`.

## OSV Scans

Command:
`osv-scanner scan -L <lock-or-export> --format json`

- Backend production export: 42 packages, zero findings.
- Backend full export: 58 packages, zero findings.
- Frontend `package-lock.json`: 784 packages, zero findings.
- Raw JSON reports are stored in this directory.
- OSV report licence configuration remains disabled; these results are advisory
  scans, not licence approval.

## Boundaries

- Scans use committed target inputs from
  `evidence/testing/plan-18-supply-chain-b0d79d9/` and
  `apps/frontend/package-lock.json`.
- No dependency, application, Dockerfile or CI workflow changes were made.
- Trivy source scan and built-image scan were not run. No container vulnerability
  result is claimed.

## Residual Risk

Decision 023 still needs its candidate OSV version assertion updated from `2.2.4`
to the selected `2.4.0`, Trivy source/image reports, licence policy and review,
exception-register matching with expiry, scheduled drift monitoring and CI
enforcement. Scanner errors must fail closed before this gate can be active.
