# API Contracts

Generated OpenAPI contract artefacts live here. FastAPI request/response schemas
remain runtime authority; `scripts/verify_api_contract.py` exports the deterministic
OpenAPI JSON and TypeScript summary, then fails when committed artefacts drift.
