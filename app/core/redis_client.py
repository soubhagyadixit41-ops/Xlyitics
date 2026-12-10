import logging
from typing import Dict, Optional

import redis
from redis.exceptions import RedisError

from app.core.config import Settings

logger = logging.getLogger("xlytics.core.redis")

_CLIENT_CACHE: Dict[str, redis.Redis] = {}


def get_redis_client(settings: Settings) -> Optional[redis.Redis]:
    """Return a pooled Redis client if REDIS_URL is configured, else None."""
    redis_url = (settings.REDIS_URL or "").strip()
    if not redis_url:
        return None

    cached = _CLIENT_CACHE.get(redis_url)
    if cached is not None:
        return cached

    try:
        pool_kwargs = {
            "max_connections": settings.REDIS_MAX_CONNECTIONS,
            "socket_timeout": settings.REDIS_SOCKET_TIMEOUT,
            "socket_connect_timeout": settings.REDIS_CONNECT_TIMEOUT,
            "decode_responses": True,
            "health_check_interval": 30,
        }
        if redis_url.startswith("rediss://"):
            pool_kwargs["ssl_cert_reqs"] = "required"
            pool_kwargs["ssl_check_hostname"] = True

        pool = redis.ConnectionPool.from_url(redis_url, **pool_kwargs)
        client = redis.Redis(connection_pool=pool)
        _CLIENT_CACHE[redis_url] = client
        return client
    except Exception as exc:
        logger.warning("Failed to initialize Redis client pool: %s", exc.__class__.__name__)
        return None


def check_redis_connection(settings: Settings) -> str:
    """Return 'unconfigured', 'connected', or 'unavailable' without exposing secrets."""
    redis_url = (settings.REDIS_URL or "").strip()
    if not redis_url:
        return "unconfigured"

    client = get_redis_client(settings)
    if client is None:
        return "unavailable"

    try:
        if client.ping():
            return "connected"
        return "unavailable"
    except RedisError as exc:
        logger.warning("Redis health check failed: %s", exc.__class__.__name__)
        return "unavailable"
    except Exception as exc:
        logger.warning("Redis health check error: %s", exc.__class__.__name__)
        return "unavailable"


def close_redis_clients() -> None:
    """Close all cached Redis clients and connection pools on shutdown."""
    for client in list(_CLIENT_CACHE.values()):
        try:
            client.close()
            client.connection_pool.disconnect()
        except Exception:
            pass
    _CLIENT_CACHE.clear()
