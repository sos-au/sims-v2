# Centre Tenancy and Authorisation

## Enforcement

1. Resolve authenticated internal principal.
2. Resolve effective national and centre permissions from current database state.
3. Filter selectors before count/detail/aggregate/export.
4. Validate every related record's centre before mutation.
5. Shape sensitive fields and files by policy.
6. Reauthorise background work at execution time.

## Required Matrix

Test national admin, national viewer, centre admin, coordinator, viewer,
unscoped user, expired assignment, inactive user, two-centre user, parent-centre
user with inherited satellite scope and satellite-only user. Repeat for members,
families, sevadars, waitlist, rotation, attendance, files, reports, roles and
exports. Mutation tests must prove selected centre context is required and cannot
be widened by the client.

UI controls are convenience only. Direct API access must return safe denial.
