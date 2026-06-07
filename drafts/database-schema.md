# SIMS - Proposed Database Schema

> Version 1.1 | June 2026 | Draft — annotated with build status

---

## Table of Contents

0. [Implementation Status](#0-implementation-status)
1. [Problems with the Existing Schema](#1-problems-with-the-existing-schema)
2. [Design Principles for the New Schema](#2-design-principles-for-the-new-schema)
3. [Schema Overview](#3-schema-overview)
4. [Table Definitions](#4-table-definitions)
5. [Phase Coverage](#5-phase-coverage)
6. [Migration Notes](#6-migration-notes)

---

## 0. Implementation Status

> Added June 2026. The schema below is the full target design. The system was built **incrementally against it** — starting with the rotation-critical slice and adding tables as each feature landed — so at any point only a subset is live. This section records what is actually built.

**Built — 32 tables, live on `main`:**

| Group | Tables |
|---|---|
| Identity & access | `user`, `role`, `permission`, `role_permission`, `user_centre_role`, `centre` |
| Community | `member`, `member_address`, `family`, `family_member`, `suburb` |
| Sevadar | `sevadar`, `skill`, `sevadar_skill`, `certificate_type`, `sevadar_certificate`, `sevadar_availability`, `language`, `sevadar_language`, `emergency_contact`, `sevadar_attendance` |
| Events & seva | `event_type`, `event`, `seva_area`, `seva` |
| Waitlist | `waitlist_type`, `waitlist_entry`, `waitlist_seva_restriction`, `waitlist_contact_attempt` |
| Rotation | `rotation_cycle`, `rotation_proposal`, `rotation_lead_feedback` |

**Not yet built — 11 tables, deferred to later phases / not yet needed:**
`document_type`, `sevadar_document`, `sevadar_id_card`, `seva_demand`, the remaining attendance set (`sangat_attendance`, `attendance_zone_type`, `attendance_zone_count`) and the Phase 3 tour set (`tour`, `tour_eoi`, `tour_assignment`, `tour_prashad`).

**Deviations from this design, as built:**
- `waitlist_contact_attempt` gained a `method` column (CALL / SMS / EMAIL / IN_PERSON) and its `outcome` was made nullable — the contact-log UI records *how* the caller reached out, and an attempt can be logged without a formal outcome. Reflected in §4.6.
- `birth_year` and `current_occupation` were **moved from `sevadar` to `member`** (migration `0006`). They are person-level facts, and the waitlist is keyed to `member` — a non-sevadar waitlist member needs to record them too. `member` is now the single source of truth; the API reroutes sevadar reads/writes to `member`, existing values were backfilled (2,383 birth years, 1,776 occupations), and the legacy `sevadar` columns are retained-but-frozen pending a later drop. This executes the §1.2 "God Object" decomposition. Reflected in §4.2 / §4.3.
- A `suburb` reference table (migration `0008`) backs state-scoped suburb dropdowns, replacing free-text suburb entry.
- The legacy free-text `other_languages` field was **dropped in favour of a clean `language` catalogue + `sevadar_language` M2M** (migration `0009`) — executes part of the §1.2 cleanup. 4,738 sevadar↔language links migrated; the messy free-text column was deliberately not carried over.
- `emergency_contact` (migration `0010`) unifies the legacy flat `parent_1/2_*` + `emergency_contact_*` fields into one table (parents are contacts with `relationship=PARENT`). 2,041 contacts migrated; rows where the parent was *also* listed as the emergency contact were de-duplicated.
- **Attendance is linked to the `sevadar`, not a seva** (migration `0011`). Legacy attendance hung off `seva_id`; all **122,528** historic rows were relinked directly to the sevadar (`sevadar_attendance`), with a `source` of MANUAL/QR/LEGACY. `seva_area_id` is optional context, backfilled where the legacy seva had a real area (35,402 rows, via the leaf-area code `SAD{detail_id}`); the rest are the deleted "Attendance Register" pseudo seva-area and surface as "General". `attendance.*` permissions seeded in `0012`. A `GET /attendance/dashboard` aggregates sessions by month / seva area / sevadar over a filterable period.
- UUID PKs are stored as `CHAR(36)` (MySQL has no native UUID type); enum columns are MySQL native `ENUM`s. Migrations are Alembic `0001`–`0012`.

**Data migrated** from the legacy Django/SQLite system: 5,223 members, 2,383 sevadars, 7,184 seva, 291 waitlist, 122,528 attendance records, plus skills, certificates, languages, emergency contacts, weekday availability, and 249 families (all Melbourne — the legacy DB is effectively a single-centre dataset).

---

## 1. Problems with the Existing Schema

The existing schema has a number of structural problems that will compound over time. They are documented here so the decisions in the new schema are clearly motivated.

### 1.1 The `Codes` Table is a Fundamental Design Flaw

The single most damaging pattern in the legacy schema is the `Codes` table, which acts as a catch-all lookup for every dropdown in the system: gender, title, status, event type, seva area, category, weekday, transport mode, language, relationship type, and more - all stored in one table differentiated only by a `field_name` string.

Problems this causes:

- **No type safety.** Any FK to `Codes` can point to any row regardless of `field_name`. There is nothing stopping a gender FK being set to a transport mode value. The database cannot enforce this.
- **Terrible PK.** `field_value` is a 7-character string used as the primary key (e.g. `'ACTV'`, `'BLOCK'`, `'ATTE'`). These magic strings are scattered throughout code with no constants, leading to bugs like `'Actv'.upper()` in one place and `'Active'.upper()` in another.
- **Performance.** Every form query involves multiple joins back to the same `Codes` table with different `field_name` filters. There is no way to index this efficiently for all uses simultaneously.
- **Inflexibility.** When a new lookup type is needed, it gets added to `Codes` with a new `field_name`. The table grows without bound and there is no way to express relationships between lookup types.

**Decision:** Replace `Codes` with purpose-built reference tables and enums. Static values (gender, status) become enums. Dynamic domain values (seva areas, event types, languages) become their own typed tables.

### 1.2 `Sevadar` is a God Object

The `Sevadar` model has 30+ fields and mixes domain data, display logic, and computed properties. Some specific problems:

- **Parent contact fields are flat.** `parent_1_name`, `parent_1_number`, `parent_2_name`, `parent_2_number` are hardcoded columns. There is no way to store a third contact, and the field names imply a parent relationship that may not always be accurate.
- **`other_languages` is a free-text comma-separated field** sitting alongside a proper M2M languages relationship. These two representations of the same data are never reconciled.
- **`active_seva` is a property that issues a DB query** with a hardcoded string lookup (`Codes.objects.get(short_description="Active", field_name="Status")`). This runs on every object access and will cause N+1 issues in list views.
- **Display and formatting methods** (`get_mobile()`, `get_suburb()`, `sevadar_skills()`) belong in the API serialisation layer, not on the model.
- **QR code stored as base64 on the model.** Generation logic is embedded in views and the QR value is stored directly as a column.

### 1.3 `Attendance` has a Column/Property Name Collision

`Attendance` defines both a `status` database column and a `status` Python property. The property silently overrides the column. The `status` column is never written to or read from anywhere in the codebase. This is a latent bug.

### 1.4 Audit Fields are Strings, Not Foreign Keys

Throughout the schema, `created_by` and `updated_by` are `CharField(max_length=50)` storing a username string. This means:

- No referential integrity - if a user is deleted or renamed, the audit trail breaks
- No ability to join to the user record from an audit row
- The `Sevadar_IDCard` model re-declares these fields rather than inheriting from `CustomModel`

### 1.5 Address is Shared by Reference, Not Owned

`Address` has `unique_together = ('street_address', 'suburb', 'state')`, meaning two people at the same address share a single row. If that row is updated (e.g. street name corrected), both people's addresses change. For a contact management system this is dangerous. An address should be a value that belongs to a record, not a shared entity.

### 1.6 `SotsUser` Only Supports One Centre

`SotsUser.centre` is a single FK. A user cannot belong to more than one centre. This is already a problem for national coordinators and will become worse as the platform grows. There is no way to model a user who coordinates across Sydney and Melbourne.

### 1.7 `Seva` Redundantly Stores `centre`

`Seva` has its own `centre` FK, but the sevadar already has a centre via their person record, and the event also has a centre. Centre is stored in three places with no enforcement that they match.

### 1.8 `Seva_Area_Detail` Mixes FKs and CharField in the Same Hierarchy

`event_type`, `category`, and `seva_area` are all FKs to `Codes`. But `seva_sub_area` is a plain `CharField`. These four fields form a hierarchy but are modelled inconsistently. There is no way to manage or validate the list of sub-areas independently.

### 1.9 `Waitlist` is OneToOne with No Support for Multiple Waitlist Types

`Waitlist` has a `OneToOneField` to `Sevadar`, meaning a sevadar can only ever appear on one waitlist. Contact attempts are stored as a counter with no log of individual attempts (when, by whom, outcome). The waitlist type (satsang seva, rotation, tour) is not captured.

### 1.10 `Sangat_Attendance` Has Hardcoded Venue Zones

`adults_main_hall`, `adults_family_area`, `children_family_area`, `children_lwr_story_time`, `children_life_talk`, `sangat_in_buses` are hardcoded columns matching one specific centre's layout. A different centre with different seating areas cannot use this model without a code change.

### 1.11 No Soft Deletes

Records are hard-deleted. There is no `deleted_at` pattern, so deleted records are gone from audit trails and reports permanently.

### 1.12 No UUID Primary Keys

All tables use auto-increment integers or manual CharFields as PKs. For an API-first system where IDs appear in URLs and are synced across environments, integers are predictable and leak row counts. UUIDs are the standard for external-facing identifiers.

---

## 2. Design Principles for the New Schema

- **UUID PKs everywhere.** All primary keys are `CHAR(36) UUID`. No auto-increment integers exposed externally.
- **Purpose-built reference tables.** No catch-all lookup table. Each domain concept has its own table or enum.
- **Enums for static values.** Gender, status variants, and other stable values become MySQL `ENUM` or small reference tables.
- **Audit FKs, not strings.** `created_by` and `updated_by` are FK to `user.id`. Every core table carries these four columns.
- **Soft deletes on core entities.** `deleted_at TIMESTAMP NULL` on members, sevadars, and seva records. Hard-delete only for reference data.
- **Owned addresses.** Each record that needs an address stores its own address columns (or a dedicated address row with a clear owner). No shared address rows.
- **Multi-centre users.** `user_centre_role` junction table replaces the single-centre FK on the user.
- **Flexible attendance zones.** Sangat attendance uses a child `attendance_zone` table rather than hardcoded columns.
- **Contact attempts as a log.** Waitlist contact attempts are a child table, not a counter.
- **Phase-aware.** Tables needed only in later phases are clearly marked but included in the schema from the start so Phase 1 does not paint Phase 2 into a corner.

---

## 3. Schema Overview

```
┌─────────────────────────────────────────────────────────────────┐
│  IDENTITY & ACCESS                                               │
│  user  ──►  user_centre_role  ──►  centre                       │
│                    │                                             │
│                    └──►  role  ──►  role_permission              │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  COMMUNITY (SANGAT)                                              │
│  member  ──►  centre                                             │
│  member  ──►  family_member  ──►  family                        │
│  member  ──►  member_address                                     │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  SEVADAR                                                         │
│  sevadar (1:1 member)                                            │
│     ├──►  emergency_contact                                      │
│     ├──►  sevadar_skill  ──►  skill                              │
│     ├──►  sevadar_certificate  ──►  certificate_type             │
│     ├──►  sevadar_document  ──►  document_type                   │
│     ├──►  sevadar_language  ──►  language                        │
│     ├──►  sevadar_availability  ──►  centre / event_type         │
│     ├──►  sevadar_id_card                                        │
│     └──►  waitlist_entry  ──►  waitlist_contact_attempt          │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  SEVA & EVENTS                                                   │
│  event  ──►  event_type / centre                                 │
│  seva_area  (hierarchical: category > area > sub_area)           │
│  seva  ──►  sevadar / event / seva_area                          │
│  seva_demand  ──►  event / seva_area                             │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  ATTENDANCE                                                      │
│  sevadar_attendance  ──►  seva                                   │
│  sangat_attendance  ──►  event                                   │
│  attendance_zone  ──►  sangat_attendance  (flexible zones)       │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  PHASE 3 - TOURS                                                 │
│  tour  ──►  event                                                │
│  tour_eoi  ──►  sevadar / tour                                   │
│  tour_assignment  ──►  tour_eoi / seva_area                      │
│  tour_prashad  ──►  tour / sevadar                               │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  PHASE 4 - ROTATION                                              │
│  rotation_cycle  ──►  centre                                     │
│  rotation_proposal  ──►  rotation_cycle / sevadar / seva_area    │
│  waitlist_entry  (reused from sevadar module)                    │
└─────────────────────────────────────────────────────────────────┘
```

---

## 4. Table Definitions

Columns listed as `-- audit` are the standard four: `created_by UUID FK user`, `created_at TIMESTAMP`, `updated_by UUID FK user`, `updated_at TIMESTAMP`. All PKs are UUID unless stated otherwise.

---

### 4.1 Identity and Access

#### `user`

Stores the minimal local profile for each authenticated user. Clerk is the source of truth for credentials and MFA. This table holds the local mirror.

```sql
user
  id              UUID PK
  clerk_user_id   VARCHAR(64) UNIQUE NOT NULL   -- Clerk's external user ID
  email           VARCHAR(255) UNIQUE NOT NULL
  first_name      VARCHAR(100)
  last_name       VARCHAR(100)
  is_active       BOOLEAN DEFAULT TRUE
  last_login_at   TIMESTAMP
  -- audit
```

**Why:** We do not store passwords. Clerk owns identity. We keep `clerk_user_id` so we can verify JWTs and link back to our user record without round-tripping to Clerk on every request.

#### `centre`

```sql
centre
  id              UUID PK
  name            VARCHAR(100) NOT NULL
  code            VARCHAR(10) UNIQUE NOT NULL    -- e.g. 'SYD', 'MEL', 'PER'
  state           ENUM('NSW','VIC','WA','SA','QLD','ACT','TAS','NT')
  street_address  VARCHAR(255)
  suburb          VARCHAR(100)
  postcode        CHAR(4)
  is_active       BOOLEAN DEFAULT TRUE
  notes           TEXT
  -- audit
```

**Why:** Centre is a first-class entity, not subordinate to a Codes row. The `code` field replaces the implicit magic strings used in the legacy system. `is_active` allows retiring a centre without deleting it.

#### `role`

```sql
role
  id              UUID PK
  name            VARCHAR(100) NOT NULL
  description     TEXT
  is_default      BOOLEAN DEFAULT FALSE          -- TRUE for the 5 built-in roles
  is_national     BOOLEAN DEFAULT FALSE          -- TRUE means scope is all centres
  -- audit
```

#### `permission`

```sql
permission
  id              UUID PK
  code            VARCHAR(100) UNIQUE NOT NULL   -- e.g. 'sevadar:read', 'attendance:write'
  module          VARCHAR(50) NOT NULL           -- e.g. 'sevadar', 'attendance', 'reports'
  description     VARCHAR(255)
```

#### `role_permission`

```sql
role_permission
  role_id         UUID FK role
  permission_id   UUID FK permission
  PRIMARY KEY (role_id, permission_id)
```

#### `user_centre_role`

This replaces the single `centre` FK on `SotsUser`. A user can belong to multiple centres with different roles at each.

```sql
user_centre_role
  id              UUID PK
  user_id         UUID FK user NOT NULL
  centre_id       UUID FK centre NULL            -- NULL means national scope
  role_id         UUID FK role NOT NULL
  granted_at      TIMESTAMP NOT NULL
  granted_by      UUID FK user NOT NULL
  expires_at      TIMESTAMP NULL                 -- NULL means indefinite
  UNIQUE (user_id, centre_id, role_id)
```

**Why:** The legacy schema forced one centre per user. This table allows a user to be Sydney Centre Admin and also National Viewer simultaneously. National roles have `centre_id = NULL`. The `expires_at` column supports temporary access grants (e.g. for a specific tour).

---

### 4.2 Community (Sangat)

#### `member`

Replaces `Person`. Renamed to avoid confusion with Python's concept of a class member.

```sql
member
  id                  UUID PK
  centre_id           UUID FK centre NOT NULL
  first_name          VARCHAR(100) NOT NULL
  middle_name         VARCHAR(100)
  last_name           VARCHAR(255) NOT NULL
  preferred_name      VARCHAR(100)               -- was nick_name
  gender              ENUM('M','F','O','U')       -- U = unspecified
  title               ENUM('Mr','Mrs','Ms','Dr','Other')
  birth_year          SMALLINT                    -- person-level; moved off sevadar in build (§0)
  current_occupation  VARCHAR(100)                -- person-level; moved off sevadar in build (§0)
  mobile              VARCHAR(20)
  alt_phone           VARCHAR(20)
  email               VARCHAR(255)
  status              ENUM('ACTIVE','INACTIVE','DECEASED','MOVED') NOT NULL DEFAULT 'ACTIVE'
  contact_preference  ENUM('YES','NO','UNSPECIFIED') DEFAULT 'UNSPECIFIED'
  comments            TEXT
  deleted_at          TIMESTAMP NULL
  -- audit
  UNIQUE (first_name, mobile)
```

**Why:** Gender, title, and status are now proper enums instead of FK to Codes. `preferred_name` replaces `nick_name`. `deleted_at` enables soft delete. `birth_year` and `current_occupation` live here (not on `sevadar`) because they are facts about the *person* — every sevadar is a member, and a sangat member can carry them while waitlisted before ever becoming a sevadar (see §0 / §4.3).

#### `member_address`

Owned address record per member. No sharing.

```sql
member_address
  id              UUID PK
  member_id       UUID FK member NOT NULL
  address_type    ENUM('HOME','POSTAL','OTHER') DEFAULT 'HOME'
  street_address  VARCHAR(255)
  suburb          VARCHAR(100) NOT NULL
  state           ENUM('NSW','VIC','WA','SA','QLD','ACT','TAS','NT') NOT NULL
  postcode        CHAR(4) NOT NULL
  country         VARCHAR(100) DEFAULT 'Australia'
  is_primary      BOOLEAN DEFAULT TRUE
  -- audit
```

**Why:** The legacy shared `Address` row meant changing one person's address could silently change another's. Each member now owns their address rows.

#### `family`

```sql
family
  id              UUID PK
  centre_id       UUID FK centre NOT NULL
  suburb          VARCHAR(100)
  state           ENUM('NSW','VIC','WA','SA','QLD','ACT','TAS','NT')
  postcode        CHAR(4)
  comments        TEXT
  -- audit
```

**Why:** Family PK was a random 6-char alphanumeric string generated in Python. UUID is simpler and collision-proof. Address fields are stored directly on family rather than via a shared Address FK.

#### `family_member`

```sql
family_member
  id              UUID PK
  family_id       UUID FK family NOT NULL
  member_id       UUID FK member NOT NULL UNIQUE   -- member can only be in one family
  relationship    ENUM('HEAD','SPOUSE','CHILD','PARENT','SIBLING','OTHER')
  -- audit
```

**Why:** Relationship type is now an enum rather than FK to Codes. The `UNIQUE` on `member_id` preserves the one-family-per-person constraint from the legacy system.

---

### 4.3 Sevadars

#### `sevadar`

One row per sevadar, one-to-one with member. Stripped of display methods and computed fields.

```sql
sevadar
  id                        UUID PK
  member_id                 UUID FK member UNIQUE NOT NULL
  status                    ENUM('ACTIVE','INACTIVE','BLOCKED','PENDING') NOT NULL DEFAULT 'PENDING'
  birth_year                SMALLINT                -- MOVED to member in build (frozen here, dropped later) — §0
  year_initiated            SMALLINT
  is_initiated              BOOLEAN NOT NULL DEFAULT FALSE
  current_occupation        VARCHAR(100)            -- MOVED to member in build (frozen here, dropped later) — §0
  previous_occupation       VARCHAR(100)            -- stays on sevadar (seva-profile background, not current)
  relevant_experience_yrs   DECIMAL(4,1)
  induction_completed       BOOLEAN DEFAULT FALSE
  qr_code                   CHAR(64) UNIQUE         -- generated on first activation
  general_comments          TEXT
  other_skill_notes         TEXT                    -- free text, separate from skill records
  seva_continuous_start_date DATE                   -- date they first started seva, uninterrupted
  verified                  BOOLEAN DEFAULT FALSE
  last_verified_at          DATE
  deleted_at                TIMESTAMP NULL
  -- audit
```

`seva_continuous_start_date` records when the sevadar first began seva, tracked separately from individual `seva.start_date` entries. This is used during rotation to show total tenure and distinguish between someone who has done seva for 10 years vs someone who started last year and happens to be in the same area.

**Why:** Birth year stays as a year integer (not a full date of birth) in keeping with the existing data. QR code remains as a column since it is used for physical ID cards and check-in - it should be generated once and be stable. **As built**, `birth_year` and `current_occupation` were relocated to `member` (§0 / §4.2) — they are person-level, and the waitlist (keyed to member) needs them for not-yet-sevadar members; the columns here are frozen and slated for removal. `previous_occupation` stays — it is seva-profile background rather than a current person fact.

#### `emergency_contact`

Replaces the flat `parent_1_*`, `parent_2_*`, and `emergency_contact_*` fields on Sevadar.

```sql
emergency_contact
  id              UUID PK
  sevadar_id      UUID FK sevadar NOT NULL
  name            VARCHAR(100) NOT NULL
  phone           VARCHAR(20) NOT NULL
  relationship    ENUM('PARENT','SPOUSE','SIBLING','CHILD','FRIEND','OTHER')
  is_primary      BOOLEAN DEFAULT FALSE
  notes           VARCHAR(255)
  -- audit
```

**Why:** The legacy schema could hold exactly two parent contacts and one emergency contact - three separate flat fields. This table supports any number of contacts with proper relationship labels.

#### `skill` and `sevadar_skill`

```sql
skill
  id          UUID PK
  code        VARCHAR(20) UNIQUE NOT NULL
  name        VARCHAR(100) NOT NULL
  category    VARCHAR(50)           -- loose grouping, not a FK
  is_active   BOOLEAN DEFAULT TRUE
  -- audit

sevadar_skill
  id              UUID PK
  sevadar_id      UUID FK sevadar NOT NULL
  skill_id        UUID FK skill NOT NULL
  notes           VARCHAR(255)
  UNIQUE (sevadar_id, skill_id)
  -- audit
```

**Why:** Skill `id` was a manual 10-char string PK in the legacy system. UUID PK is cleaner. Demand tracking removed from the skill table - that belongs in the planning phase tables.

#### `certificate_type` and `sevadar_certificate`

```sql
certificate_type
  id                  UUID PK
  name                VARCHAR(100) NOT NULL
  requires_id_number  BOOLEAN DEFAULT FALSE
  requires_expiry     BOOLEAN DEFAULT FALSE
  show_on_report      BOOLEAN DEFAULT FALSE
  -- audit

sevadar_certificate
  id                  UUID PK
  sevadar_id          UUID FK sevadar NOT NULL
  certificate_type_id UUID FK certificate_type NOT NULL
  id_number           VARCHAR(100)               -- licence class or cert number
  expiry_date         DATE
  document_url        VARCHAR(500)               -- Azure Blob Storage URL
  -- audit
```

#### `document_type` and `sevadar_document`

```sql
document_type
  id      UUID PK
  name    VARCHAR(100) NOT NULL UNIQUE
  -- audit

sevadar_document
  id                UUID PK
  sevadar_id        UUID FK sevadar NOT NULL
  document_type_id  UUID FK document_type NOT NULL
  document_url      VARCHAR(500) NOT NULL
  document_date     DATE
  notes             VARCHAR(255)
  -- audit
```

#### `language` and `sevadar_language`

```sql
language
  id      UUID PK
  code    CHAR(5) UNIQUE NOT NULL   -- ISO 639-1, e.g. 'en', 'hi', 'pa'
  name    VARCHAR(100) NOT NULL
  -- audit

sevadar_language
  id          UUID PK
  sevadar_id  UUID FK sevadar NOT NULL
  language_id UUID FK language NOT NULL
  UNIQUE (sevadar_id, language_id)
```

**Why:** The legacy system stored languages as M2M to Codes alongside a free-text `other_languages` field. There was no mechanism to reconcile them. A proper `language` reference table eliminates the free-text escape hatch.

#### `sevadar_availability`

```sql
sevadar_availability
  id              UUID PK
  sevadar_id      UUID FK sevadar NOT NULL
  centre_id       UUID FK centre NOT NULL
  event_type_id   UUID FK event_type NOT NULL
  weekday         ENUM('MON','TUE','WED','THU','FRI','SAT','SUN') NOT NULL
  UNIQUE (sevadar_id, centre_id, event_type_id, weekday)
  -- audit
```

#### `sevadar_id_card`

```sql
sevadar_id_card
  id                  UUID PK
  sevadar_id          UUID FK sevadar NOT NULL
  card_number         VARCHAR(50) NOT NULL
  issued_at           DATE
  handed_over_at      DATE
  handed_to           ENUM('SELF','OTHER') DEFAULT 'SELF'
  handover_details    VARCHAR(255)
  is_printed          BOOLEAN DEFAULT FALSE
  comments            TEXT
  -- audit
```

---

### 4.4 Events and Seva

#### `event_type`

Replaces the event type rows in `Codes`.

```sql
event_type
  id          UUID PK
  code        VARCHAR(20) UNIQUE NOT NULL   -- e.g. 'SATSANG', 'TOUR', 'REGULAR'
  name        VARCHAR(100) NOT NULL
  is_active   BOOLEAN DEFAULT TRUE
  -- audit
```

#### `event`

```sql
event
  id              UUID PK
  centre_id       UUID FK centre NOT NULL
  event_type_id   UUID FK event_type NOT NULL
  name            VARCHAR(200) NOT NULL
  start_date      DATE
  end_date        DATE
  is_active       BOOLEAN DEFAULT TRUE
  notes           TEXT
  -- audit
```

#### `seva_area`

Replaces the confusing `Seva_Area_Detail` model. A simple self-referencing hierarchy: category > area > sub-area.

There are four top-level categories seeded at deploy time:

| code | name |
|---|---|
| `SATSANG` | Satsang |
| `PROPERTY` | Property |
| `TOUR` | Tour |
| `NATIONAL` | National |

```sql
seva_area
  id            UUID PK
  parent_id     UUID FK seva_area NULL    -- NULL means top-level category
  event_type_id UUID FK event_type NOT NULL
  name          VARCHAR(100) NOT NULL
  code          VARCHAR(30) UNIQUE NOT NULL
  depth         TINYINT NOT NULL DEFAULT 0  -- 0=category, 1=area, 2=sub-area
  is_active     BOOLEAN DEFAULT TRUE
  -- audit
```

Which categories participate in rotation is not fixed in the schema. When a coordinator creates a rotation cycle they select the category via `rotation_cycle.category_area_id`. This keeps the decision at runtime - Satsang is most common, Property can also apply, and nothing prevents running a rotation for any other category in future.

**Why:** The legacy `Seva_Area_Detail` mixed FKs to Codes and a plain `CharField` to represent a 4-level hierarchy. This self-referencing table is a standard tree structure - easy to query, easy to extend with new levels, and every node is the same type.

#### `seva`

```sql
seva
  id              UUID PK
  sevadar_id      UUID FK sevadar NOT NULL
  event_id        UUID FK event NOT NULL
  seva_area_id    UUID FK seva_area NOT NULL
  role            ENUM('SEVADAR','COORDINATOR','ASSISTANT_COORDINATOR','LEAD')
  status          ENUM('ACTIVE','INACTIVE','CLOSED') NOT NULL DEFAULT 'ACTIVE'
  start_date      DATE
  end_date        DATE
  comments        TEXT
  deleted_at      TIMESTAMP NULL
  -- audit
```

**Why:** `centre` FK removed - the event already has a centre and the sevadar already has a centre. Storing it a third time served no purpose and could go out of sync. `role` is an enum rather than a FK to Codes.

#### `seva_demand`

```sql
seva_demand
  id              UUID PK
  event_id        UUID FK event NOT NULL
  seva_area_id    UUID FK seva_area NOT NULL
  required_count  SMALLINT NOT NULL DEFAULT 0
  notes           TEXT
  UNIQUE (event_id, seva_area_id)
  -- audit
```

---

### 4.5 Attendance

#### `sevadar_attendance`

Attendance is recorded directly against the sevadar and the event - not against a seva assignment. A sevadar shows up to an event; that fact is independent of which area they were assigned to. The area they worked in that day is captured optionally but is not the anchor for the attendance record.

```sql
sevadar_attendance
  id              UUID PK
  sevadar_id      UUID FK sevadar NOT NULL
  event_id        UUID FK event NOT NULL
  seva_area_id    UUID FK seva_area NULL    -- which area they worked in that session (optional)
  scheduled_at    TIMESTAMP
  checked_in_at   TIMESTAMP
  checked_out_at  TIMESTAMP
  check_in_method ENUM('QR','MANUAL','IMPORT') DEFAULT 'MANUAL'
  notes           TEXT
  -- audit
  INDEX (sevadar_id, checked_in_at)
```

Status is derived: null `checked_in_at` = not checked in; `checked_in_at` set + null `checked_out_at` = checked in; both set = checked out. Attendance history for a sevadar is a simple query on `sevadar_id` - no join through seva assignments needed. This also means attendance is not lost if a seva assignment is later changed or closed.

#### `sangat_attendance`

```sql
sangat_attendance
  id          UUID PK
  event_id    UUID FK event NOT NULL
  event_date  DATE NOT NULL
  cars        SMALLINT DEFAULT 0
  comments    TEXT
  UNIQUE (event_id, event_date)
  -- audit
```

#### `attendance_zone`

Replaces the hardcoded `adults_main_hall`, `adults_family_area`, etc. columns. Each centre can define its own zone names.

```sql
attendance_zone_type
  id          UUID PK
  centre_id   UUID FK centre NOT NULL
  name        VARCHAR(100) NOT NULL             -- e.g. 'Main Hall', 'Family Area'
  category    ENUM('ADULT','CHILD','OTHER')
  sort_order  TINYINT DEFAULT 0
  is_active   BOOLEAN DEFAULT TRUE
  UNIQUE (centre_id, name)
  -- audit

attendance_zone_count
  id                      UUID PK
  sangat_attendance_id    UUID FK sangat_attendance NOT NULL
  zone_type_id            UUID FK attendance_zone_type NOT NULL
  count                   SMALLINT NOT NULL DEFAULT 0
  UNIQUE (sangat_attendance_id, zone_type_id)
```

**Why:** The legacy schema had six hardcoded columns that matched one centre's layout. This two-table design lets each centre define their own zones through the admin interface. Total calculations that used to be hardcoded methods (`total_adults()`, `total_children()`) become queries filtered by `category`.

---

### 4.6 Waitlist

The waitlist is keyed to `member`, not `sevadar`. Every sevadar is a member, so sevadar-specific data is always reachable via the member FK. Keying to member means a sangat community member who has never done seva can be placed on the waitlist. Their `sevadar` record is created only when they are actually brought into active seva.

#### `waitlist_type`

```sql
waitlist_type
  id          UUID PK
  code        VARCHAR(30) UNIQUE NOT NULL    -- e.g. 'SATSANG', 'TOUR', 'ROTATION'
  name        VARCHAR(100) NOT NULL
  centre_id   UUID FK centre NULL            -- NULL means national / any centre
  -- audit
```

#### `waitlist_entry`

Replaces the OneToOne `Waitlist`. Supports multiple waitlist types and is keyed to `member` (not `sevadar`) so sangat members who are not yet sevadars can be waitlisted.

```sql
waitlist_entry
  id                      UUID PK
  member_id               UUID FK member NOT NULL     -- keyed to member, not sevadar; every sevadar is a member
  waitlist_type_id        UUID FK waitlist_type NOT NULL
  centre_id               UUID FK centre NOT NULL
  position                SMALLINT NOT NULL DEFAULT 0 -- ordering within the waitlist; lower = higher priority
  status                  ENUM('WAITING','CONTACTED','ACCEPTED','DECLINED','REMOVED') NOT NULL DEFAULT 'WAITING'
  assigned_caller_id      UUID FK user NULL            -- which user is responsible for calling this person
  can_reach_on_time       BOOLEAN                      -- can reach by the required time (e.g. 7:30 AM)
  wednesday_available     BOOLEAN                      -- specifically whether they can commit to Wednesdays
  transport_mode          ENUM('OWN_CAR','PUBLIC','CARPOOL','BUS','OTHER')
  has_family_dependent    BOOLEAN
  family_arrangement      TEXT
  original_waitlisted_at  DATE NOT NULL
  revised_waitlisted_at   DATE
  revised_by_user_id      UUID FK user
  is_available            BOOLEAN
  notes                   TEXT
  deleted_at              TIMESTAMP NULL
  UNIQUE (member_id, waitlist_type_id, centre_id)
  -- audit
```

**Why `member_id` and not `sevadar_id`:** Every sevadar is a member, but not every member is a sevadar. Keying the waitlist to `member` means a sangat member can be placed on the waitlist before they have ever done seva - which is the correct model. When they are brought into active seva, the `sevadar` record is created at that point and is reachable via `member_id -> sevadar`. There is no need to store `sevadar_id` here. The `position` field allows callers to reorder entries - moving someone to the back of the list sets their position to `MAX(position) + 1` for that waitlist and centre.

#### `waitlist_seva_restriction`

Stores seva categories or areas that a waitlisted member has indicated they cannot or do not wish to do. Referenced during rotation to avoid proposing incompatible assignments.

```sql
waitlist_seva_restriction
  id                UUID PK
  waitlist_entry_id UUID FK waitlist_entry NOT NULL
  seva_area_id      UUID FK seva_area NOT NULL    -- the area or category they cannot do
  reason            TEXT
  -- audit
```

#### `waitlist_contact_attempt`

Each caller interaction is a separate log row. Callers are assigned via `waitlist_entry.assigned_caller_id` and record each attempt here.

```sql
waitlist_contact_attempt
  id                UUID PK
  waitlist_entry_id UUID FK waitlist_entry NOT NULL
  attempted_at      TIMESTAMP NOT NULL
  attempted_by      UUID FK user NOT NULL
  method            ENUM('CALL','SMS','EMAIL','IN_PERSON')                          -- how the caller reached out (added in build)
  outcome           ENUM('NO_ANSWER','LEFT_MESSAGE','SPOKE','DECLINED','ACCEPTED')  -- nullable; an attempt can be logged without one
  notes             TEXT
  -- audit
```

**Why:** The legacy model stored only a count (`caller_attempts`) and a single freetext blob. This table gives a complete history - who called, how, when, what was said. Multiple callers can be assigned to the same waitlist entry over time, and the full thread is preserved. (`method` and nullable `outcome` were added during the build to back the contact-log UI — see §0.)

---

### 4.7 Phase 2 - Reporting Support

No new tables are required for Phase 2. The reporting and analytics layer reads from the operational tables above. Key views that Phase 2 will materialise:

- `v_sevadar_attendance_summary` - attendance rate per sevadar per period
- `v_seva_demand_vs_actual` - demand vs actual allocation per event and area
- `v_sangat_attendance_trend` - zone-level headcount over time per centre

These are read-only views or pre-computed aggregations, not additional schema.

---

### 4.8 Phase 3 - Tour Module

#### `tour`

A tour is a specialised event. Rather than overloading the `event` table, `tour` has its own table linked to an event record.

```sql
tour
  id              UUID PK
  event_id        UUID FK event NOT NULL UNIQUE
  name            VARCHAR(200) NOT NULL
  description     TEXT
  eoi_open_at     TIMESTAMP                -- when EOI submissions open
  eoi_close_at    TIMESTAMP                -- when EOI submissions close
  status          ENUM('DRAFT','EOI_OPEN','EOI_CLOSED','ASSIGNMENTS_CONFIRMED','COMPLETE')
  -- audit
```

#### `tour_eoi`

Expression of Interest submitted by a sevadar for a tour.

```sql
tour_eoi
  id                  UUID PK
  tour_id             UUID FK tour NOT NULL
  sevadar_id          UUID FK sevadar NOT NULL
  preferred_area_id   UUID FK seva_area NULL
  availability_notes  TEXT
  other_notes         TEXT
  status              ENUM('SUBMITTED','UNDER_REVIEW','ACCEPTED','DECLINED','WITHDRAWN') NOT NULL DEFAULT 'SUBMITTED'
  submitted_at        TIMESTAMP NOT NULL
  reviewed_by         UUID FK user NULL
  reviewed_at         TIMESTAMP NULL
  UNIQUE (tour_id, sevadar_id)
  -- audit
```

#### `tour_assignment`

Confirmed seva assignment for an accepted EOI.

```sql
tour_assignment
  id              UUID PK
  tour_eoi_id     UUID FK tour_eoi NOT NULL
  seva_area_id    UUID FK seva_area NOT NULL
  role            ENUM('SEVADAR','COORDINATOR','ASSISTANT_COORDINATOR','LEAD')
  confirmed_at    TIMESTAMP
  notes           TEXT
  -- audit
```

#### `tour_prashad`

Prashad allocation and distribution tracking for a tour.

```sql
tour_prashad
  id                  UUID PK
  tour_id             UUID FK tour NOT NULL
  sevadar_id          UUID FK sevadar NOT NULL
  allocated_quantity  DECIMAL(8,2)
  unit                VARCHAR(20)           -- e.g. 'kg', 'packet', 'box'
  distributed_at      TIMESTAMP NULL
  distributed_by      UUID FK user NULL
  notes               TEXT
  UNIQUE (tour_id, sevadar_id)
  -- audit
```

---

### 4.9 Phase 4 - Rotation Module

Rotation runs once per year per centre. Based on experience, a full cycle takes approximately 30 days from opening to confirmation. Cycles typically open on 1 June. Rotation primarily applies to Satsang areas but can also cover Property. Tour and National areas are excluded.

Each sevadar in active seva under a rotation-eligible category gets a proposal row. Waitlisted members being brought in also get a proposal row. The rotation planner works through the full list, marks each row with an action, collects lead feedback, and confirms the cycle.

#### Feedback Form Generation

Before leads submit feedback, the system generates one Excel file per active seva area within the rotation cycle. Each file is named after the area (e.g. `Kitchen_Feedback_July_2025.xlsx`) and is pre-populated with:
- Area name in the header
- One row per sevadar currently assigned to that area, with Title, First Name, Last Name filled in
- A hidden column containing each sevadar's `member_id` UUID
- Empty rating columns (Attendance, Punctuality, Follows Instructions, Responsible, Team Player, Takes Initiative) and a Comments column ready for the lead to fill in

When the completed form is returned, the system imports it and matches each row back to the correct `member_id` using the hidden UUID column. Name columns are displayed to the lead for readability but are never used for matching.

#### `rotation_cycle`

One cycle per centre per year, scoped to a top-level seva area category.

```sql
rotation_cycle
  id                    UUID PK
  centre_id             UUID FK centre NOT NULL
  category_area_id      UUID FK seva_area NOT NULL  -- must be depth=0 and rotation_eligible=TRUE
  name                  VARCHAR(100) NOT NULL        -- e.g. 'Sydney Satsang 2027 Rotation'
  cycle_year            SMALLINT NOT NULL
  status                ENUM('DRAFT','IN_REVIEW','CONFIRMED','COMPLETE') NOT NULL DEFAULT 'DRAFT'
  opens_at              DATE                         -- typically 1 June
  target_close_at       DATE                         -- typically ~30 days after opens_at
  confirmed_at          DATE
  notes                 TEXT
  UNIQUE (centre_id, category_area_id, cycle_year)
  -- audit
```

`category_area_id` scopes the cycle to a single top-level category. A centre running both Satsang and Property rotations in the same year would have two separate `rotation_cycle` rows. This keeps proposals, feedback forms, and reporting cleanly separated per category.

#### `rotation_proposal`

One row per sevadar or waitlisted member being considered in the cycle. `action` is the core decision field that drives the UI colour coding (blue = KEEP, yellow = ROTATE or NEW, red = DISCONTINUE).

```sql
rotation_proposal
  id                        UUID PK
  rotation_cycle_id         UUID FK rotation_cycle NOT NULL
  member_id                 UUID FK member NOT NULL       -- keyed to member; sevadar is reachable via member
  current_seva_area_id      UUID FK seva_area NULL        -- NULL if not currently assigned (waitlist entrant)
  current_seva_start_date   DATE                          -- when they started in their current area
  proposed_seva_area_id     UUID FK seva_area NULL        -- NULL for DISCONTINUE / REMOVE actions
  action                    ENUM('KEEP','ROTATE','DISCONTINUE','NEW','REMOVE_FROM_WAITLIST') NOT NULL DEFAULT 'KEEP'
  from_waitlist             BOOLEAN DEFAULT FALSE         -- TRUE if this person is being brought in from the waitlist
  waitlist_entry_id         UUID FK waitlist_entry NULL   -- populated when from_waitlist = TRUE
  discontinuation_reason    TEXT                          -- required when action = DISCONTINUE
  status                    ENUM('DRAFT','CONFIRMED') NOT NULL DEFAULT 'DRAFT'
  confirmed_by              UUID FK user NULL
  confirmed_at              TIMESTAMP NULL
  comments                  TEXT
  -- audit
  UNIQUE (rotation_cycle_id, member_id)
```

**Action meanings:**
- `KEEP` - sevadar stays in their current area (blue in the UI)
- `ROTATE` - sevadar moves to a different area (yellow - shown in both "moved from" and "moved to" views)
- `NEW` - bringing in a new member to an area (yellow)
- `DISCONTINUE` - sevadar is leaving seva; `discontinuation_reason` must be populated (red in the UI)
- `REMOVE_FROM_WAITLIST` - waitlisted member is removed without being assigned (red)

**Why `member_id` only:** Every sevadar is a member, so the sevadar record is always reachable via `member_id -> sevadar`. Storing `sevadar_id` separately would be redundant and could go out of sync. For waitlisted members who are not yet sevadars, the `sevadar` record simply does not exist yet - there is nothing to store.

#### `rotation_lead_feedback`

The feedback form sent to leads each rotation cycle asks them to rate every sevadar in their area across six dimensions on a 1-5 scale, indicate whether the sevadar wants to continue seva, and leave free-text comments. The schema mirrors this form exactly so the rotation planner can see lead feedback inline alongside each proposal without any manual cross-referencing.

The form columns are:
- **Attendance** - how reliably the sevadar shows up
- **Punctuality** - whether they arrive on time
- **Follows Instructions** - how well they follow direction
- **Responsible** - reliability and ownership of their role
- **Team Player** - how well they work with others
- **Takes Initiative** - whether they go beyond what is asked

```sql
rotation_lead_feedback
  id                          UUID PK
  rotation_proposal_id        UUID FK rotation_proposal NOT NULL
  member_id                   UUID FK member NOT NULL      -- pre-populated hidden field in the form; used for matching on import
  lead_id                     UUID FK user NOT NULL        -- the team lead submitting the form
  seva_area_id                UUID FK seva_area NOT NULL   -- the area this lead is rating for
  rating_attendance           TINYINT CHECK (rating_attendance BETWEEN 1 AND 5)
  rating_punctuality          TINYINT CHECK (rating_punctuality BETWEEN 1 AND 5)
  rating_follows_instructions TINYINT CHECK (rating_follows_instructions BETWEEN 1 AND 5)
  rating_responsible          TINYINT CHECK (rating_responsible BETWEEN 1 AND 5)
  rating_team_player          TINYINT CHECK (rating_team_player BETWEEN 1 AND 5)
  rating_takes_initiative     TINYINT CHECK (rating_takes_initiative BETWEEN 1 AND 5)
  wants_to_continue           BOOLEAN                      -- "Would like to continue Seva if given opportunity"
  can_attend_wednesday        BOOLEAN                      -- lead's direct knowledge of Wednesday availability
  recommends_action           ENUM('KEEP','ROTATE','DISCONTINUE') NULL  -- advisory only; coordinator decides
  comments                    TEXT
  submitted_at                TIMESTAMP NOT NULL
  -- audit
  UNIQUE (rotation_proposal_id, lead_id)
```

**`member_id` as a hidden form field:** When the feedback spreadsheet is generated for a lead, each sevadar row is pre-populated with their `member_id` in a hidden column alongside Title, First Name, Last Name. The lead never sees it, but when the completed form is returned and imported, the system matches on `member_id` rather than name. This eliminates ambiguity entirely - name matching breaks the moment there are two people with the same first name in the same area, or a name is spelled differently. `member_id` is also stored directly on the feedback row (not just derivable via `rotation_proposal_id`) so feedback can be queried per sevadar without joining through the proposal.

**Why the ratings are individual columns and not a child table:** The six dimensions are fixed and come directly from the feedback form. One row per sevadar per lead maps directly to one filled-in form row. Aggregating across leads (average score, lowest-rated dimension) is a simple query across these columns.

**Why separate from the proposal:** The rotation coordinator makes the final call. Lead feedback is advisory input, not the decision. Storing it separately means it is never overwritten when the coordinator confirms or changes the proposal, and any disagreement between leads is preserved in full.

---

## 5. Phase Coverage

| Table | Phase 1 | Phase 2 | Phase 3 | Phase 4 |
|---|---|---|---|---|
| user, centre, role, permission, user_centre_role | Core | - | - | - |
| member, member_address, family, family_member | Core | - | - | - |
| sevadar, emergency_contact, sevadar_skill, sevadar_certificate | Core | - | - | - |
| sevadar_document, sevadar_language, sevadar_availability, sevadar_id_card | Core | - | - | - |
| event_type, event, seva_area, seva, seva_demand | Core | - | - | - |
| sevadar_attendance, sangat_attendance, attendance_zone_type, attendance_zone_count | Core | - | - | - |
| waitlist_type, waitlist_entry, waitlist_seva_restriction, waitlist_contact_attempt | Core | - | - | Active |
| Reporting views | - | Introduced | - | - |
| tour, tour_eoi, tour_assignment, tour_prashad | - | - | Introduced | - |
| rotation_cycle, rotation_proposal, rotation_lead_feedback | - | - | - | Introduced |

---

## 6. Migration Notes

### Codes Table

Every FK to `Codes` must be mapped to its equivalent in the new schema. The following Codes `field_name` values exist in the legacy database and their new home:

| Legacy field_name | New table / column |
|---|---|
| Status (sevadar) | `sevadar.status` ENUM |
| Status (person) | `member.status` ENUM |
| Status (seva) | `seva.status` ENUM |
| Gender | `member.gender` ENUM |
| Title | `member.title` ENUM |
| EventType | `event_type` table |
| SevaArea | `seva_area` table |
| SevaCategory | `seva_area` table (depth=0) |
| Weekday | `sevadar_availability.weekday` ENUM |
| Language | `language` table |
| Relationship | `family_member.relationship` ENUM / `emergency_contact.relationship` ENUM |
| Transport | `waitlist_entry.transport_mode` ENUM |
| ImportType | `data_import.import_type` VARCHAR |

### Address Data

The shared `Address` rows in the legacy system need to be duplicated into owned rows per member and per family during migration. Because the unique constraint on the legacy table prevented address duplication, the same address row may be referenced by multiple people. The migration script must copy the address data to each referencing record independently.

### Audit Columns

Legacy `created_by` / `updated_by` strings need to be matched to `user` rows where possible. Where no match is found, a migration sentinel user (`id = 00000000-0000-0000-0000-000000000000`, `email = migration@sims.org.au`) should be used to preserve row integrity.
