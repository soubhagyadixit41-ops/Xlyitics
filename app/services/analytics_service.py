import logging
import os
import uuid
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from analytics.charts import generate_auto_charts
from analytics.insights import generate_insights
from analytics.quality import get_data_quality
from analytics.summary import get_dataset_summary, load_dataframe
from app.core.config import get_settings
from app.core.exceptions import DatabaseOperationError
from app.db.models.dataset import Dataset
from app.db.models.dataset_profile import DatasetProfile
from app.services.cache_service import CacheService
from app.services.storage_service import StorageService

logger = logging.getLogger("xlytics.services.analytics")


class AnalyticsService:
    """Coordinates dataset profiling, quality, charting, insights, DB persistence, and Redis caching."""

    def __init__(
        self,
        cache_service: Optional[CacheService] = None,
        storage_service: Optional[StorageService] = None,
    ):
        self.cache_service = cache_service
        self.storage_service = storage_service

    def _cache_ttl(self, dataset: Dataset, operation: str) -> int:
        if self.cache_service is None:
            return 900
        if dataset.is_demo and dataset.owner_id is None:
            return self.cache_service.settings.CACHE_DEMO_TTL_SECONDS
        if operation == "charts":
            return self.cache_service.settings.CACHE_CHARTS_TTL_SECONDS
        return self.cache_service.settings.CACHE_DEFAULT_TTL_SECONDS

    def _cache_key(self, dataset: Dataset, operation: str) -> str:
        return CacheService.analytics_key(
            dataset_id=dataset.id,
            owner_id=dataset.owner_id,
            is_demo=dataset.is_demo,
            operation=operation,
        )

    def invalidate_dataset_cache(self, dataset: Dataset) -> int:
        """Explicitly invalidate all cached analytics for a dataset."""
        if self.cache_service is None:
            return 0
        prefix = CacheService.dataset_namespace(
            dataset_id=dataset.id,
            owner_id=dataset.owner_id,
            is_demo=dataset.is_demo,
        )
        return self.cache_service.delete_namespace(prefix)

    def get_or_create_profile(
        self, db: Session, dataset_id: uuid.UUID
    ) -> DatasetProfile:
        try:
            stmt = select(DatasetProfile).where(
                DatasetProfile.dataset_id == dataset_id
            )
            profile = db.execute(stmt).scalar_one_or_none()
            if profile is None:
                profile = DatasetProfile(dataset_id=dataset_id)
                db.add(profile)
                db.flush()
            return profile
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error(
                "Database error loading profile for dataset=%s: %s",
                dataset_id,
                exc.__class__.__name__,
            )
            raise DatabaseOperationError() from exc

    def _load_df_from_dataset(self, dataset: Dataset) -> pd.DataFrame:
        storage = self.storage_service or StorageService(get_settings())
        materialized, cleanup_path = storage.materialize(dataset)
        try:
            return load_dataframe(materialized)
        finally:
            storage.cleanup_materialized(cleanup_path)

    def _commit_profile(self, db: Session) -> None:
        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error committing profile: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

    def get_summary(
        self, db: Session, dataset: Dataset, force_recalculate: bool = False
    ) -> Dict[str, Any]:
        cache_key = self._cache_key(dataset, "summary")
        if not force_recalculate and self.cache_service is not None:
            cached = self.cache_service.get(cache_key)
            if cached is not None:
                return cached

        profile = self.get_or_create_profile(db, dataset.id)
        if not force_recalculate and profile.summary is not None:
            if self.cache_service is not None:
                self.cache_service.set(
                    cache_key, profile.summary, self._cache_ttl(dataset, "summary")
                )
            return profile.summary

        df = self._load_df_from_dataset(dataset)
        summary = get_dataset_summary(df)
        profile.summary = summary
        self._commit_profile(db)
        if self.cache_service is not None:
            self.cache_service.set(
                cache_key, summary, self._cache_ttl(dataset, "summary")
            )
        return summary

    def get_quality(
        self, db: Session, dataset: Dataset, force_recalculate: bool = False
    ) -> Dict[str, Any]:
        cache_key = self._cache_key(dataset, "quality")
        if not force_recalculate and self.cache_service is not None:
            cached = self.cache_service.get(cache_key)
            if cached is not None:
                return cached

        profile = self.get_or_create_profile(db, dataset.id)
        if not force_recalculate and profile.data_quality is not None:
            if self.cache_service is not None:
                self.cache_service.set(
                    cache_key, profile.data_quality, self._cache_ttl(dataset, "quality")
                )
            return profile.data_quality

        df = self._load_df_from_dataset(dataset)
        quality = get_data_quality(df)
        profile.data_quality = quality
        self._commit_profile(db)
        if self.cache_service is not None:
            self.cache_service.set(
                cache_key, quality, self._cache_ttl(dataset, "quality")
            )
        return quality

    def get_charts(
        self, db: Session, dataset: Dataset, force_recalculate: bool = False
    ) -> Dict[str, str]:
        cache_key = self._cache_key(dataset, "charts")
        if not force_recalculate and self.cache_service is not None:
            cached = self.cache_service.get(cache_key)
            if cached is not None:
                return cached

        profile = self.get_or_create_profile(db, dataset.id)
        if not force_recalculate and profile.charts is not None:
            if self.cache_service is not None:
                self.cache_service.set(
                    cache_key, profile.charts, self._cache_ttl(dataset, "charts")
                )
            return profile.charts

        df = self._load_df_from_dataset(dataset)
        charts = generate_auto_charts(df)
        profile.charts = charts
        self._commit_profile(db)
        if self.cache_service is not None:
            self.cache_service.set(
                cache_key, charts, self._cache_ttl(dataset, "charts")
            )
        return charts

    def get_insights(
        self, db: Session, dataset: Dataset, force_recalculate: bool = False
    ) -> List[Dict[str, Any]]:
        cache_key = self._cache_key(dataset, "insights")
        if not force_recalculate and self.cache_service is not None:
            cached = self.cache_service.get(cache_key)
            if cached is not None:
                return cached

        profile = self.get_or_create_profile(db, dataset.id)
        if not force_recalculate and profile.insights is not None:
            if self.cache_service is not None:
                self.cache_service.set(
                    cache_key, profile.insights, self._cache_ttl(dataset, "insights")
                )
            return profile.insights

        df = self._load_df_from_dataset(dataset)
        insights = generate_insights(df)
        profile.insights = insights
        self._commit_profile(db)
        if self.cache_service is not None:
            self.cache_service.set(
                cache_key, insights, self._cache_ttl(dataset, "insights")
            )
        return insights

    def build_export_payload(self, db: Session, dataset: Dataset) -> Dict[str, Any]:
        summary = self.get_summary(db, dataset)
        quality = self.get_quality(db, dataset)
        return {
            "file_id": str(dataset.id),
            "filename": dataset.original_filename or dataset.filename,
            "summary": summary,
            "quality_metrics": {
                "quality_score": quality["quality_score"],
                "completeness_score": quality["completeness_score"],
                "duplicate_rows": quality.get("duplicate_rows", 0),
                "duplication_pct": quality["duplication_pct"],
                "warnings": quality["warnings"],
            },
        }
