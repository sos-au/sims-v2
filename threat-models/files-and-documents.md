# Files and Documents Threat Model

Status: Draft

## Assets

Profile photos, certificates, identity documents, cards, generated reports,
storage metadata and signed access URLs.

## Required Controls

- Validate upload size, MIME, content, page/image dimensions and archive depth.
- Store server-assigned object keys; retain original names as metadata only.
- Enforce centre and record ownership before read/download.
- Use short-lived signed URLs where browser rendering needs direct access.
- Scan or quarantine untrusted content before availability.
- Prevent path traversal and object-key injection.
- Version replacements and clean orphans through bounded tasks.
- Redact filenames, document content and URLs from logs.
- Audit upload, read, download, replacement, revoke and delete actions.
- Test expired/revoked links, cross-centre IDs, duplicate uploads and cleanup failure.
