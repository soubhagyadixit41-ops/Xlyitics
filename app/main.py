import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.redis_client import close_redis_clients
from app.db.session import dispose_engines

logger = logging.getLogger("xlytics.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    close_redis_clients()
    dispose_engines()
    logger.info("XLytics V2 shutdown cleanup completed.")


def _ensure_directories(settings: Settings) -> None:
    """Ensure required local runtime directories exist."""
    for directory in (
        settings.UPLOAD_DIR,
        settings.STATIC_DIR,
        settings.TEMPLATES_DIR,
        settings.DEMO_DIR,
        settings.TEMP_DIR,
        settings.REPORTS_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def create_app() -> FastAPI:
    """Application factory for XLytics V2."""
    settings = get_settings()
    configure_logging(debug=settings.DEBUG)
    _ensure_directories(settings)

    application = FastAPI(
        title=settings.APP_NAME,
        description="XLYTICS turns CSV and Excel files into clear dashboards, insights, and grounded dataset conversations.",
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    application.mount(
        "/static",
        StaticFiles(directory=str(settings.STATIC_DIR)),
        name="static",
    )

    register_exception_handlers(application)
    application.include_router(api_router)

    logger.info(
        "XLytics V2 initialized: env=%s version=%s origins=%s",
        settings.ENVIRONMENT,
        settings.APP_VERSION,
        settings.ALLOWED_ORIGINS,
    )
    return application


app = create_app()
