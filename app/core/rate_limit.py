"""
Per-endpoint rate limiting using SlowAPI.

In production: backed by Redis (REDIS_RATE_LIMIT_URL) for distributed counters.
In test/development: uses in-memory storage to avoid Redis connection at import time.

Usage in route files:
    from app.core.rate_limit import limiter, RateLimits
    from fastapi import Request

    @router.post("/login")
    @limiter.limit(RateLimits.LOGIN)
    async def login(request: Request, ...):
        ...
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings


def _get_key(request) -> str:
    return get_remote_address(request)


def _make_limiter() -> Limiter:
    """
    Create the SlowAPI limiter.
    Uses Redis in production, in-memory in test/development.
    This avoids a blocking Redis connection at import/module-load time during tests.
    """
    if settings.ENVIRONMENT == "production":
        # Redis-backed — shared counters across all replicas
        return Limiter(
            key_func=_get_key,
            storage_uri=settings.REDIS_RATE_LIMIT_URL,
            default_limits=[settings.RATE_LIMIT_DEFAULT],
        )
    else:
        # In-memory — no Redis connection needed (dev + test)
        return Limiter(
            key_func=_get_key,
            default_limits=[settings.RATE_LIMIT_DEFAULT],
        )


limiter = _make_limiter()


class RateLimits:
    """Centralised rate-limit strings.  Format: '{count}/{unit}'"""
    LOGIN           = settings.RATE_LIMIT_LOGIN
    REGISTER        = settings.RATE_LIMIT_REGISTER
    FORGOT_PASSWORD = settings.RATE_LIMIT_FORGOT_PASSWORD
    EXPORT          = settings.RATE_LIMIT_EXPORT
    WEBHOOK         = settings.RATE_LIMIT_WEBHOOK
    DEFAULT         = settings.RATE_LIMIT_DEFAULT
