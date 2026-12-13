"""Redis fixed-window rate limits."""

from fastapi import Request

from app.core.errors import Problem
from app.core.redis import get_redis


async def hit(key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Counts one hit. Returns (allowed, retry_after_seconds)."""
    full = f"rl:{key}"
    # One MULTI/EXEC: the window is set in the same transaction as the first INCR (EXPIRE NX), so a dropped
    # connection can never leave a counter without TTL (which would lock an IP or account forever).
    pipe = get_redis().pipeline(transaction=True)
    pipe.incr(full)
    pipe.expire(full, window_seconds, nx=True)
    pipe.ttl(full)
    count, _, ttl = await pipe.execute()
    return int(count) <= limit, max(int(ttl), 1)


async def peek(key: str) -> int:
    value = await get_redis().get(f"rl:{key}")
    return int(value or 0)


async def reset(key: str) -> None:
    await get_redis().delete(f"rl:{key}")


async def enforce(key: str, limit: int, window_seconds: int) -> None:
    allowed, retry = await hit(key, limit, window_seconds)
    if not allowed:
        raise Problem(429, "rate_limited", headers={"Retry-After": str(retry)})


def client_ip(request: Request) -> str:
    # nginx resolves the real client IP (Cloudflare / Caddy aware) and uvicorn applies X-Forwarded-For.
    return request.client.host if request.client else "0.0.0.0"  # noqa: S104 - placeholder address, not a bind
