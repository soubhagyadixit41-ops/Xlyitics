"""Retry durable Supabase/local storage cleanup records.

Run manually or from a free scheduled process:
    python -m app.jobs.storage_cleanup
"""
import logging

from app.core.config import get_settings
from app.db.session import dispose_engines, get_session_factory
from app.services.dataset_service import DatasetService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("xlytics.jobs.storage_cleanup")


def main() -> None:
    settings = get_settings()
    factory = get_session_factory(settings)
    try:
        with factory() as db:
            completed = DatasetService(settings).retry_pending_storage_cleanups(db)
            logger.info("Storage cleanup retry completed: deleted=%d", completed)
    finally:
        dispose_engines()


if __name__ == "__main__":
    main()
