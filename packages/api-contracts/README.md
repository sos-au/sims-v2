# API Contracts

Generated OpenAPI contract artefacts live here. FastAPI request/response schemas
remain runtime authority. `scripts/verify_api_contract.py` exports deterministic
OpenAPI JSON; the pinned frontend `openapi-typescript` generator exports complete
TypeScript `paths`, `operations` and `components` types. Backend and frontend CI
check each generated artefact for drift.
