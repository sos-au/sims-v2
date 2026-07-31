# Decision 010: Photo Capture and Headshot Normalisation

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Privacy, Security, QA
Approval evidence: Legacy accepted baseline; 4:5 portrait master confirmed by
the supplied BADGY card-template review on 2026-07-29. V1 canonical dimensions
approved and pinned at 800x1000 pixels on 2026-07-31.

## Decision Requested

Support mobile capture/upload. Make consistent profile headshots. No face recognition, no unneeded biometric data stored.

## Proposed Direction

- Browser capture use `accept="image/*" capture="user"`, normal upload fallback.
- Target: universal web app, responsive browser flows on supported mobile Safari + Chrome.
- Show portrait crop guide, operator can adjust.
- Server: normalise orientation, strip EXIF, validate dimensions/size, detect obvious no-face only if approved, crop to fixed 4:5 portrait aspect/output.
- V1 canonical master: 800x1000 pixels, RGB JPEG, quality 85, submitted fixed-ratio
  crop after EXIF orientation; omitted crop fields use centre crop. Named derivative sizes are 800x1000 card print,
  400x500 profile and 160x200 thumbnail; all are versioned contract values.
- Upload endpoint accepts top-left normalised `(x, y, width, height)` crop fields;
  client preview uses fixed 4:5 ratio and server remains final authority.
- No identify, no match, no face embeddings kept.
- Keep original only if approved policy demand it. Else store normalised headshot + audit replacement.
- Photos use document/storage access policy + centre scoping.

## Acceptance

- Mobile Safari/Chrome capture + file-picker fallback pass.
- Landscape, rotated, oversized, low-quality, multi-face cases have defined outcomes.
- Output dimensions (800x1000), aspect (4:5), format (RGB JPEG) and quality
  (85) deterministic.
- EXIF + location metadata removed.
- No biometric template made or stored.
- Upload, replacement, access, deletion audited.
