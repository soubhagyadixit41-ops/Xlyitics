from enum import Enum
from typing import Optional
from pydantic import BaseModel


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class JobRecord(BaseModel):
    job_id: str
    task_name: str
    dataset_id: str
    user_id: str
    status: JobStatus
    attempts: int = 0
    max_retries: int = 3
    execution_mode: str = "worker"
    created_at: str
    updated_at: str
    error: Optional[str] = None
