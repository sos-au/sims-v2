# SIMS Authorization (RBAC)

> Radha Soami Satsang Beas, Australia · Phase 2 (authorization) · June 2026

This document describes how role-based access control works in SIMS: the roles,
the permission matrix, where the checks live, and how to evolve them. It reflects
the implementation shipped across `sims-backend` PRs #1–#3 and `sims-frontend`
PRs #1–#2.

---

## 1. Concepts

SIMS authorization has three data tables (all pre-existing, seeded in Phase 2):

| Table | Purpose |
|---|---|
| `role` | The five named roles. Flags: `is_national`, `is_default`. |
| `permission` | The permission catalogue (`module.action` codes). |
| `role_permission` | Many-to-many: which permissions each role grants. |
| `user_centre_role` | A user's role **assignment**, optionally scoped to a `centre_id`, optionally time-boxed via `expires_at`, with `granted_by`. |

The single source of truth for roles, permissions and the matrix is
[`app/models/role_enum.py`](https://github.com/sos-au/sims-backend/blob/main/app/models/role_enum.py).
The seed migration (`0007_seed_roles_permissions`) and the test harness both
build their rows from it via `seed_rbac()`, so they can never drift.

---

## 2. Roles

| Role | National? | Default? | Intent |
|---|:--:|:--:|---|
| `NATIONAL_ADMIN` | ✓ | | Full access across all centres. |
| `NATIONAL_VIEWER` | ✓ | | Read-only across all centres. |
| `CENTRE_ADMIN` | | | Full read/write for assigned centre(s), plus role assignment. |
| `COORDINATOR` | | | Manage sevadars, rotation and waitlist for assigned centre(s). |
| `VIEWER` | | ✓ | Read-only within assigned centre(s). |

---

## 3. Permission matrix

Permission codes are `module.action`. Modules: `centre`, `member`, `sevadar`,
`rotation`, `waitlist`, `user`. Actions: `read`, `write`, `delete`. Plus the
standalone `role.assign`.

| Permission | NAT_ADMIN | NAT_VIEWER | CENTRE_ADMIN | COORDINATOR | VIEWER |
|---|:--:|:--:|:--:|:--:|:--:|
| `centre.read`    | ✓ | ✓ | ✓ |   | ✓ |
| `centre.write`   | ✓ |   | ✓ |   |   |
| `centre.delete`  | ✓ |   |   |   |   |
| `member.read`    | ✓ | ✓ | ✓ | ✓ | ✓ |
| `member.write`   | ✓ |   | ✓ |   |   |
| `member.delete`  | ✓ |   |   |   |   |
| `sevadar.read`   | ✓ | ✓ | ✓ | ✓ | ✓ |
| `sevadar.write`  | ✓ |   | ✓ | ✓ |   |
| `sevadar.delete` | ✓ |   |   |   |   |
| `rotation.read`  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `rotation.write` | ✓ |   | ✓ | ✓ |   |
| `rotation.delete`| ✓ |   |   |   |   |
| `waitlist.read`  | ✓ | ✓ | ✓ | ✓ | ✓ |
| `waitlist.write` | ✓ |   | ✓ | ✓ |   |
| `waitlist.delete`| ✓ |   |   |   |   |
| `user.read`      | ✓ | ✓ | ✓ |   | ✓ |
| `user.write`     | ✓ |   | ✓ |   |   |
| `user.delete`    | ✓ |   |   |   |   |
| `role.assign`    | ✓ |   | ✓ |   |   |
| **Totals**       | 19 | 6 | 13 | 7 | 6 |

> `.delete` permissions are catalogued for forward use; there are no DELETE
> endpoints on data resources yet, and `CENTRE_ADMIN` deliberately does not get
> them.

---

## 4. Scope semantics

A user's *effective* permissions depend on **how** a role is assigned:

- **National role** (`is_national`): grants its permissions across **every**
  centre, regardless of the assignment's `centre_id`.
- **Centre-scoped role** assigned to `centre_id = X`: grants its permissions
  **only within centre X**.
- **Centre-scoped role assigned with `centre_id = NULL`**: grants **nothing**.
  This is the deliberate state of a freshly provisioned user (see §6).

`get_user_roles_and_permissions(db, user_id, centre_id)` returns the effective
set for a centre context (`centre_id=None` → national-scope permissions only).
`get_effective_access(db, user_id)` returns the richer `EffectiveAccess`
(national permissions, per-centre permissions, `centre_ids`, `is_national`)
used by the API and `/users/me`. Expired assignments (`expires_at <= now`) are
ignored.

---

## 5. Where the checks live

### Backend — two layers

1. **Permission gate.** Every route declares its permission via a FastAPI
   dependency in [`app/api/deps.py`](https://github.com/sos-au/sims-backend/blob/main/app/api/deps.py):

   ```python
   @router.get("", dependencies=[Depends(require_permission("member.read"))])
   def list_members(...): ...
   ```

   `require_permission(*perms)` raises **403** unless the user holds **at least
   one** of the named permissions anywhere in scope. `dependencies=[...]` keeps
   handler signatures clean.

2. **Centre isolation.** Handlers that touch a specific centre's rows enforce
   isolation per-row / per-query:
   - `assert_centre_access(access, centre_id)` — 403 unless the user is national
     or scoped to that centre. Used by single-resource get/update after
     resolving the row's owning centre (sevadar/seva resolve it via the member;
     rotation via the cycle).
   - `allowed_centre_ids(access, requested_centre_id)` — returns the centre ids a
     list query should be filtered to (`None` = national/unrestricted, `[]` = no
     scope → no rows), and 403s on an out-of-scope explicit request.

   So a `CENTRE_ADMIN` of centre X cannot read or write centre Y's data, and
   list endpoints only ever return the user's own centres.

**Exceptions (intentionally not permission-gated):** `GET /health`
(unauthenticated), `POST /users/sync` (the Clerk webhook — authenticated by
Svix signature instead), and `GET /users/me` (authenticated-only).

**Development bypass:** when `APP_ENV=development`, the singleton dev user
(`clerk_user_id=dev-local`) resolves to a synthetic national superuser, so local
`curl` works without Clerk or seeded roles. `NEXT_PUBLIC_DEV_NO_AUTH=true` makes
the frontend send `X-Dev-User: 1`. This bypass is unchanged by Phase 2.

### Frontend

- `useCurrentUser()` (`src/lib/hooks/use-current-user.ts`) fetches `/users/me`
  and caches it (React Query); exposes `can()`, `hasRole()`, `highestRole`,
  `centreIds`, `isNational`.
- `<Can permission|role fallback>` (`src/components/can.tsx`) conditionally
  renders UI.
- The sidebar filters nav items by permission; the `(app)` shell's `AuthGate`
  shows a "Pending role assignment" screen to a signed-in user with **zero
  effective permissions**.
- Settings → Roles & permissions (`/settings/roles`, gated `role.assign`) is the
  admin UI for assigning/revoking roles per centre.

> The frontend gating is **UX only**. The backend independently enforces every
> permission and centre check — a hidden button does not imply a protected API.

---

## 6. User provisioning & the default role

New Clerk users arrive via the **`POST /users/sync`** webhook (Svix-signed). On
first creation the user is granted the seeded `is_default` role — **`VIEWER`
with `centre_id = NULL`**. Per §4 that grants **nothing**: the user can sign in
but sees the "Pending role assignment" screen until an admin assigns a real,
centre-scoped role.

> **To change the default**, flip `is_default` to a different role in
> `role_enum.py` (and re-seed), or change the centre the webhook assigns. This
> is the most restrictive safe default; revisit if you want new users to land
> with baseline access.

`CLERK_WEBHOOK_SECRET` (format `whsec_…`) must be set in production; without it
the webhook is accepted only in development.

### Bootstrapping the first admin

New signups default to `VIEWER`@NULL (no access), so the very first user would be
locked out with no admin to promote them. Two bootstrap paths solve this:

1. **`BOOTSTRAP_ADMIN_EMAILS` (preferred).** A comma-separated list of emails.
   When `/users/sync` upserts a user whose primary email is in the list **and who
   has zero role assignments**, they are granted `NATIONAL_ADMIN` (centre_id
   NULL, no expiry) instead of the default role. Idempotent — an existing /
   already-roled user is never re-granted.

   ```bash
   # set on the backend, then sign in with Clerk using that email:
   BOOTSTRAP_ADMIN_EMAILS=you@example.com
   ```
   **Unset the env var once your founding admin is in place** (it only acts on
   role-less users, but leaving it set means a revoked-to-zero admin could be
   re-promoted on their next sync).

2. **CLI fallback** — for when the webhook isn't reachable (e.g. local dev
   without ngrok). Same idempotency (grants only when the user has zero roles);
   the user must have signed in once so a `User` row exists:

   ```bash
   DB_URL=… python scripts/grant_admin.py you@example.com   # or a clerk_user_id
   # inside docker:
   docker compose exec -T -e PYTHONPATH=/app -w /app app \
       python scripts/grant_admin.py you@example.com
   ```

