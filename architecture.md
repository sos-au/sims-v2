# SIMS Transformation: High-Level Architecture

> Radha Soami Satsang Beas, Australia | Version 1.0 | May 2026

---

## Table of Contents

1. [Overview](#1-overview)
2. [Technology Stack](#2-technology-stack)
3. [High-Level Architecture](#3-high-level-architecture)
4. [Security](#4-security)
5. [Multi-Centre Data Model](#5-multi-centre-data-model)
6. [Deployment and Infrastructure](#6-deployment-and-infrastructure)
7. [Migration from Legacy SIMS](#7-migration-from-legacy-sims)
8. [Key Design Principles](#8-key-design-principles)

---

## 1. Overview

SIMS (Seva Information Management System) is being modernised from a Django monolith into a cloud-native, API-first platform. The new architecture prioritises security, multi-centre data isolation, and long-term operational flexibility - including the ability to run entirely on private infrastructure if cloud hosting is unavailable or unsuitable.

The transformation replaces a Python/Django backend and SQLite database with a modern, scalable stack built on FastAPI, MySQL, React/Next.js, and Clerk-based identity management, fronted by Cloudflare for edge security and performance.

---

## 2. Technology Stack

### 2.1 Frontend

- **Framework:** React with Next.js (App Router)
- Server-side rendering (SSR) for fast initial load and SEO
- Static site generation (SSG) for public-facing pages
- Deployed as a static/serverless build on Azure Static Web Apps
- TypeScript throughout for type safety and maintainability

### 2.2 Backend

- **Framework:** FastAPI (Python 3.11+)
- Async-first, high-performance REST API
- OpenAPI/Swagger documentation auto-generated and always current
- Hosted on Azure App Service as a Docker container
- SQLModel / SQLAlchemy ORM for database access

### 2.3 Database

- **Primary:** MySQL 8.x (Azure Database for MySQL - Flexible Server)
- Schema and query design kept ANSI-compatible with PostgreSQL to allow a future engine swap with minimal rework
- Migrations managed via Alembic - version-controlled, reviewable, and reversible
- Azure-managed automated backups with point-in-time restore

### 2.4 Authentication & Identity

- **Provider:** Clerk (SSO via `sims.org.au`)
- Clerk handles sign-in, multi-factor authentication, session management, and user directory
- JWT tokens issued by Clerk are cryptographically verified on every FastAPI request
- Supports social logins and future identity federation (e.g. Google Workspace per centre) without code changes
- Scoped to `sims.org.au` - external identities (e.g. national volunteers, auditors) can be granted access at any time without architectural changes

### 2.5 CDN & Edge Security

- **Cloudflare** sits in front of all traffic - both frontend and backend
- DDoS protection, Web Application Firewall (WAF), and bot mitigation at the edge
- SSL/TLS termination and certificate lifecycle management via Cloudflare
- Rate limiting and geo-blocking configurable without code deploys
- Cloudflare Zero Trust available for admin-only routes or secure access without a VPN

---

## 3. High-Level Architecture

```
┌──────────────────────────────────────────────────────────┐
│                     User Browser                          │
└──────────────────────────┬───────────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────────┐
│           Cloudflare  (WAF · DDoS · CDN · SSL)            │
└──────────────────────────┬───────────────────────────────┘
                           │
                           ▼
┌──────────────────────────────────────────────────────────┐
│                  Next.js Frontend                         │
│               Azure Static Web Apps                       │
└──────────┬────────────────────────────────────┬──────────┘
           │                                    │
           │  API calls (HTTPS + JWT)           │ sign-in UI
           │  via Cloudflare                    │ session + JWT issuance
           ▼                                    ▼
┌─────────────────────────┐       ┌─────────────────────────┐
│    FastAPI Backend       │       │         Clerk            │
│  Azure App Service       │──────►│   Identity & SSO         │
│      (Docker)            │       │     sims.org.au          │
└──────────┬───────────────┘       └─────────────────────────┘
           │         JWT verification
           │
           └──► MySQL Database  (Azure Database for MySQL)
```

All traffic flows through Cloudflare. The frontend and backend are independently deployable. The database has no public endpoint - only the App Service VNet can reach it.

| Layer | Component | Technology |
|---|---|---|
| Edge | CDN, WAF, DDoS, SSL | Cloudflare |
| Frontend | Web application | React + Next.js (Azure Static Web Apps) |
| Backend | REST API | FastAPI / Python (Azure App Service - Docker) |
| Identity | SSO, MFA, JWT issuance | Clerk (sims.org.au) |
| Database | Persistent store | MySQL 8.x (Azure Database for MySQL) |
| Secrets | Credential management | Azure Key Vault |
| Observability | Logs, traces, metrics | Azure Monitor + Application Insights |
| CI/CD | Build & deploy pipeline | GitHub Actions + Azure Container Registry |

---

## 4. Security

### 4.1 Authentication

All requests to the backend must carry a valid Clerk-issued JWT. The FastAPI dependency layer verifies the token signature, expiry, and organisation claim on every endpoint before any handler logic runs. No server-side session cookies - the architecture is stateless and token-based throughout.

### 4.2 Role-Based Access Control (RBAC)

Access is enforced at three independent levels. All three must pass for a request to succeed.

| Level | What it controls | Example |
|---|---|---|
| **Route-level** | Which roles may call a given API endpoint | Only National Admin or Centre Admin may access `/admin/users` |
| **Resource-level** | Which rows a user's query may return | A Melbourne coordinator's query is automatically filtered to Melbourne records only |
| **Field-level** | Which fields are included in a response | Emergency contacts and health notes are stripped unless the caller has the `sensitive-fields` permission |

Permissions are stored in the database and evaluated at request time - no hard-coded role lists in source code. New roles or field-level rules are added via configuration without a redeployment.

The platform ships with a set of default roles (National Admin, National Viewer, Centre Admin, Coordinator, Viewer) that cover common access patterns out of the box. These are described in detail in Section 5.

> **Implementation reference.** The Phase 2 authorization build — the seeded role/permission matrix, the per-route permission gates, centre-level row isolation, Clerk-webhook provisioning, and the role-assignment admin UI — is documented in **[authorization.md](authorization.md)**, with a manual verification procedure in **[authorization-smoke-checklist.md](authorization-smoke-checklist.md)**. Route-level and resource-level (per-centre) enforcement are live today; field-level masking and admin-UI custom-role creation remain future work.

#### Custom Roles

Administrators can create fully custom roles directly from the admin interface without any code changes or redeployment. When creating a custom role, an administrator selects:

- **Which modules are accessible** - for example, attendance only, or seva management and reporting but not user administration
- **What level of access applies** - read-only, read/write, or full control including delete
- **Which fields are visible** - sensitive fields such as emergency contacts, health notes, and ID card details can be hidden on a per-role basis
- **Which centres the role applies to** - a custom role can be scoped to a single centre, a subset of centres, or granted national access

Once created, a custom role can be assigned to any number of users and updated at any time. Changes take effect immediately without requiring users to log out. This makes it straightforward to model access needs that fall outside the default roles - for example, a read-only auditor scoped to a single centre, a reporting-only role for an external volunteer, or a temporary role granted for a specific event and revoked afterwards.

### 4.3 Network Security

- Cloudflare WAF blocks OWASP Top 10 attack vectors (SQL injection, XSS, CSRF, etc.) at the edge before traffic reaches the origin
- Azure App Service runs inside a Virtual Network (VNet); the MySQL database has no public IP
- All secrets (database credentials, Clerk API keys, etc.) are stored in Azure Key Vault and injected as environment variables at runtime - never committed to source control
- HTTPS enforced end-to-end; HTTP is redirected to HTTPS at the Cloudflare edge
- Clerk enforces MFA and session expiry policies centrally

### 4.4 Audit Trail

Every create, update, and delete operation is stamped with the acting user ID and a UTC timestamp. A separate audit log table captures before/after field values for sensitive changes. The audit log is append-only and cannot be modified by application code.

---

## 5. Multi-Centre Data Model

SIMS serves multiple centres across Australia - Sydney, Melbourne, Perth, Adelaide, and others. The platform natively supports both centre-scoped operations and consolidated national views.

- Every record is tagged with a `centre_id` at the time of creation
- A user's Clerk token carries their centre membership and role assignments for each centre
- **Centre-scoped users** (e.g. a Melbourne coordinator) can only read and write records belonging to their own centre(s)
- **National-level roles** (e.g. National Admin, National Viewer) can query across all centres and access consolidated reports
- Multi-centre membership is supported - a single user can hold roles in more than one centre simultaneously
- Centre permissions compose cleanly: granting national-viewer access does not override or diminish centre-admin write permissions
- New centres can be added via the admin interface with no code changes

The following roles are available by default. Administrators can create additional custom roles as needed.

| Default Role | Scope | Typical user |
|---|---|---|
| National Admin | Full read/write across all centres | National coordinator |
| National Viewer | Read-only across all centres | Auditor, national report reviewer |
| Centre Admin | Full read/write within their centre(s) | Sydney centre manager |
| Coordinator | Read/write for seva and attendance in their centre | Team leader |
| Viewer | Read-only within their centre | Volunteer helper with reporting access |

---

## 6. Deployment and Infrastructure

### 6.1 Cloud (Primary)

| Component | Azure Service |
|---|---|
| Backend API | App Service (Docker container) |
| Frontend | Static Web Apps |
| Database | Azure Database for MySQL - Flexible Server |
| Secrets | Azure Key Vault |
| Container registry | Azure Container Registry (ACR) |
| Monitoring & tracing | Azure Monitor + Application Insights |
| Networking | Virtual Network (VNet) + Private Endpoints |

CI/CD is handled via GitHub Actions: a push to the `main` branch triggers a build, runs the test suite, publishes a container image to ACR, and deploys to App Service automatically. Rollback is a single click in the Azure portal.

### 6.2 On-Premises Fallback

The entire stack is containerised using Docker and orchestrated with Docker Compose. If cloud hosting becomes unavailable, unsuitable, or the organisation chooses to retain full data sovereignty, SIMS can be stood up on organisation-owned servers with no code changes. A single `docker-compose up` command brings up the API, frontend, database, and a local reverse proxy. This gives the organisation full control over data residency and eliminates any hard dependency on a third-party cloud provider.

---

## 7. Migration from Legacy SIMS

The current system is a Django 4.2 monolith backed by SQLite. The transformation is phased so that the legacy system remains live in parallel - no hard cutover until each module is independently validated. The first phase focuses entirely on replacing existing functionality like-for-like before any new capabilities are introduced.

### Phase 1: Replace Existing Functionality

The goal of Phase 1 is to rebuild everything the current SIMS already does on the new stack - same features, better foundation. No new modules are introduced in this phase. The legacy system stays live throughout and is only decommissioned once each area has been validated by users.

This phase covers:

- **Sevadar management** - profiles, skills, certificates, ID cards, documents, and availability
- **Seva assignments** - allocating sevadars to events and seva areas, managing roles and status
- **Attendance** - check-in and check-out via QR code or manual entry
- **Sangat and members** - person and family records, addresses, membership
- **Configuration** - centres, codes and lookup values, user accounts and role assignments
- **Allocation** - demand planning per event and seva area
- **Reports** - attendance, seva, and allocation reports with CSV and PDF export

At the end of Phase 1, the new platform is functionally equivalent to the current system and the legacy Django application is retired.

### Phase 2: Reporting and Analytics

Phase 2 introduces a dedicated reporting and analytics layer that goes beyond the basic tabular exports available today. This includes dashboards for centre coordinators and national administrators, trend analysis across events and seva areas, attendance patterns over time, and the ability to build and save custom reports. Data is surfaced in real time from the operational database with no manual export steps.

### Phase 3: Tour Module

Phase 3 adds a new Tour Module to manage the full lifecycle of national and regional tours. This is net-new functionality not present in the current system. Key capabilities include:

- **Expression of Interest (EOI)** - sevadars can submit an EOI to volunteer for a tour, with configurable questions and eligibility checks
- **Seva assignment** - coordinators review EOIs and assign sevadars to specific seva roles for the tour, with visibility across all participating centres
- **Sevadar prashad management** - tracking and managing prashad distribution to sevadars during a tour, including allocation quantities and distribution status

### Phase 4: Rotation Module

Phase 4 introduces a Rotation Module to support the annual process of rotating sevadars within a centre. This is a centre-level process, managed by centre administrators rather than national administrators. The module handles the full cycle from generating rotation proposals based on current seva assignments and sevadar availability, through review and approval, to final confirmation and updating sevadar records. Each centre runs its own rotation independently on its own schedule.

For centres that maintain a waitlist, the rotation process also incorporates waitlist management - identifying sevadars on the waitlist who are available and eligible, and bringing them into active seva assignments as part of the rotation. This ensures that waitlisted sevadars are considered alongside existing sevadars when positions are reviewed, and that the waitlist is kept current as rotations are confirmed.

---

## 8. Key Design Principles

- **API-first:** All business logic lives in FastAPI. The Next.js frontend is a consumer like any other - no logic baked into the UI layer.
- **Centre isolation by default:** Data scoping is enforced in the data access layer, not just the UI, so it cannot be bypassed by a crafted API call.
- **Stateless backend:** No server-side sessions. The backend scales horizontally without coordination.
- **Database portability:** MySQL now, PostgreSQL later - ORM abstractions and ANSI-compatible SQL ensure a low-friction future migration.
- **Observable:** Structured JSON logging and distributed tracing via Application Insights from day one.
- **Self-hostable:** Docker-first packaging means the organisation is never locked into a single cloud provider or vendor.
- **Security by default:** Every endpoint requires authentication. RBAC is enforced at route, resource, and field level. Secrets are never in source code.
