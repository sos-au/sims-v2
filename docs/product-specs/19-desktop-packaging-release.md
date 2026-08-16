# Windows/macOS Packaging and Release Automation

Status: Active
Owner: Lead developer
Approvers: Product, Platform, Security, QA
Last reviewed: 2026-08-16
Approval evidence: User approved implementation; unsigned internal packages remain
allowed until Apple and Microsoft signing accounts are ready.
Primary scope label: reliability
Target phase: Pre-release
Authority: `decisions/008-desktop-packaging-release-trains.md`,
`decisions/009-repository-topology.md`,
`decisions/023-stable-dependency-baseline-and-upgrade-governance.md`

## Outcome

Every approved release builds reproducibly, installs, upgrades existing local data, rolls back and is signed/supported on declared Windows/macOS versions.

## Release Flow

```text
feature branch -> PR gates -> protected main -> development artefact
-> release branch/tag -> signed release candidate -> QA -> stable SemVer tag
```

## Acceptance

- [ ] Main protected: no direct push, no merge with failed gates.
- [ ] Every `main` merge creates versioned immutable dev artefact + metadata in declared
  store. API `created_at`/`expires_at` diff = 7 days within platform timestamp precision;
  size/quota owner and fail-loud recovery defined.
- [x] App UI shows release version + bounded build ID from the same package metadata.
- [ ] Stable release use SemVer tag + changelog.
- [ ] Windows/macOS RC/stable installers signed, checksummed, reproducible.
- [x] Initial cross-OS development packages may use the Decision 008
  `UNSIGNED-TEST` exception only for nominated internal testers, with immutable
  source/digest/SBOM/provenance metadata and an explicit expiry before external
  or production release.
- [x] Package keeps SQLite database and media folder in a stable data directory
  outside the replaceable app package.
- [ ] Release target matrix declares minimum supported local hardware for each
  Windows/macOS OS/architecture target, and records launch, auth password-hash and
  local SQLite timings on each lower-bound target before approval.
- [ ] Upgrade instructions cover stopping SIMS, creating/verifying backup, preserving
  SQLite DB/WAL/SHM state and media folder, running local migrations, smoke-testing
  launch and applying rollback guidance.
- [ ] Upgrade applies migrations safely and keeps data.
- [ ] Rollback restore app version, no destructive data rollback.
- [ ] Release include SBOM, support notes, known limitations.
- [ ] Formal QA fixture = immutable tagged release asset matching commit, migration head,
  seed versions, checksum. Not rolling alias, not Git file.
- [ ] Attestation verifier allowlists repository, workflow path + commit SHA and producer
  identity; subject source SHA and every asset digest match manifest.
- [ ] Stable release promotes QA-passed RC bytes without rebuild. Source SHA and all
  installer/fixture/SBOM/checksum digests equal RC; mismatch creates new RC and QA.
- [ ] RC installer embeds final target SemVer; prerelease tag is external QA label.
  Stable tag changes no embedded version or byte.

## Recovery and Incident

Stop publication on provenance, signing, secret, fixture or data mismatch. Revoke affected
tokens/signing identity, withdraw compromised release/tag assets without overwrite, preserve
logs/attestations/access evidence, notify Security, Product, QA and affected operators.
Downloaded copies cannot be revoked; publish advisory and new uniquely versioned RC only
after full gates. Roll app back to prior signed installer; restore data only from verified
pre-upgrade backup when needed. Rollback allowlist stores offline known-good digest,
signer identity and signing time. Reject artefacts in compromised signer/time window;
if no unaffected rollback exists, issue newly signed recovery release.
