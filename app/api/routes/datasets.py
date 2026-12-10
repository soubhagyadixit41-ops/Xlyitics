from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user, get_optional_current_user
from app.api.deps import get_dataset_service, get_llm_service
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.auth import MessageResponse
from app.schemas.dataset import (
    DatasetItem,
    DatasetListResponse,
    DemoDatasetsResponse,
    DemoLoadResponse,
    UploadResponse,
)
from app.services.dataset_service import DatasetService
from app.services.llm_service import LLMService

router = APIRouter()


@router.post("/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
    llm_service: LLMService = Depends(get_llm_service),
) -> UploadResponse:
    """Upload, validate, and persist a private CSV or Excel dataset for the current user."""
    dataset, df = await dataset_service.save_upload(db, file, owner_id=current_user.id)
    llm_service.cache_dataset_context(db, dataset.id, df)
    return UploadResponse(
        file_id=str(dataset.id),
        filename=dataset.original_filename,
        rows_count=dataset.rows_count,
        columns_count=dataset.columns_count,
    )


@router.get("/api/datasets", response_model=DatasetListResponse)
def list_my_datasets(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
) -> DatasetListResponse:
    """List datasets owned by the authenticated user."""
    rows = dataset_service.list_user_datasets(db, current_user.id)
    return DatasetListResponse(
        datasets=[
            DatasetItem(
                file_id=str(d.id),
                filename=d.original_filename,
                file_type=d.file_type,
                file_size=d.file_size,
                status=d.status,
                is_demo=d.is_demo,
                rows_count=d.rows_count,
                columns_count=d.columns_count,
                created_at=d.created_at,
            )
            for d in rows
        ]
    )


@router.get("/api/datasets/{file_id}", response_model=DatasetItem)
def get_dataset_metadata(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
) -> DatasetItem:
    """Retrieve metadata for a dataset owned by the authenticated user."""
    d = dataset_service.get_authorized_dataset(db, file_id, current_user)
    return DatasetItem(
        file_id=str(d.id),
        filename=d.original_filename,
        file_type=d.file_type,
        file_size=d.file_size,
        status=d.status,
        is_demo=d.is_demo,
        rows_count=d.rows_count,
        columns_count=d.columns_count,
        created_at=d.created_at,
    )


@router.delete("/api/datasets/{file_id}", response_model=MessageResponse)
def delete_my_dataset(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
) -> MessageResponse:
    """Delete a dataset owned by the authenticated user."""
    dataset_service.delete_dataset(db, file_id, current_user)
    return MessageResponse(detail="Dataset deleted successfully.")


@router.get("/api/demo-datasets", response_model=DemoDatasetsResponse)
def get_demo_datasets_api(
    dataset_service: DatasetService = Depends(get_dataset_service),
) -> DemoDatasetsResponse:
    """List built-in public demo datasets."""
    return DemoDatasetsResponse(datasets=dataset_service.list_demo_datasets())


@router.post("/api/demo-dataset/{dataset_id}", response_model=DemoLoadResponse)
def load_demo_dataset_api(
    dataset_id: str,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
    llm_service: LLMService = Depends(get_llm_service),
) -> DemoLoadResponse:
    """Load a bundled demo dataset (public if logged out, owned if logged in)."""
    owner_id = current_user.id if current_user else None
    dataset, title, df = dataset_service.load_demo_dataset(
        db, dataset_id, owner_id=owner_id
    )
    llm_service.cache_dataset_context(db, dataset.id, df)
    return DemoLoadResponse(
        file_id=str(dataset.id),
        dataset=title,
        rows_count=dataset.rows_count,
        columns_count=dataset.columns_count,
    )
