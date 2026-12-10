import logging
from collections.abc import Generator
from typing import Dict, Tuple

from fastapi import Depends
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseConfigurationError, DatabaseOperationError

logger = logging.getLogger("xlytics.db.session")

# Cache engines/sessionmakers per normalized URL so free-tier pools are reused cleanly.
_ENGINE_CACHE: Dict[str, Tuple[Engine, sessionmaker[Session]]] = {}


def create_db_engine(settings: Settings) -> Engine:
    """Create a SQLAlchemy Engine configured for local or Supabase PostgreSQL."""
    db_url = settings.sqlalchemy_database_url
    if not db_url:
        raise DatabaseConfigurationError(
            "DATABASE_URL is not configured. Please set DATABASE_URL in your environment."
        )

    if db_url.startswith("sqlite"):
        return create_engine(
            db_url,
            connect_args={"check_same_thread": False},
            echo=settings.DB_ECHO,
            future=True,
        )

    return create_engine(
        db_url,
        pool_pre_ping=True,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_recycle=settings.DB_POOL_RECYCLE,
        echo=settings.DB_ECHO,
        future=True,
    )


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    """Return a cached sessionmaker bound to the configured database engine."""
    active_settings = settings or get_settings()
    db_url = active_settings.sqlalchemy_database_url
    if not db_url:
        raise DatabaseConfigurationError(
            "DATABASE_URL is not configured. Please set DATABASE_URL in your environment."
        )

    cached = _ENGINE_CACHE.get(db_url)
    if cached is not None:
        return cached[1]

    engine = create_db_engine(active_settings)
    factory = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        class_=Session,
    )
    _ENGINE_CACHE[db_url] = (engine, factory)
    return factory


def get_db(settings: Settings = Depends(get_settings)) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session with safe rollback and cleanup."""
    session_factory = get_session_factory(settings)
    db = session_factory()
    try:
        yield db
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Database session error: %s", exc.__class__.__name__)
        raise DatabaseOperationError() from exc
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_db_connection(settings: Settings | None = None) -> bool:
    """Verify database connectivity without exposing credentials."""
    try:
        session_factory = get_session_factory(settings)
        with session_factory() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc.__class__.__name__)
        return False


def dispose_engines() -> None:
    """Dispose all cached engines (useful for graceful shutdown or tests)."""
    for engine, _ in _ENGINE_CACHE.values():
        engine.dispose()
    _ENGINE_CACHE.clear()
