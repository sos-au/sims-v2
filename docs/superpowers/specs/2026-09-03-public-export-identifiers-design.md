# Public export identifier design

## Purpose

Remove internal database UUIDs from every user-downloadable report or export and from visible UI text. Users must see established human references, full entity names, or a neutral unavailable label. Centre codes and state abbreviations must not replace full centre names.

## Boundary

This rule applies to:

- CSV, JSON, PDF, XLSX and ZIP response bodies;
- filenames and archive entry names;
- CSV metadata rows and JSON manifests;
- response headers, including filter, generation and batch metadata;
- user-visible table cells, labels, errors, notices and fallback text associated with report and export workflows.

Internal UUIDs may remain in database records, SQL predicates, audit persistence, request parameters, route parameters and non-rendered frontend state required for navigation or mutations. This change does not replace primary keys or public routes.

## Public identifier rules

1. A centre is displayed as `Centre.name`. Do not display `Centre.id`, `Centre.code`, a state code or an abbreviation.
2. A Sevadar, Sangat person or family uses its current human reference. A Sevadar may fall back to its SIMS v1 Sevadar ID when no current human reference exists.
3. An event uses `Event.name`.
4. A seva category, area or sub-area uses its full name. A combined filter uses the full hierarchy path, for example `Property / Kitchen / Dishwash`.
5. A certificate type uses `CertificateType.name`.
6. A waitlist type uses its full configured name.
7. An assigned caller uses the person’s full name, then username if the full name is blank.
8. An ID card uses `card_code`. Replacement-card fields resolve related card UUIDs to their card codes.
9. Records with no established human identifier must not expose their UUID. Remove a redundant identifier column when the row is already identifiable from its business data. This applies to attendance-row IDs, seva-assignment IDs and waitlist-entry IDs.
10. A failed lookup renders `Unavailable`; it must not fall back to the input UUID.

## Public metadata contract

Keep these public metadata values:

- generated timestamp;
- expiry timestamp;
- classification;
- checksum;
- row and file counts;
- filter labels and ordinary scalar filters such as dates, statuses and limits;
- ID-card batch number.
- selection revision hashes;

Do not expose:

- UUID generation IDs;
- centre, event, seva-area, certificate-type, waitlist-type, user, card, attendance, assignment or entry UUIDs;
- ID-card batch UUIDs;
- raw included or excluded record IDs;
- internal identifiers embedded in archive entry names.

`X-Filter-Scope` may remain, but its keys and values must be user-facing. Use `centres`, `selected_centre`, `event`, `seva_area`, `certificate_type`, `waitlist_type`, `assigned_caller` and `sevadar`. Do not use public keys ending in `_id` or `_ids`.

A national scope is `All centres`. A bounded multi-centre scope is a sorted list of full centre names.

The existing internal generation UUID may remain in result objects and audit rows. Remove it only from user-downloadable bytes and response headers.

## Endpoint inventory

The implementation must inspect and test these download endpoints:

- `GET /api/v1/attendance/dashboard/export`
- `GET /api/v1/attendance/register/export`
- `GET /api/v1/audit-log/export`
- `GET /api/v1/families/export`
- `GET /api/v1/id-cards/export`
- `POST /api/v1/id-cards/paper-print`
- `POST /api/v1/id-cards/badgy-print`
- `GET /api/v1/reports/allocation/export`
- `GET /api/v1/reports/attendance/export`
- `GET /api/v1/reports/certificates/export`
- `GET /api/v1/reports/compliance/export`
- `GET /api/v1/reports/induction/export`
- `GET /api/v1/reports/seva/export`
- `GET /api/v1/rotation/cycles/{cycle_id}/feedback-form`
- `GET /api/v1/rotation/cycles/{cycle_id}/final-rotations`
- `GET /api/v1/rotation/cycles/{cycle_id}/final-rotations/zip`
- `GET /api/v1/sangat-attendance/export`
- `POST /api/v1/sangat/bulk/export`
- `GET /api/v1/sangat/export`
- `GET /api/v1/seva/export`
- `POST /api/v1/sevadars/bulk/export`
- `POST /api/v1/sevadars/bulk/profile-export`
- `GET /api/v1/sevadars/export`
- `GET /api/v1/sevadars/{sevadar_id}/profile/export`
- `GET /api/v1/waitlist/export`

General evidence-file downloads under `/api/v1/files` are not report exports and are outside this change.

## Known current leaks

- Most CSV builders serialize raw centre and filter UUIDs in `# filter_scope`.
- Most routes repeat the same raw scope in `X-Filter-Scope`.
- Most export routes expose a UUID through `X-Generation-Id` and CSV `# generation_id`.
- Allocation CSV rows include event, centre and seva-area UUID columns.
- Certificate, compliance and induction CSV rows write centre UUIDs into the Centre column.
- Sangat attendance CSV includes a Centre ID column.
- Attendance register CSV includes an attendance UUID.
- Seva assignment CSV includes a seva UUID.
- Waitlist CSV includes a waitlist-entry UUID.
- ID-card CSV replacement fields can contain card UUIDs or the text `Internal reference` instead of card codes.
- Paper and Badgy print responses expose ID-card batch UUIDs.
- Bulk profile archive filenames append Sevadar UUIDs, and its manifest can include raw excluded IDs.
- Audit centre references currently use centre codes rather than full centre names.
- A rotation UI fallback can render a seva-area UUID when its name is unavailable.

## Error handling

An unresolved UUID is not safe display text. The export must continue with `Unavailable` when the missing label is optional. Existing boundary validation must still reject invalid explicit filters. Do not catch database errors or weaken permission checks.

For bulk selection errors, return counts and reasons. Return a human reference only when it can be resolved. Use `Unavailable` for unresolved records; never echo the submitted UUID.

## Verification

Create one reusable test assertion that checks response headers, text bodies, ZIP entry names, ZIP text members and XLSX XML for UUID syntax. Every endpoint in the inventory must exercise that assertion with UUID-backed fixture rows.

Endpoint tests must also assert the expected human label. A test passes only when it proves both conditions:

1. the expected full centre or entity label is present; and
2. the corresponding UUID is absent from every public part of the response.

Preserve checksum, formula-neutralisation, permission, TOTP, row-limit and audit tests. SQLite is the only release database for this change.