"""
CRM SaaS Backend — FastAPI application factory.

Rate limiting, CORS, error handlers, Sentry, OpenTelemetry, TaskIQ.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
import sentry_sdk
import logging

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.core.config import settings
from app.core.rate_limit import limiter       # ← ONE shared limiter instance
from app.api.v1 import api_router
from app.tasks.broker import broker
from app.core.exceptions import (
    http_exception_handler,
    validation_exception_handler,
    general_exception_handler,
    response_validation_exception_handler,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        traces_sample_rate=1.0,
        environment=settings.ENVIRONMENT,
    )


    def _validate_production_settings() -> None:
        """Fail-fast checks to prevent starting with insecure defaults in production."""
        if settings.ENVIRONMENT != "production":
            return

        problems: list[str] = []

        # SECRET_KEY must be long, not the dev placeholder, and not contain obvious words
        sk = (settings.SECRET_KEY or "").strip()
        if not sk or len(sk) < 32 or any(x in sk.lower() for x in ("change", "dev", "test", "secret")):
            problems.append("Insecure or missing SECRET_KEY. Provide a 32+ char random value via env in production.")

        # Disallow open CORS in production
        cors = settings.BACKEND_CORS_ORIGINS
        if isinstance(cors, list) and ("*" in cors):
            problems.append("BACKEND_CORS_ORIGINS must not allow wildcard '*' in production.")

        # MinIO credentials must be set and not default
        if settings.MINIO_ACCESS_KEY in (None, "", "minioadmin") or settings.MINIO_SECRET_KEY in (None, "", "minioadmin"):
            problems.append("MINIO credentials are missing or using defaults (minioadmin). Set secure values in production.")

        # Require MinIO secure flag in production
        if not settings.MINIO_SECURE:
            problems.append("MINIO_SECURE must be true in production (use TLS).")

        # Postgres password must not be the dev default
        if settings.POSTGRES_PASSWORD in (None, "", "crm_password"):
            problems.append("POSTGRES_PASSWORD must be set to a secure value in production.")

        if problems:
            for p in problems:
                logger.error("SECURITY CHECK FAILED: %s", p)
            raise RuntimeError("Invalid production configuration. See logs for details.")


    # Validate early — will raise in production if critical envs are insecure
    try:
        _validate_production_settings()
    except Exception:
        # Ensure startup fails loudly
        raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.tasks.broker_middleware import register_middleware
    register_middleware(broker)
    await broker.startup()
    logger.info("[TASKIQ] Broker started.")
    yield
    await broker.shutdown()
    logger.info("[TASKIQ] Broker shut down.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=(
        "## CRM SaaS Backend API\n\n"
        "Production-grade multi-tenant CRM — 21 modules.\n\n"
        "**Auth:** `POST /api/v1/auth/login` → Bearer token → Authorize."
    ),
    version="4.0.0",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
    redirect_slashes=False,
)

# ── Rate limiting (uses shared limiter from app.core.rate_limit) ──────────────
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Exception handlers ────────────────────────────────────────────────────────
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, general_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
from fastapi.exceptions import ResponseValidationError
app.add_exception_handler(ResponseValidationError, response_validation_exception_handler)

# ── CORS ──────────────────────────────────────────────────────────────────────
cors_origins = settings.BACKEND_CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz", tags=["Health"])
async def liveness():
    return {"status": "ok"}


app.include_router(api_router, prefix=settings.API_V1_STR)
