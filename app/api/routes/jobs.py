from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.api.deps import get_dataset_service
from app.core.config import Settings, get_settings
from app.db.models.user import User
from app.db.session import get_db
from app.jobs.base import JobRecord
from app.jobs.queue import JobQueueService
from app.services.dataset_service import DatasetService

router = APIRouter(prefix="/api/jobs", tags=["Jobs"])


def get_job_queue_service(
    settings: Settings = Depends(get_settings),
) -> JobQueueService:
    return JobQueueService(settings)


@router.post(
    "/profile/{file_id}",
    response_model=JobRecord,
    status_code=status.HTTP_202_ACCEPTED,
)
def enqueue_profile_job(
    file_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
    job_queue: JobQueueService = Depends(get_job_queue_service),
) -> JobRecord:
    """Enqueue an asynchronous dataset profiling job (owner-verified)."""
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return job_queue.enqueue_profile_job(
        dataset_id=str(dataset.id),
        user_id=str(current_user.id),
        background_tasks=background_tasks,
    )


@router.get("", response_model=List[JobRecord])
def list_my_jobs(
    current_user: User = Depends(get_current_user),
    job_queue: JobQueueService = Depends(get_job_queue_service),
) -> List[JobRecord]:
    """List background jobs owned by the authenticated user."""
    return job_queue.list_user_jobs(str(current_user.id))


@router.get("/{job_id}", response_model=JobRecord)
def get_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
    job_queue: JobQueueService = Depends(get_job_queue_service),
) -> JobRecord:
    """Retrieve background job status (enforces strict user ownership)."""
    return job_queue.get_job(job_id, str(current_user.id))
