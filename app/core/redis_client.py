"""
Redis Client — shared async Redis connections for:
  1. Token blacklist  (DB 1) — invalidated JWT jti values
  2. Rate-limit store (DB 2) — SlowAPI counters (configured via REDIS_RATE_LIMIT_URL)

The module exposes a single `get_redis_blacklist()` coroutine that returns an
async Redis client.  Connection is lazy — created on first call, then reused
for the lifetime of the process.

Usage:
    from app.core.redis_client import blacklist_token, is_token_blacklisted
"""
from __future__ import annotations

import logging
from redis.asyncio import Redis, ConnectionPool

from app.core.config import settings

logger = logging.getLogger(__name__)

# ── Connection pools (created once at import-time) ────────────────────────────

_blacklist_pool: ConnectionPool | None = None


def _get_blacklist_pool() -> ConnectionPool:
    global _blacklist_pool
    if _blacklist_pool is None:
        _blacklist_pool = ConnectionPool.from_url(
            settings.REDIS_BLACKLIST_URL,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
        )
    return _blacklist_pool


def get_blacklist_redis() -> Redis:
    """Return an async Redis client connected to the token-blacklist DB."""
    return Redis(connection_pool=_get_blacklist_pool())


# ── Public helpers ────────────────────────────────────────────────────────────

async def blacklist_token(jti: str, ttl_seconds: int) -> None:
    """
    Add a token's jti to the blacklist with a TTL equal to the token's remaining
    lifetime.  After expiry the key auto-deletes — the blacklist never grows
    unbounded.

    Args:
        jti:         Unique token identifier (UUID stored in the `jti` JWT claim).
        ttl_seconds: How many seconds until the key expires (= token expiry time).
    """
    if ttl_seconds <= 0:
        return  # Token already expired — no need to blacklist
    redis = get_blacklist_redis()
    await redis.setex(f"blacklist:{jti}", ttl_seconds, "1")
    logger.debug(f"Token {jti} blacklisted for {ttl_seconds}s")


async def is_token_blacklisted(jti: str) -> bool:
    """Return True if the token jti is on the blacklist."""
    redis = get_blacklist_redis()
    result = await redis.exists(f"blacklist:{jti}")
    return bool(result)


async def close_redis_connections() -> None:
    """Gracefully close all Redis connection pools (call on app shutdown)."""
    global _blacklist_pool
    if _blacklist_pool:
        await _blacklist_pool.aclose()
        _blacklist_pool = None
    logger.info("Redis connections closed.")
