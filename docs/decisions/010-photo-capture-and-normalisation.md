# Decision 010: Photo Capture and Headshot Normalisation

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Privacy, Security, QA
Approval evidence: Legacy accepted baseline; 4:5 portrait master confirmed by
the supplied BADGY card-template review on 2026-07-29.

## Decision Requested

Support mobile capture/upload. Make consistent profile headshots. No face recognition, no unneeded biometric data stored.

## Proposed Direction

- Browser capture use `accept="image/*" capture="user"`, normal upload fallback.
- Target: universal web app, responsive browser flows on supported mobile Safari + Chrome.
- Show portrait crop guide, operator can adjust.
- Server: normalise orientation, strip EXIF, validate dimensions/size, detect obvious no-face only if approved, crop to fixed 4:5 portrait aspect/output.
- No identify, no match, no face embeddings kept.
- Keep original only if approved policy demand it. Else store normalised headshot + audit replacement.
- Photos use document/storage access policy + centre scoping.

## Acceptance

- Mobile Safari/Chrome capture + file-picker fallback pass.
- Landscape, rotated, oversized, low-quality, multi-face cases have defined outcomes.
- Output dimensions/aspect/format deterministic.
- EXIF + location metadata removed.
- No biometric template made or stored.
- Upload, replacement, access, deletion audited.
