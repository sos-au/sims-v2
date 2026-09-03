# Sevadar UAT alignment design

**Date:** 2026-09-03
**Status:** Approved by the user for implementation

## Goal

Complete UAT findings SV18 and SV11, remove `year_initiated` from the application, and align Sevadar creation and edit forms with the operator workflow in the legacy Django application without duplicating v2 data structures.

## Evidence from the legacy Django form

The visible `SevadarAdmin` creation/edit fieldsets in `sims-v1/sevamgmt/admin.py` contain:

- Contact details: person, suburb/PIN, alternative contact number, email, birth year/age, emergency contact name, emergency contact phone, contact relationship, status and waitlisted.
- General: initiated and languages.
- Parents: `parent_1_name`, `parent_1_number`, `parent_2_name`, `parent_2_number`, under the heading `Parents Contact Information (<14 year Sevadars)`.
- Work experience: current occupation, relevant experience and general comments.
- Induction: induction completed.

The v1 model also contains `previous_occupation`, skills, availability, image/QR data, live verification and other fields. They are either not shown in the visible creation fieldset or are intentionally replaced/system-managed in v2. The v1 creation fieldset does not expose `previous_occupation`; this change therefore does not add it.

The v1 parent fields are two explicit physical-form slots. The legacy code does not dynamically validate age or parent completeness. V2 already has the stronger server-side rule: an Active person under 14 must have a complete parent or guardian emergency contact.

## Decisions

### 1. Familiar parent fields, normalised storage

The v2 UI will present two explicit rows in a dedicated **Parent/guardian contact details** section:

- Parent/guardian 1: name and phone.
- Parent/guardian 2: name and phone, optional.

The first row is required when the person is under 14 and the selected Sevadar status is Active. A row is valid only when both name and phone are supplied; a half-complete row shows an inline error and cannot be submitted. The section appears automatically for under-14 people and remains visible during edit when saved parent/guardian contacts exist, even after the person reaches age 14.

The rows map to existing `EmergencyContact` records. They do not add `parent_1_*` or `parent_2_*` database columns or public API fields. New parent rows use the existing relationship value `PARENT`. Existing `PARENT` and `GUARDIAN` records are loaded into the two visible slots in stable order. Any additional existing parent/guardian records remain in the other-contact collection instead of being deleted.

The existing generic contact area becomes **Other emergency contacts**. Its copy directs operators to the dedicated parent section for parent/guardian records. Existing records remain editable and are preserved on update.

The server-side under-14 completeness rule remains authoritative. The client-side rule is an early, familiar validation aid and must not replace the API check. Pipeline records may remain incomplete because the existing domain only requires the parent contact when activating a full application.

### 2. SV11 profile PDF certificate output

The profile PDF export must include expired certificate rows. The profile data-transfer object will carry the certificate expiry date and the report reference date will determine whether the rendered status is `Expired`. Expired rows must not be removed by the profile export data path. The PDF will show the certificate name, expiry date when available and the explicit `Expired` status.

The implementation must test the real route/data mapping with a persisted expired certificate. The existing renderer-only status test is not sufficient evidence for this UAT item.

### 3. SV18 Sevadar identifier rename

`legacy_sevadar_id` becomes the canonical `simsv1_sevadar_id` field across the persisted database column, SQLModel model, API request/response schemas, generated contracts, UI labels and all search/filter code. Add a forward migration that renames the existing column without changing any stored values; the downgrade reverses that rename. Do not add a compatibility alias: the runtime application must use one name.

Add a persisted, read-only `simsv1_card_id` field to `sevadar`. It represents the historical v1 card identifier and is populated from the confirmed Django rule:

```text
simsv1_card_id = australian_state_codes(centre.state) + simsv1_sevadar_id
```

The v1 prefix map is `NSW=2`, `VIC=3`, `QLD=4`, `SA=5`, `WA=6`, `TAS=7`, `ACT=25`, `NT=0`, with `99` as the fallback. The migration backfills existing rows from the current centre state and imported Sevadar number. Fixture/import loading accepts an explicit value when supplied and derives it when absent. The field is indexed and included in read-only report/detail DTOs; operators must not edit it in the create/edit form.

Every user-visible CSV export header currently labelled `Legacy ID` or `Legacy sevadar ID` will use the exact approved label `SIMSv1_Sevadar_ID`, backed by `simsv1_sevadar_id`. Relevant Sevadar/card/report exports also include `SIMSv1_Card_ID`, backed by `simsv1_card_id`. The current v2 `card_code` remains the existing `Card ID` field. Search behaviour and filter semantics remain unchanged for the Sevadar number and additionally match the historical card ID. Exported identifier values remain unchanged for existing columns.
### 4. Complete `year_initiated` removal

