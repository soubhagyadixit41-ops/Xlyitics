import logging
import uuid
from typing import Optional

from app.core.config import Settings
from app.db.models.dataset import Dataset
from app.db.session import get_session_factory
from app.services.analytics_service import AnalyticsService
from app.services.cache_service import CacheService
from app.services.llm_service import LLMService

logger = logging.getLogger("xlytics.jobs.tasks")


def run_dataset_profile_job(
    dataset_id: str,
    user_id: Optional[str],
    settings: Settings,
) -> None:
    """Compute and persist full dataset profile (summary, quality, charts, insights, LLM context)."""
    dataset_uuid = uuid.UUID(dataset_id)
    session_factory = get_session_factory(settings)
    cache_service = CacheService(settings)
    analytics_service = AnalyticsService(cache_service=cache_service)
    llm_service = LLMService(settings)

    with session_factory() as db:
        dataset = db.get(Dataset, dataset_uuid)
        if dataset is None:
            raise ValueError("Dataset record not found.")

        if user_id and dataset.owner_id is not None and str(dataset.owner_id) != user_id:
            raise PermissionError("Dataset ownership mismatch.")

        analytics_service.invalidate_dataset_cache(dataset)
        analytics_service.get_summary(db, dataset, force_recalculate=True)
        analytics_service.get_quality(db, dataset, force_recalculate=True)
        analytics_service.get_charts(db, dataset, force_recalculate=True)
        analytics_service.get_insights(db, dataset, force_recalculate=True)
        llm_service.get_or_build_dataset_context(db, dataset)

    logger.info("Completed dataset profile task: dataset_id=%s", dataset_id)
