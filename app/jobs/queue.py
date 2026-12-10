import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

import redis
from fastapi import BackgroundTasks
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import AuthorizationError, DatasetNotFoundError
from app.core.redis_client import get_redis_client
from app.jobs.base import JobRecord, JobStatus
from app.jobs.tasks import run_dataset_profile_job

logger = logging.getLogger("xlytics.jobs.queue")

# Process-local fallback store used only when Redis is unavailable/unconfigured.
_LOCAL_LOCK = threading.Lock()
_LOCAL_JOBS: Dict[str, JobRecord] = {}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobQueueService:
    """Manages Redis Streams job enqueueing, idempotency, status tracking, and free-tier fallback."""

    def __init__(
        self,
        settings: Settings,
        client: Optional[redis.Redis] = None,
    ):
        self.settings = settings
        self._client = client

    @property
    def client(self) -> Optional[redis.Redis]:
        if self._client is not None:
            return self._client
        return get_redis_client(self.settings)

    @staticmethod
    def _meta_key(job_id: str) -> str:
        return f"xlytics:jobs:meta:{job_id}"

    @staticmethod
    def _user_jobs_key(user_id: str) -> str:
        return f"xlytics:jobs:user:{user_id}"

    @staticmethod
    def _idem_key(user_id: str, dataset_id: str, task_name: str) -> str:
        return f"xlytics:jobs:idem:{user_id}:{dataset_id}:{task_name}"

    def _save_job(self, record: JobRecord) -> None:
        client = self.client
        if client is not None:
            try:
                ttl = self.settings.JOBS_TTL_SECONDS
                client.set(self._meta_key(record.job_id), record.model_dump_json(), ex=ttl)
                client.sadd(self._user_jobs_key(record.user_id), record.job_id)
                client.expire(self._user_jobs_key(record.user_id), ttl)
                return
            except (RedisError, OSError) as exc:
                logger.warning("Redis job metadata write failed, using local fallback: %s", exc.__class__.__name__)

        with _LOCAL_LOCK:
            _LOCAL_JOBS[record.job_id] = record

    def get_job(self, job_id: str, user_id: str) -> JobRecord:
        record: Optional[JobRecord] = None
        client = self.client
        if client is not None:
            try:
                raw = client.get(self._meta_key(job_id))
                if raw:
                    record = JobRecord.model_validate_json(raw)
            except (RedisError, OSError) as exc:
                logger.warning("Redis job lookup failed: %s", exc.__class__.__name__)

        if record is None:
            with _LOCAL_LOCK:
                record = _LOCAL_JOBS.get(job_id)

        if record is None:
            raise DatasetNotFoundError("Job not found.")
        if record.user_id != user_id:
            raise AuthorizationError("You do not have permission to view this job.")
        return record

    def list_user_jobs(self, user_id: str) -> List[JobRecord]:
        records: List[JobRecord] = []
        seen = set()
        client = self.client
        if client is not None:
            try:
                job_ids = list(client.smembers(self._user_jobs_key(user_id)))
                for jid in job_ids:
                    raw = client.get(self._meta_key(jid))
                    if raw:
                        rec = JobRecord.model_validate_json(raw)
                        if rec.user_id == user_id:
                            records.append(rec)
                            seen.add(rec.job_id)
            except (RedisError, OSError) as exc:
                logger.warning("Redis job list failed: %s", exc.__class__.__name__)

        with _LOCAL_LOCK:
            for rec in _LOCAL_JOBS.values():
                if rec.user_id == user_id and rec.job_id not in seen:
                    records.append(rec)

        records.sort(key=lambda r: r.created_at, reverse=True)
        return records

    def _has_active_worker(self) -> bool:
        client = self.client
        if client is None:
            return False
        try:
            groups = client.xinfo_groups(self.settings.JOBS_STREAM_KEY)
            for grp in groups:
                if grp.get("name") == self.settings.JOBS_GROUP_NAME and int(grp.get("consumers", 0)) > 0:
                    return True
        except (RedisError, OSError):
            return False
        return False

    def enqueue_profile_job(
        self,
        dataset_id: str,
        user_id: str,
        background_tasks: Optional[BackgroundTasks] = None,
        prefer_worker: bool = True,
    ) -> JobRecord:
        """Enqueue a dataset profiling job on Redis Streams if a worker is active,
        or execute via FastAPI BackgroundTasks / inline fallback when no worker is running.
        """
        task_name = "dataset_profile"
        client = self.client

        # Idempotency check in Redis
        if client is not None:
            try:
                existing_id = client.get(self._idem_key(user_id, dataset_id, task_name))
                if existing_id:
                    existing = self.get_job(existing_id, user_id)
                    if existing.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                        return existing
            except (RedisError, OSError, DatasetNotFoundError, AuthorizationError):
                pass

        now_iso = _utc_iso()
        job_id = str(uuid.uuid4())
        use_worker = prefer_worker and client is not None and self._has_active_worker()

        record = JobRecord(
            job_id=job_id,
            task_name=task_name,
            dataset_id=dataset_id,
            user_id=user_id,
            status=JobStatus.QUEUED,
            attempts=0,
            max_retries=self.settings.JOBS_MAX_RETRIES,
            execution_mode="redis_worker" if use_worker else "in_process_background",
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._save_job(record)

        if client is not None:
            try:
                client.set(
                    self._idem_key(user_id, dataset_id, task_name),
                    job_id,
                    ex=300,
                )
            except (RedisError, OSError):
                pass

        if use_worker and client is not None:
            try:
                client.xadd(
                    self.settings.JOBS_STREAM_KEY,
                    {
                        "job_id": job_id,
                        "task_name": task_name,
                        "dataset_id": dataset_id,
                        "user_id": user_id,
                    },
                )
                logger.info("Enqueued Redis Stream job: job_id=%s task=%s", job_id, task_name)
                return record
            except (RedisError, OSError) as exc:
                logger.warning("Redis XADD failed, falling back to in-process execution: %s", exc.__class__.__name__)

        if background_tasks is not None:
            background_tasks.add_task(self.execute_job_inline, job_id, user_id)
            return record

        self.execute_job_inline(job_id, user_id)
        return self.get_job(job_id, user_id)

    def execute_job_inline(self, job_id: str, user_id: str) -> None:
        """Execute a job in-process (for FastAPI BackgroundTasks or free-tier single-service mode)."""
        record = self.get_job(job_id, user_id)
        if record.status == JobStatus.COMPLETED:
            return

        record.status = JobStatus.RUNNING
        record.attempts += 1
        record.updated_at = _utc_iso()
        self._save_job(record)

        try:
            run_dataset_profile_job(record.dataset_id, record.user_id, self.settings)
            record.status = JobStatus.COMPLETED
            record.error = None
        except Exception as exc:
            record.status = JobStatus.FAILED
            record.error = "Dataset profiling job failed."
            logger.error("Inline job failed: job_id=%s error=%s", job_id, exc.__class__.__name__)
        finally:
            record.updated_at = _utc_iso()
            self._save_job(record)
