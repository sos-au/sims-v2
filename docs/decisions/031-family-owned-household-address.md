# Decision 031: Family-Owned Household Address

Status: Accepted
Date: 2026-08-05
Owner: Lead developer
Approvers: Product
Related: Spec 03; Plan 02; Decisions 003, 019
Amends: none (clarifies Spec 03 address ownership for suburb/state/postcode)
Amended by: [Decision 036](036-editable-household-address.md) — replaces the
deferred family suburb edit with an in-place address edit. The rest of this
record stands: the address stays family-owned and nobody may be left without a
household.
Approval evidence: User directed family-level address ownership on 2026-08-05:
every sangat member must belong to a family; suburb (household address) is
defined only at family level; person-level suburb is retired from write paths;
orphan members are auto-minted a one-person family from legacy primary address.

## Decision Requested

Settle whether household location (suburb/state/postcode) is owned by each
sangat person or by the family, and whether family membership is mandatory.

## Recommendation

**Household address lives on `family`.** Every active sangat person must have
exactly one current `family_sangat` membership. Operators create a household
with a required suburb (optional state/postcode/comments) or join an existing
family. Person forms must not write suburb onto `sangat_address`.

Displayed/filtered suburb resolves from the linked family. Legacy
`sangat_address.suburb` remains in schema for historical rows only and is not
the operational authority after backfill.

## Rules

- Create sangat requires either `family_id` (join) or inline family create with
  non-empty `suburb`.
- Creating a sangat starts with a first-class household choice: search and
  select an existing family by its members' names (including sevadars), or
  keep the default new-household path to create a one-person family with the
  required suburb.
- The API remains explicit and must receive either `family_id` or inline
  family data; it must not infer a household from a name match.
- Assign/move family: join existing, or create new with required suburb. Leaving
  a person with no family is forbidden.
- Family suburb edit via dedicated PATCH is deferred; operators may create a new
  family with the correct suburb and move members.
- Migration auto-mints a one-person family for each orphan sangat using primary
  address suburb when present (null suburb only when no legacy suburb exists).
- Sevadar register/update must not reintroduce person-level suburb writes;
  suburb on those paths updates or creates family address instead.

## Consequences

- Spec 03 person-owned address wording for suburb/state/postcode is superseded
  by this household rule; street-address capture remains out of scope.
- List/detail/search suburb joins through family.
- Fixtures and demos must seed families before or with sangat people.

## Defer

- `PATCH /families/{id}` for in-place suburb/state/postcode edit.
- Dropping `sangat_address` table or street-address fields.
- Effective-dated family membership periods (already Spec 03 follow-on).
