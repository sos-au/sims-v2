# Storage and Background Jobs

## Storage

Database stores metadata and policy. Storage adapter owns bytes. Upload finalise
is transactional from the application perspective: metadata is not published
until validation/storage succeeds, and failed/orphaned objects enter bounded
cleanup.

## Jobs

Jobs have typed payloads, bounded retries, timeout, lease, idempotency key,
terminal failure, alert/support receipt and reauthorisation. They never accept
unbounded user input or fabricated privileged context.

## Exports

Export jobs freeze authorised filter scope, stream or cap output, redact fields,
record generation metadata and expire generated links.
