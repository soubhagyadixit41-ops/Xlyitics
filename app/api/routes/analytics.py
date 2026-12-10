from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_optional_current_user
from app.api.deps import get_analytics_service, get_dataset_service
from app.core.config import Settings, get_settings
from app.core.rate_limiter import auth_rate_limiter, get_client_ip
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.analytics import (
    DatasetSummaryResponse,
    ExportResponse,
    InsightsResponse,
)
from app.services.analytics_service import AnalyticsService
from app.services.dataset_service import DatasetService

router = APIRouter()


def _enforce_analytics_rate_limit(
    request: Request,
    current_user: Optional[User],
    settings: Settings,
) -> None:
    subject = (
        f"user:{current_user.id}"
        if current_user is not None
        else f"ip:{get_client_ip(request, settings)}"
    )
    auth_rate_limiter.check(
        f"analytics:{subject}",
        settings.RATE_LIMIT_ANALYTICS_MAX,
        settings.RATE_LIMIT_ANALYTICS_WINDOW,
        settings=settings,
    )


@router.get("/api/summary/{file_id}", response_model=DatasetSummaryResponse)
def get_summary_api(
    file_id: str,
    request: Request,
    recalculate: bool = False,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    analytics_service: AnalyticsService = Depends(get_analytics_service),
) -> Dict[str, Any]:
    """Return dataset summary, dimensions, missing rates, and column schema."""
    _enforce_analytics_rate_limit(request, current_user, settings)
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return analytics_service.get_summary(db, dataset, force_recalculate=recalculate)


@router.get("/api/quality/{file_id}")
def get_quality_api(
    file_id: str,
    request: Request,
    recalculate: bool = False,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    analytics_service: AnalyticsService = Depends(get_analytics_service),
) -> Dict[str, Any]:
    """Return data completeness report, duplicate analysis, anomalies, and stats."""
    _enforce_analytics_rate_limit(request, current_user, settings)
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return analytics_service.get_quality(db, dataset, force_recalculate=recalculate)


@router.get("/api/charts/{file_id}")
def get_charts_api(
    file_id: str,
    request: Request,
    recalculate: bool = False,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    analytics_service: AnalyticsService = Depends(get_analytics_service),
) -> Dict[str, str]:
    """Return JSON structures of auto-generated interactive Plotly charts."""
    _enforce_analytics_rate_limit(request, current_user, settings)
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return analytics_service.get_charts(db, dataset, force_recalculate=recalculate)


@router.get("/api/insights/{file_id}", response_model=InsightsResponse)
def get_insights_api(
    file_id: str,
    request: Request,
    recalculate: bool = False,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    analytics_service: AnalyticsService = Depends(get_analytics_service),
) -> Dict[str, Any]:
    """Return automated natural-language insights about the dataset."""
    _enforce_analytics_rate_limit(request, current_user, settings)
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return {
        "insights": analytics_service.get_insights(
            db, dataset, force_recalculate=recalculate
        )
    }


@router.get("/api/download-export/{file_id}", response_model=ExportResponse)
def get_download_export(
    file_id: str,
    request: Request,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    analytics_service: AnalyticsService = Depends(get_analytics_service),
) -> Dict[str, Any]:
    """Export the summary and quality metrics profile of the dataset."""
    _enforce_analytics_rate_limit(request, current_user, settings)
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return analytics_service.build_export_payload(db, dataset)
