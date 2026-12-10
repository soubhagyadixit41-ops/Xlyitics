from fastapi import APIRouter, Depends

from app.api.deps import get_llm_service
from app.core.config import Settings, get_settings
from app.core.redis_client import check_redis_connection
from app.db.session import check_db_connection
from app.schemas.common import HealthResponse, MetricsResponse
from app.services.cache_service import cache_metrics
from app.services.llm_service import LLMService

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check(
    settings: Settings = Depends(get_settings),
    llm_service: LLMService = Depends(get_llm_service),
) -> HealthResponse:
    """Service health check endpoint reporting DB and Redis status independently."""
    try:
        provider = llm_service.get_active_provider_name()
    except Exception:
        provider = "unavailable"

    if not settings.sqlalchemy_database_url:
        db_status = "unconfigured"
    elif check_db_connection(settings):
        db_status = "connected"
    else:
        db_status = "unavailable"

    redis_status = check_redis_connection(settings)

    return HealthResponse(
        status="ok",
        provider=provider,
        database=db_status,
        redis=redis_status,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
    )


@router.get("/api/metrics", response_model=MetricsResponse)
async def get_metrics() -> MetricsResponse:
    """Return safe, non-sensitive cache and rate-limiter observability metrics."""
    return MetricsResponse(**cache_metrics.snapshot())
