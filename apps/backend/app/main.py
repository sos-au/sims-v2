"""FastAPI application entrypoint.

Mounts:
  /api/v1  — all authenticated feature routes (see app/api/main.py)
  /health  — unauthenticated health check
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import SessionDep
from app.api.main import api_router
from app.core.config import settings
from app.core.database import engine
from app.core.paths import FROZEN
from app.core.request_log import RequestLogMiddleware
from app.fixtures import assert_no_demo_dataset_in_production
from app.services.auth import seed_rbac
from app.services.identifiers import DatabaseCentreNotConfigured

health_logger = logging.getLogger("sims.health")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        assert_no_demo_dataset_in_production()
        with engine.connect() as conn:
            seed_rbac(conn)
            conn.commit()
        yield
    finally:
        engine.dispose()


app = FastAPI(
    title="SIMS — Sevadar Information Management System",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)


@app.exception_handler(DatabaseCentreNotConfigured)
async def database_centre_not_configured(
    _request: Request, exc: DatabaseCentreNotConfigured
) -> JSONResponse:
    """Report an unconfigured owning centre as a server state, not a crash.

    Migration 0130 creates ``database_centre`` empty and nothing backfills it,
    so any deployment upgraded through it reaches this state. The request is
    well formed and retrying it cannot help, so the caller needs the reason and
    the operator needs the remedy rather than a stack trace.
    """
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": (
                "This database has no owning centre configured, so identifiers "
                "cannot be allocated. An administrator must set it with "
                "'python -m app.cli backfill-identifiers --database-centre <CODE>'. "
                f"({exc})"
            )
        },
    )


MAX_SEVADAR_JSON_BYTES = 5 * 1024 * 1024


async def _read_bounded_body(request: Request) -> bytes | None:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SEVADAR_JSON_BYTES:
            return None
        body.extend(chunk)
    return bytes(body)


@app.middleware("http")
async def bound_sevadar_json(request: Request, call_next):
    path = request.url.path
    if (
        request.method in {"POST", "PATCH"}
        and path.startswith("/api/v1/sevadars")
        and "/photo" not in path
        and "/documents" not in path
    ):
        try:
            content_length = int(request.headers.get("content-length", "0"))
        except ValueError:
            content_length = 0
        if content_length > MAX_SEVADAR_JSON_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": "Sevadar request body is too large."},
            )
        body = await _read_bounded_body(request)
        if body is None:
            return JSONResponse(
                status_code=413,
                content={"detail": "Sevadar request body is too large."},
            )
        request._body = body
    return await call_next(request)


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
    allow_origin_regex=(
        r"http://localhost:\d+"
        if not FROZEN and settings.APP_ENV in {"development", "test"}
        else None
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Id-Card-Batch-Id",
        "X-Id-Card-Batch-Number",
        "X-Id-Card-Output-Checksum",
        "X-Id-Card-Item-Count",
        "X-Id-Card-Skipped-Missing-Photo",
        "X-Id-Card-Placeholder-Count",
        "X-Id-Card-Package-Password",
        "X-Has-Next",
        "X-Next-Offset",
    ],
)

# Added last, so it is the outermost user middleware and times the whole request.
app.add_middleware(RequestLogMiddleware)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(api_router)


# ---------------------------------------------------------------------------
# Health check (unauthenticated)
# ---------------------------------------------------------------------------


@app.get("/health", tags=["health"])
def health_check(db: SessionDep) -> dict:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        health_logger.warning("Database check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ok", "service": "sims-backend"}
