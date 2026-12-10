from fastapi import Depends
from fastapi.templating import Jinja2Templates

from app.core.config import Settings, get_settings
from app.services.analytics_service import AnalyticsService
from app.services.auth_service import AuthService
from app.services.cache_service import CacheService
from app.services.dataset_service import DatasetService
from app.services.llm_service import LLMService
from app.services.storage_service import StorageService


def get_templates(settings: Settings = Depends(get_settings)) -> Jinja2Templates:
    return Jinja2Templates(directory=str(settings.TEMPLATES_DIR))


def get_cache_service(settings: Settings = Depends(get_settings)) -> CacheService:
    return CacheService(settings)


def get_storage_service(settings: Settings = Depends(get_settings)) -> StorageService:
    return StorageService(settings)


def get_dataset_service(
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
    storage_service: StorageService = Depends(get_storage_service),
) -> DatasetService:
    return DatasetService(settings, cache_service=cache_service, storage_service=storage_service)


def get_analytics_service(
    cache_service: CacheService = Depends(get_cache_service),
    storage_service: StorageService = Depends(get_storage_service),
) -> AnalyticsService:
    return AnalyticsService(cache_service=cache_service, storage_service=storage_service)


def get_llm_service(
    settings: Settings = Depends(get_settings),
    storage_service: StorageService = Depends(get_storage_service),
) -> LLMService:
    return LLMService(settings, storage_service=storage_service)


def get_auth_service(settings: Settings = Depends(get_settings)) -> AuthService:
    return AuthService(settings)
