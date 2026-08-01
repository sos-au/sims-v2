# Mobile Photo Capture and Headshot Normalisation

Status: Approved
Primary scope label: parity/enhancement
Target phase: Documents/media
Authority: `decisions/010-photo-capture-and-normalisation.md`
Approval evidence: User approved Spec 18 to proceed on 2026-07-31; v1 canonical
headshot dimensions pinned at 800x1000 pixels.

## Outcome

Operator take/pick photo on mobile. Get consistent profile headshot. Metadata handled privacy-safe.

## Implementation Status

- Done: browser upload path, server image validation, EXIF orientation handling,
  fixed 800x1000 RGB JPEG normalisation, accessible operator crop contract and UI,
  deterministic card/profile/thumbnail variants.
- Spec'd, not run: legacy backfill execution evidence and full mobile browser evidence.

## Acceptance

- [ ] Camera and file-picker paths work on supported mobile browsers.
- [ ] Crop guide and operator adjustment accessible.
- [ ] Crop guide enforces the approved 4:5 portrait headshot aspect ratio. Operator cannot submit arbitrary card dimensions.
- [ ] Server output fixed format, aspect, size, orientation, quality.
- [ ] ID-card, profile, thumbnail derivatives all from one canonical normalised headshot. Deterministic crop/fit rules.
- [ ] EXIF/location metadata removed.
- [ ] Quality/multiple-face/no-face outcomes explicit, non-blocking where approved.
- [ ] Storage access, replacement, retention tested.

## Headshot Contract

v1 problem bigger than image quality. Operators crop from different perspectives → inconsistent aspect ratios and face placement across ID cards and web views. So upload contract fix geometry before storage.

- Browser displays EXIF-oriented preview and submits top-left-origin normalised
  coordinates `(x, y, width, height)` in `[0,1]` for that oriented image.
- Server decodes limits, applies EXIF orientation first, maps normalised rectangle
  to oriented pixels, validates bounds, rejects zero/minimum-area failure,
  crops, strips metadata, then emits canonical portrait master.
- V1 contract: 4:5 portrait master at 800x1000 pixels. Named derivatives are
  800x1000 card print, 400x500 profile and 160x200 thumbnail.
- Server make named derivatives for card print, profile view, thumbnail. Clients must not invent own crop ratios.
- Operator may replace photo. Old versions stay auditable under the approved retention policy. Active profile points to one canonical master.
- No face recognition, identity matching, biometric embeddings.

## Plan

1. Measure v1 card/web templates. Keep the approved 4:5 ratio and approve pixel bounds and derivative variants.
2. Add accessible fixed-ratio crop UI with keyboard/file-picker fallback.
3. Add server crop/normalisation tests: orientation, transparency, oversized, low-quality, malformed images.
4. Store canonical master plus deterministic derivatives through storage abstraction.
5. Add replacement, history, access, retention, print/browser visual tests.
