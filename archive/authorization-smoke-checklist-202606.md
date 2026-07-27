# Authorization — manual smoke checklist

Per-role manual verification of the Phase 2 RBAC. Pairs with the automated
backend suite (`pytest` in `sims-backend`, 22 cases) which already covers the
matrix, scope isolation, and provisioning.

## How to drive each role

The local **dev bypass** (`APP_ENV=development` / `NEXT_PUBLIC_DEV_NO_AUTH=true`)
always resolves to a **national superuser**, so it is *not* suitable for testing
individual roles. To exercise a specific role, use one of:

- **Real Clerk accounts (recommended):** sign in as a test user, then have an
  admin assign the role under **Settings → Roles & permissions**. Repeat per
  role.
- **Direct API checks:** seed a user + `user_centre_role` row in the DB and call
  the API with that user's Clerk token.

Pick **two centres** (call them X and Y) for the centre-scoped checks.

---

## Per-role checklist

For each role below, confirm: (a) the **sidebar** shows only the expected items,
(b) an **allowed write** succeeds, (c) a **forbidden write** returns 403 (toast /
hidden button), and (d) **centre scope** is correct.

### NATIONAL_ADMIN (no centre scope)
- [ ] Sidebar shows every section incl. Admin → **Roles & permissions**.
- [ ] Centre switcher lists **all** centres.
- [ ] Allowed write: create a centre (`POST /centres`) → 201.
- [ ] Allowed write: edit a sevadar in centre X and in centre Y → both 200.
- [ ] Can assign **any** role in any centre under /settings/roles.

### NATIONAL_VIEWER (no centre scope)
- [ ] Sidebar shows read sections; **no** "Roles & permissions"; no Add buttons.
- [ ] Centre switcher lists **all** centres.
- [ ] Allowed: open any sevadar/member/waitlist across centres → 200.
- [ ] Forbidden write: edit a sevadar → 403 (and the Add/Edit buttons are hidden).
- [ ] Forbidden: `POST /centres` → 403.

### CENTRE_ADMIN of centre X
- [ ] Sidebar shows People/Seva/Rotation + Admin → **Roles & permissions**.
- [ ] Centre switcher lists **only centre X**.
- [ ] Lists (sevadars, members, waitlist, rotation) show **only X's** rows.
- [ ] Allowed write: add/edit a sevadar in X → 201/200; "Add sevadar" visible.
- [ ] Centre isolation: `GET /centres/{Y}` and editing a Y sevadar → **403**.
- [ ] Role assignment: can assign **VIEWER/COORDINATOR/CENTRE_ADMIN** within X;
      assigning a **national** role or a role in **Y** → **403**.

### COORDINATOR of centre X
- [ ] Sidebar shows Sevadars, Sangat (read), Waitlist, Rotation; **no** Admin
      "Roles & permissions"; no "Add member" button (member is read-only).
- [ ] Allowed write: add/edit a sevadar, manage waitlist, edit rotation in X.
- [ ] Forbidden: edit a member (`PATCH /members/{id}`) → 403.
- [ ] Forbidden: open /settings/roles directly → "Not authorized".
- [ ] The waitlist **caller picker** loads (it's allowed via `waitlist.write`).

### VIEWER of centre X
- [ ] Sidebar shows read sections only; no Add/Edit buttons anywhere.
- [ ] Lists show only X's rows.
- [ ] Forbidden write: any create/edit → 403.

### Brand-new user (default VIEWER @ NULL centre)
- [ ] After `POST /users/sync` (created), signing in shows the **"Pending role
      assignment — contact your administrator"** screen.
- [ ] `GET /users/me` returns `permissions: []`, `centre_ids: []`.
- [ ] After an admin assigns VIEWER @ centre X, the app loads scoped to X.

---

## Quick automated evidence

```bash
# backend
cd sims-backend && pytest          # 22 passing
alembic upgrade head               # seeds 5 roles / 19 perms / 51 grants
```
