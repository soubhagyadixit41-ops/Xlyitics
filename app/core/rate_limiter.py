import logging
import math
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

import redis
from fastapi import Request
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import RateLimitError
from app.core.redis_client import get_redis_client
from app.services.cache_service import cache_metrics

logger = logging.getLogger("xlytics.core.rate_limiter")

# Atomic Lua sliding-window rate limiter using Redis sorted sets.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local max_requests = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now_ms - window_ms)
local count = redis.call('ZCARD', key)

if count >= max_requests then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest and #oldest >= 2 then
        retry_ms = (tonumber(oldest[2]) + window_ms) - now_ms
        if retry_ms < 1000 then
            retry_ms = 1000
        end
    end
    return {0, math.ceil(retry_ms / 1000)}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return {1, 0}
"""


def get_client_ip(request: Request, settings: Settings) -> str:
    """Extract client IP safely; only trust X-Forwarded-For when configured."""
    if settings.RATE_LIMIT_TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter for single-instance fallback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str, max_attempts: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= max_attempts:
                retry_after = max(1, math.ceil((bucket[0] + window_seconds) - now))
                cache_metrics.record_rate_limit_rejection()
                raise RateLimitError(
                    "Too many requests. Please wait and try again.",
                    retry_after=retry_after,
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class DistributedRateLimiter:
    """Redis Lua sliding-window rate limiter with automatic in-memory fallback."""

    def __init__(self) -> None:
        self._fallback = InMemoryRateLimiter()

    def check(
        self,
        key: str,
        max_attempts: int,
        window_seconds: int,
        settings: Optional[Settings] = None,
        client: Optional[redis.Redis] = None,
    ) -> None:
        redis_client = client
        if redis_client is None and settings is not None:
            redis_client = get_redis_client(settings)

        if redis_client is None:
            self._fallback.check(key, max_attempts, window_seconds)
            return

        now_ms = int(time.time() * 1000)
        window_ms = int(window_seconds * 1000)
        member = f"{now_ms}:{uuid.uuid4().hex}"
        redis_key = f"xlytics:rl:{key}"

        try:
            result = redis_client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                redis_key,
                now_ms,
                window_ms,
                max_attempts,
                member,
            )
            allowed = int(result[0]) == 1
            retry_after = int(result[1]) if len(result) > 1 else window_seconds
            if not allowed:
                cache_metrics.record_rate_limit_rejection()
                raise RateLimitError(
                    "Too many requests. Please wait and try again.",
                    retry_after=retry_after,
                )
        except RateLimitError:
            raise
        except (RedisError, OSError) as exc:
            cache_metrics.record_connection_error()
            logger.warning(
                "Redis rate limiter unavailable, falling back to in-memory limiter: %s",
                exc.__class__.__name__,
            )
            self._fallback.check(key, max_attempts, window_seconds)

    def reset(self) -> None:
        self._fallback.reset()


auth_rate_limiter = DistributedRateLimiter()
