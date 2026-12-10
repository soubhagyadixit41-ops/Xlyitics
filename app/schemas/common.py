from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    provider: str
    database: str
    redis: str
    version: str
    environment: str


class MetricsResponse(BaseModel):
    cache_hits: int
    cache_misses: int
    cache_hit_ratio: float
    cache_write_failures: int
    redis_connection_errors: int
    avg_read_latency_ms: float
    avg_write_latency_ms: float
    rate_limit_rejections: int
