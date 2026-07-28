# SIMS frontend

Next.js web client for SIMS v2. The backend lives in [`../backend`](../backend).
Repository-wide architecture, delivery and release guidance lives in
[`../../README.md`](../../README.md) and [`../../docs/`](../../docs/).

## Local development

Run the supported local stack from repository root:

```bash
docker compose up --build
```

Open <http://localhost:3000>. The backend API runs at <http://localhost:8000> and
health endpoint is <http://localhost:8000/health>.

For frontend-only work, from `apps/frontend`:

```bash
npm ci
npm run dev
```

Set `NEXT_PUBLIC_API_URL` when the API is not at default local URL. Example file is
[`.env.local.example`](.env.local.example); do not commit local secrets.

## Quality checks

Run from `apps/frontend`:

```bash
npm run format
npm run lint
npm run typecheck
npm test
npm run build
```

`npm run format` checks Prettier formatting. `npm test` runs the Vitest suite.
Frontend changes affecting authenticated or centre-scoped workflows also need the
backend/runtime checks described in the active execution plan for the feature.

## Application structure

- `src/app/`: Next.js routes and page layouts.
- `src/components/`: shared UI components.
- `src/lib/`: API clients, types and shared utilities.
- `public/`: static assets.

The frontend is not the source of truth for operational data. API responses and server-side
persistence remain authoritative.