### Who can assign roles

`role.assign` is held by `NATIONAL_ADMIN` and `CENTRE_ADMIN`. A **national**
admin may assign any role in any centre. A **centre-scoped** admin may only
assign/revoke **non-national** roles **within a centre they themselves hold** —
enforced in the `POST`/`DELETE /users/{id}/roles` handlers.

---

## 7. How to add a new role

1. Add the role to the `Role` enum and `ROLE_META` (set `is_national` /
   `is_default`) in `app/models/role_enum.py`.
2. Add its permission set to `ROLE_PERMISSIONS` (reuse existing permission
   codes, or add new `module.action` codes to `PERMISSIONS` first).
3. Create an Alembic migration that seeds the new role + its `role_permission`
   rows (follow `0007`; you can call a scoped `seed_rbac`-style insert or insert
   the specific rows). Run `alembic upgrade head`.
4. Add the role to `ASSIGNABLE_ROLES` in `sims-frontend/src/lib/roles-api.ts`
   (name, label, `national` flag) so the admin UI can assign it.
5. Add a row to the matrix table above.

## How to add a new permission to an existing route

1. Add the code to `PERMISSIONS` in `role_enum.py` and grant it to the relevant
   roles in `ROLE_PERMISSIONS`; seed via migration.
2. Reference it in the route's `require_permission(...)`.
3. Add a `<Can permission="...">` around the corresponding UI control.

---

## 8. Tests

Backend: `app/tests/` (run `pytest`). 22 cases covering the effective-permission
resolver (expiry, scope, national, missing user, the VIEWER@NULL default),
route-level deny/allow per group, per-row centre isolation, and the webhook +
role-assignment flows.

See also [`authorization-smoke-checklist-202606.md`](authorization-smoke-checklist-202606.md)
for the manual per-role verification procedure.
