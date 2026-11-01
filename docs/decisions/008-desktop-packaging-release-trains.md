# Decision 008: Desktop Packaging and Release Trains

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Platform, Security, QA
Amended by: [Decision 034](034-develop-and-release-branch-model.md) — integration,
packaging and production now sit on `develop`, `release` and `main` rather than a
single trunk;
[Decision 037](037-actions-artefact-retention.md) — one-day QA and development
artefact retention, latest-only RC artefacts;
[Decision 039](039-desktop-package-lan-server.md) — the desktop package may serve
network users behind a local reverse proxy.
Approval evidence: Initial-release unsigned testing exception approved 2026-07-29;
signed packages remain mandatory before external or production release.

## Decision Requested

Package SIMS for Windows + macOS. Controlled semantic releases. Keep `main` always releasable, protect via pull requests.

## Proposed Direction

- Feature branches -> pull request -> protected `main`.
- Every merge makes immutable CI dev build, not always public stable release.
- Every successful `main` merge publishes seeded SQLite QA workflow artefact built from empty state under Decision 004: commit-specific name/digest, seven-day retention, run-summary/CLI download. QA-labelled PRs may publish same.
- Tagged release candidates attach immutable matching fixture as release asset. Fixture assets stay separate from installers, never enter Git.
- RC build embeds final target SemVer. Prerelease tag/label identifies QA iteration externally; installer bytes do not contain `-rc.N`. Stable tag points to approved final version without changing bytes.
- Release tags use protected ruleset. Authorised environment approval and least-privilege token gate release. Signing runs in isolated job/service with key custody, rotation and revocation runbook. Verify immutable tag/release/asset SHA, subject digest and allowlisted attestation producer identity before QA download.
- Stable promotion reuses approved RC bytes; no rebuild. Stable source SHA, installer/fixture/SBOM/checksum asset digests and provenance subjects must equal QA-passed RC. Mismatch -> new RC tag + full QA.
- Release branches/tags make release candidates + signed installers.
- Stable releases use `vMAJOR.MINOR.PATCH` tags + changelog.
- SemVer is public release version: schema, API, installer compatibility beat release date. Build metadata may include date + commit, e.g. `1.4.0+20260726.abc1234`.
- CalVer OK for internal CI artefacts or support labels, but no replace public compatibility version.
- Default flow: `feature/* -> pull request -> protected main -> tagged
  release`. Long-lived `dev`/`test` branches not required.
- Feature branches short-lived. After PR merges: delete remote branch, prune local remote-tracking refs, delete local branch after merge confirmation. Unmerged branches need owner + expiry. Release branches deleted after support window unless accepted maintenance decision keeps them.
- `release/*` branch optional when shipped local installs need patch line while `main` moves forward.
- Breaking schema/API/installer changes need major/minor decision + migration note.
- Patch releases hold backwards-compatible fixes only.
- macOS RC/stable artefacts are codesigned/notarised. Windows RC/stable artefacts
  are Authenticode-signed + checksummed.
- Every package includes SBOM, version, migration state, checksums, rollback guidance.
- Every Windows/macOS release includes operator upgrade instructions for existing
  local installs: locate stable data directory, stop SIMS, create/verify backup,
  preserve SQLite database plus WAL/SHM state safely, preserve media folder, run the
  versioned migration runner, smoke-test launch and document rollback limits.
- App shows release version + bounded build identifier from package metadata so support can identify running deployments.

## Approved Initial Release Exception

- Initial release targets local laptop/server deployments. Restricted cross-OS
  development packages may be unsigned so Windows and macOS install, upgrade,
  migration and rollback testing can proceed before signing setup is complete.
- Every unsigned package is labelled `UNSIGNED-TEST`, bound to an immutable source
  SHA and artefact digest, and distributed only to nominated internal testers. It
  includes a checksum, SBOM and provenance metadata. It is not a stable tag,
  public release asset, production deployment or approved input for production
  data.
- Exception owner is the Lead developer. Exception expiry is the first approved
  signed RC, and in all cases before any external or production release. Product,
  Security and QA must review any change to its audience or expiry.
- Signed packages remain mandatory for RC and stable promotion. OS warnings on an
  unsigned test package are an accepted test risk, not evidence of release trust.

## Signing Process Reference

1. Build from protected `main` or an immutable RC tag. Record source SHA, target
   OS/architecture, package digest, SBOM and provenance before signing.
2. Windows: use Microsoft Artifact Signing Public Trust or an equivalent public
   Authenticode service. Complete organisation identity validation, keep signing
   keys in the provider HSM or an approved hardware-backed signer, sign embedded
   binaries and the final installer/package, add an RFC 3161 timestamp, then run
   `signtool verify /pa /all /v <file>`. Reference:
   <https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart>.
3. macOS: use Apple Developer Program Developer ID Application credentials to
   sign nested code and the app with `codesign`; use Developer ID Installer and
   `productsign` for a `.pkg`. Submit the distribution artefact with `notarytool`,
   staple the ticket where supported, then run `codesign --verify --deep --strict`
   and `spctl --assess`. Reference:
   <https://developer.apple.com/documentation/security/notarizing_macos_software_before_distribution>.
4. Run install, upgrade, migration, launch, rollback and trust checks against the
   exact signed bytes. Publish checksums, SBOM, provenance and signature evidence
   together. A checksum does not replace publisher signing.

## Packaging Recommendation

Package supported local operator bundle first: packaged Python backend, Next.js production frontend, stable SQLite/media data directory outside the replaceable app package, migration runner, backup command, launcher and upgrade guide. Native Tauri shell can follow if polished desktop UX, auto-update and OS integration justify operational cost.

Docker Compose stays development/server package, not end-user desktop experience.

## Release Gates

- Clean checkout + locked build.
- Migration upgrade + backup/restore rehearsal.
- Existing-install upgrade rehearsal moves or reuses the prior SQLite database and
  media folder safely, runs required migrations locally and proves rollback guidance.
- Backend/frontend tests, lint, type, accessibility, smoke browser flows.
- Installer launch/uninstall/upgrade tests on supported Windows/macOS versions.
- Signed RC/stable artefact verification + rollback to previous version.
- Incident drill: stop publication, revoke affected token/signing identity, withdraw compromised tag/assets without overwrite, preserve logs/attestations, notify Security/Product/QA and publish replacement under new version after full gates.

## Versioning Rationale

CalVer says when artefact was produced, not whether upgrade is breaking, additive or patch-safe. SIMS needs that compatibility signal for local centre upgrades, migrations, API/client coordination. SemVer gives it. CI build number, commit SHA and release date give operational traceability separately.
