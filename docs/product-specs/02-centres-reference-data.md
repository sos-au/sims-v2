# Centres, Taxonomy and Reference Data

Status: Approved
Approval evidence: User approved Spec 02 on 2026-08-01 under Decision 019; current defaults remain in force pending implementation evidence.
Primary scope label: parity/enhancement
Target phase: Foundation and configuration

## Outcome

Administrators can manage centres and typed reference data without unsafe SQL,
while every catalogue value is valid, scoped and available to the workflows that
use it.

## Scope

- Centre create, edit, activate/deactivate and national visibility.
- Centre type, with configurable values such as satsang and construction.
- Parent-centre relationship for satellite locations and parent-managed operational
  records; satellite data remains centre-linked without requiring a separate
  deployment.
- Event types, seva-area category/area/sub-area hierarchy and ordering.
- Languages, skills, certificate types, document types and attendance zones.
- Centre-scoped catalogues where local requirements differ.
- Seed/reference-data migration from v1 and current v2 tables.

## Invariants

- Centre code is unique and immutable after publication.
- Deactivated centres retain history but reject new operational mutations.
- A child area has one valid parent and cannot create cycles.
- Area depth matches parent depth; leaf-only areas are selectable for seva.
- Decision 029: creating a depth-1 area auto-creates a same-named depth-2
  assignable leaf when none exists; `seva` / demand target that leaf. UI collapses
  identical area/leaf names to a single label.
- Centre-scoped catalogue records cannot be used by another centre.
- Parent-centre assignments inherit active satellite operational scope by default;
  a narrower or explicit deny policy can override it. Report/export output still
  records the selected centre IDs and never includes unrelated centres.
- Built-in values cannot be deleted when referenced; deactivate instead.
- All reference changes are audited with actor and before/after values.

## UX

- Cascading category -> area -> sub-area controls.
- Settings → Seva areas groups the admin tree into sections by event type so
  duplicate category names stay distinguishable without rewriting stored names.
- Decision 029: when an area has only a same-named default leaf, pickers show the
  area name once (no `Kitchen · Kitchen`).
- Searchable and keyboard-accessible catalogues.
- Clear inactive/deprecated labels.
- Preview impact before deactivating a value.
- Centre context always visible when editing scoped data; attendance entry exposes
  the authorised parent/satellite centre selector.

## Acceptance

- [ ] Full CRUD API and admin UI exists for approved catalogues.
- [ ] Cross-centre catalogue use is denied.
- [ ] Skills, languages, certificates and document types each have an explicit
  scope decision; current certificate/document catalogues are centre-scoped,
  while skills require migration review before changing from global scope.
- [ ] Centre type, parent/satellite inherited scope and selected-centre entry
  behaviour have schema and policy tests before rollout.
- [ ] Parent operators can enter satellite attendance and maintain satellite
  sevadar records in the parent deployment while preserving satellite `centre_id`.
- [ ] Invalid hierarchy, duplicate code and delete-in-use cases return stable errors.
- [ ] Existing waitlist/seva/rotation records remain readable after deactivation.
- [ ] Seed migration is idempotent and tested on fresh databases.
- [ ] Taxonomy selectors work on mobile and keyboard paths.

## Plan

1. Add typed reference models, constraints and migration seed policy.
2. Implement approved centre type values, parent/satellite inherited scope and
   selected-centre entry semantics.
3. Decide whether skills become centre-scoped; map existing assignments before
   any catalogue migration.
4. Add scoped selectors and admin services.
5. Add API/OpenAPI and admin UI.
6. Sweep all existing consumers and fixtures.
7. Add hierarchy, topology and centre isolation tests.
