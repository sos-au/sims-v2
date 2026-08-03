"""FastAPI application entrypoint.

Mounts:
  /api/v1  — all authenticated feature routes (see app/api/main.py)
  /health  — unauthenticated health check
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.fixtures import assert_no_demo_dataset_in_production


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    assert_no_demo_dataset_in_production()
    yield


app = FastAPI(
    title="SIMS — Sevadar Information Management System",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)


@app.middleware("http")
async def no_store_identifier_search(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/api/v1/identifiers/search":
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    # Allow any localhost port in dev (frontend runs on 3001, may shift) so we
    # don't have to maintain an exact port allowlist locally.
    allow_origin_regex=r"http://localhost:\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(api_router)


# ---------------------------------------------------------------------------
# Health check (unauthenticated)
# ---------------------------------------------------------------------------


@app.get("/health", tags=["health"])
def health_check() -> dict:
    return {"status": "ok", "service": "sims-backend"}
