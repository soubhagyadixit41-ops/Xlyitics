import logging
import signal
import socket
import time
from datetime import datetime, timezone

from redis.exceptions import RedisError, ResponseError

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.redis_client import close_redis_clients, get_redis_client
from app.jobs.base import JobStatus
from app.jobs.queue import JobQueueService
from app.jobs.tasks import run_dataset_profile_job

logger = logging.getLogger("xlytics.jobs.worker")

_RUNNING = True


def _handle_signal(_signum, _frame) -> None:
    global _RUNNING
    _RUNNING = False


def process_stream_entry(
    queue_service: JobQueueService,
    settings: Settings,
    entry_id: str,
    fields: dict,
) -> None:
    """Process a single Redis Stream job with bounded retries and idempotency."""
    job_id = fields.get("job_id", "")
    user_id = fields.get("user_id", "")
    if not job_id or not user_id:
        return

    record = queue_service.get_job(job_id, user_id)
    if record.status == JobStatus.COMPLETED:
        logger.info("Skipping already completed job: job_id=%s", job_id)
        return

    record.status = JobStatus.RUNNING
    record.attempts += 1
    record.updated_at = datetime.now(timezone.utc).isoformat()
    queue_service._save_job(record)

    try:
        run_dataset_profile_job(record.dataset_id, record.user_id, settings)
        record.status = JobStatus.COMPLETED
        record.error = None
        record.updated_at = datetime.now(timezone.utc).isoformat()
        queue_service._save_job(record)
        logger.info("Worker completed job: job_id=%s attempt=%d", job_id, record.attempts)
    except Exception as exc:
        logger.error(
            "Worker job failed: job_id=%s attempt=%d/%d error=%s",
            job_id,
            record.attempts,
            record.max_retries,
            exc.__class__.__name__,
        )
        if record.attempts < record.max_retries:
            record.status = JobStatus.QUEUED
            record.error = "Temporary error; scheduled for retry."
            record.updated_at = datetime.now(timezone.utc).isoformat()
            queue_service._save_job(record)
            client = queue_service.client
            if client is not None:
                client.xadd(settings.JOBS_STREAM_KEY, fields)
        else:
            record.status = JobStatus.FAILED
            record.error = "Job failed after maximum retry attempts."
            record.updated_at = datetime.now(timezone.utc).isoformat()
            queue_service._save_job(record)


def run_worker() -> None:
    """Run the Redis Streams background worker loop."""
    settings = get_settings()
    configure_logging(debug=settings.DEBUG)
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    client = get_redis_client(settings)
    if client is None:
        logger.error("Cannot start worker: REDIS_URL is not configured.")
        return

    consumer_name = f"{socket.gethostname()}-{int(time.time())}"
    queue_service = JobQueueService(settings, client=client)

    try:
        client.xgroup_create(
            settings.JOBS_STREAM_KEY,
            settings.JOBS_GROUP_NAME,
            id="0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise

    logger.info(
        "XLytics background worker started: stream=%s group=%s consumer=%s",
        settings.JOBS_STREAM_KEY,
        settings.JOBS_GROUP_NAME,
        consumer_name,
    )

    try:
        while _RUNNING:
            try:
                messages = client.xreadgroup(
                    settings.JOBS_GROUP_NAME,
                    consumer_name,
                    {settings.JOBS_STREAM_KEY: ">"},
                    count=5,
                    block=2000,
                )
                for _stream, entries in messages:
                    for entry_id, fields in entries:
                        try:
                            process_stream_entry(queue_service, settings, entry_id, fields)
                        finally:
                            client.xack(
                                settings.JOBS_STREAM_KEY,
                                settings.JOBS_GROUP_NAME,
                                entry_id,
                            )
            except (RedisError, OSError) as exc:
                logger.warning("Worker Redis read error: %s", exc.__class__.__name__)
                time.sleep(2)
    finally:
        close_redis_clients()
        logger.info("XLytics background worker stopped.")


if __name__ == "__main__":
    run_worker()