`year_initiated` is removed from the current application, not only hidden from the form:

- Add a forward Alembic migration that drops the existing `sevadar.year_initiated` column. The downgrade restores a nullable small-integer column.
- Remove SQL selections, constructor assignments, fixture keys/loaders and generated OpenAPI references.
- Remove frontend state, controls, detail display and TypeScript contract references.
- Keep the existing hosted-guest packet version unless compatibility tests prove a version increment is required; old packets with the removed optional field must be accepted or ignored without reintroducing the field.
- Leave no application source, fixture or generated contract reference to the string `year_initiated`.

The identifier rename, historical card-ID addition and year removal are separate migrations. The identifier migration must preserve every existing `legacy_sevadar_id` value while changing its column name to `simsv1_sevadar_id`; it must then backfill `simsv1_card_id` from the centre-state prefix map. The initial migration is not rewritten. Historical migration files may mention the old identifier name only where required to describe the old schema; runtime code must not.

The year-removal migration is required so an existing v2 database reaches the current schema safely.

## Form field alignment boundary

The v2 form remains the source of truth for v2 concepts and preserves the existing design system. The alignment adds the missing visible legacy field workflow only where it is meaningful:

| Legacy visible field | V2 treatment |
| --- | --- |
| Person/name/contact/suburb fields | Already present; retain labels and behaviour. |
| Status and initiated | Already present; retain. Remove only the obsolete initiated-year control. |
| Languages | Already present through the v2 catalogue. |
| Emergency contact | Already present; relabel the generic area and add dedicated parent slots. |
| Parent 1/2 name and number | Add to the dedicated parent section; map to `EmergencyContact`. |
| Current occupation | Already present; retain. |
| Relevant experience | Already present; retain. |
| General comments | Already present; retain. |
| Induction completed | Already present; retain. |
| Certificates | Already present; retain and fix PDF export of expired rows. |
| Image/QR | System-managed v2 behaviour; not operator creation fields. |
| Waitlist | Separate v2 pipeline workflow; not duplicated in Sevadar fields. |
| Skills, availability and live verification | Retired from the approved v2 domain; do not reintroduce. |
| `previous_occupation` | Present in the v1 model but not the visible Sevadar creation fieldset; do not add in this scope. |
| `year_initiated` | Delete completely. |

## UI requirements

- Use the existing SIMS Field Sheet design language, Source Sans 3, teal action colour, current form spacing, labels, cards, focus rings and error styles. Do not introduce a new visual subsystem.
- Keep create and edit parent workflows structurally identical. Shared helpers/components are preferred where they reduce drift.
- Use explicit labels and short helper text. Avoid making operators infer that a generic emergency contact row is the parent form.
- Show the under-14 requirement next to the parent section and on the incomplete first row, not only as a form-level error after submit.
- Preserve existing contacts and entered values when changing birth year or status.
- Keep keyboard access, label association, focus visibility, error announcements and mobile layout consistent with the current form.

## Acceptance criteria

1. Every CSV export named in SV18 uses `SIMSv1_Sevadar_ID` for the renamed Sevadar identifier, contains the same identifier value as before, and relevant reports include `SIMSv1_Card_ID` with the historical state-prefix value.
2. A migration from the current head renames `sevadar.legacy_sevadar_id` to `sevadar.simsv1_sevadar_id` without data loss and adds/backfills `sevadar.simsv1_card_id`. Model/API/fixture/search/frontend code uses only the new field names; no compatibility alias is present.
3. An expired persisted certificate appears in the individual profile PDF with its name and `Expired` status; a non-expired certificate remains represented normally.
4. A migration from the current head completes and `inspect(...).get_columns("sevadar")` has no `year_initiated` column. The ORM, API schemas, routes, packets, fixtures, OpenAPI files and frontend contain no `year_initiated` reference.
5. New and edit Sevadar forms show two familiar parent/guardian name-and-phone rows for under-14 people, require a complete first row for Active status, and map the rows to the existing emergency-contact payload.
6. Existing parent/guardian contacts load into the dedicated rows and are not lost on update; additional contacts remain available.
7. Existing v2 concepts and the approved design system remain intact; no retired legacy fields are reintroduced.
8. Focused backend tests, focused frontend tests, contract generation/checks, migration checks, lint/type checks and browser smoke tests pass. Any toolchain limitation is reported with the exact command and output.
