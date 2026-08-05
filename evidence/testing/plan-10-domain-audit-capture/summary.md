# Plan 10 — Domain audit capture

Date: 2026-08-05
Branch: `feature/plan10-domain-audit-capture`

## Summary

Wired Plan 10 canonical audit writer to core domain and reference mutation sites:
sangat, sevadar, attendance (sevadar + congregation), waitlist, rotation lifecycle,
seva assignment, centre create, and seva_area create/update. Seva demand was already
covered. Suburbs and other seed-only reference tables remain deferred (no write API).
Document/file protected reads remain a registry GAP for Plan 08.

## Validation

- `uv run pytest app/tests/test_audit_registry.py app/tests/test_audit_service.py app/tests/test_domain_audit_capture.py app/tests/test_attendance_day.py app/tests/test_sangat_attendance_integrity.py app/tests/test_seva_demand.py -q` — pass
- `uv run ruff check` on touched backend files — pass
- `uv run ruff format` on `sangat.py` — applied
