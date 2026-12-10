import json
import logging
import threading
import time
import uuid
from typing import Any, Dict, Optional

import redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.redis_client import get_redis_client

logger = logging.getLogger("xlytics.services.cache")


class CacheMetrics:
    """Thread-safe in-process observability counters for Redis cache and rate limiting."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.write_failures = 0
        self.connection_errors = 0
        self.rate_limit_rejections = 0
        self._read_latency_total_ms = 0.0
        self._read_count = 0
        self._write_latency_total_ms = 0.0
        self._write_count = 0

    def record_hit(self, latency_ms: float) -> None:
        with self._lock:
            self.hits += 1
            self._read_latency_total_ms += latency_ms
            self._read_count += 1

    def record_miss(self, latency_ms: float = 0.0) -> None:
        with self._lock:
            self.misses += 1
            if latency_ms > 0:
                self._read_latency_total_ms += latency_ms
                self._read_count += 1

    def record_write(self, latency_ms: float, success: bool) -> None:
        with self._lock:
            if success:
                self._write_latency_total_ms += latency_ms
                self._write_count += 1
            else:
                self.write_failures += 1

    def record_connection_error(self) -> None:
        with self._lock:
            self.connection_errors += 1

    def record_rate_limit_rejection(self) -> None:
        with self._lock:
            self.rate_limit_rejections += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            total = self.hits + self.misses
            hit_ratio = round(self.hits / total, 4) if total > 0 else 0.0
            avg_read = (
                round(self._read_latency_total_ms / self._read_count, 3)
                if self._read_count > 0
                else 0.0
            )
            avg_write = (
                round(self._write_latency_total_ms / self._write_count, 3)
                if self._write_count > 0
                else 0.0
            )
            return {
                "cache_hits": self.hits,
                "cache_misses": self.misses,
                "cache_hit_ratio": hit_ratio,
                "cache_write_failures": self.write_failures,
                "redis_connection_errors": self.connection_errors,
                "avg_read_latency_ms": avg_read,
                "avg_write_latency_ms": avg_write,
                "rate_limit_rejections": self.rate_limit_rejections,
            }

    def reset(self) -> None:
        with self._lock:
            self.hits = 0
            self.misses = 0
            self.write_failures = 0
            self.connection_errors = 0
            self.rate_limit_rejections = 0
            self._read_latency_total_ms = 0.0
            self._read_count = 0
            self._write_latency_total_ms = 0.0
            self._write_count = 0


cache_metrics = CacheMetrics()


class CacheService:
    """Modular Redis caching service with user-isolated namespacing and fail-open behavior."""

    def __init__(
        self,
        settings: Settings,
        client: Optional[redis.Redis] = None,
        metrics: CacheMetrics = cache_metrics,
    ):
        self.settings = settings
        self._client = client
        self.metrics = metrics

    @property
    def client(self) -> Optional[redis.Redis]:
        if self._client is not None:
            return self._client
        return get_redis_client(self.settings)

    @staticmethod
    def dataset_namespace(
        dataset_id: uuid.UUID, owner_id: Optional[uuid.UUID], is_demo: bool
    ) -> str:
        """Build an ownership-safe key prefix separating private users and public demos."""
        if is_demo and owner_id is None:
            return f"xlytics:analytics:public_demo:dataset:{dataset_id}"
        if owner_id is None:
            return f"xlytics:analytics:anonymous_restricted:dataset:{dataset_id}"
        return f"xlytics:analytics:user:{owner_id}:dataset:{dataset_id}"

    @classmethod
    def analytics_key(
        cls,
        dataset_id: uuid.UUID,
        owner_id: Optional[uuid.UUID],
        is_demo: bool,
        operation: str,
    ) -> str:
        prefix = cls.dataset_namespace(dataset_id, owner_id, is_demo)
        return f"{prefix}:{operation}"

    def get(self, key: str) -> Optional[Any]:
        client = self.client
        if client is None:
            self.metrics.record_miss()
            return None

        start = time.perf_counter()
        try:
            raw = client.get(key)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            if raw is None:
                self.metrics.record_miss(elapsed_ms)
                return None
            value = json.loads(raw)
            self.metrics.record_hit(elapsed_ms)
            return value
        except (RedisError, OSError) as exc:
            self.metrics.record_connection_error()
            self.metrics.record_miss()
            logger.warning("Redis cache get failed (failing open): %s", exc.__class__.__name__)
            return None
        except (TypeError, ValueError) as exc:
            self.metrics.record_miss()
            logger.warning("Redis cache deserialization failed: %s", exc.__class__.__name__)
            return None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> bool:
        client = self.client
        if client is None:
            return False

        ttl = ttl_seconds or self.settings.CACHE_DEFAULT_TTL_SECONDS
        start = time.perf_counter()
        try:
            serialized = json.dumps(value)
            client.set(key, serialized, ex=ttl)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self.metrics.record_write(elapsed_ms, success=True)
            return True
        except (TypeError, ValueError) as exc:
            self.metrics.record_write(0.0, success=False)
            logger.warning("Redis cache serialization failed: %s", exc.__class__.__name__)
            return False
        except (RedisError, OSError) as exc:
            self.metrics.record_connection_error()
            self.metrics.record_write(0.0, success=False)
            logger.warning("Redis cache write failed gracefully: %s", exc.__class__.__name__)
            return False

    def delete(self, key: str) -> bool:
        client = self.client
        if client is None:
            return False
        try:
            client.delete(key)
            return True
        except (RedisError, OSError) as exc:
            self.metrics.record_connection_error()
            logger.warning("Redis cache delete failed: %s", exc.__class__.__name__)
            return False

    def delete_namespace(self, prefix: str) -> int:
        """Delete all keys matching prefix using SCAN (never blocking KEYS *)."""
        client = self.client
        if client is None:
            return 0
        deleted = 0
        try:
            pattern = f"{prefix}:*"
            batch = []
            for key in client.scan_iter(match=pattern, count=100):
                batch.append(key)
                if len(batch) >= 100:
                    deleted += int(client.delete(*batch))
                    batch.clear()
            if batch:
                deleted += int(client.delete(*batch))
            return deleted
        except (RedisError, OSError) as exc:
            self.metrics.record_connection_error()
            logger.warning("Redis namespace invalidation failed: %s", exc.__class__.__name__)
            return 0

    def exists(self, key: str) -> bool:
        client = self.client
        if client is None:
            return False
        try:
            return bool(client.exists(key))
        except (RedisError, OSError) as exc:
            self.metrics.record_connection_error()
            return False
