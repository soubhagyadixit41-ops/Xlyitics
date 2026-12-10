import logging
import os
import re
import shutil
import tempfile
import uuid
import mimetypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from analytics.summary import load_dataframe
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    DatabaseOperationError,
    DatasetNotFoundError,
    DatasetProcessingError,
    EmptyDatasetError,
    FileTooLargeError,
    InvalidFileFormatError,
)
from app.db.models.dataset import Dataset
from app.db.models.user import User
from app.db.models.storage_cleanup import StorageCleanup
from app.services.cache_service import CacheService
from app.services.storage_service import StorageService

logger = logging.getLogger("xlytics.services.dataset")

UUID_PATTERN = re.compile(
    r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$"
)
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB

DEMO_DATASETS: Dict[str, Dict[str, str]] = {
    "sales": {
        "title": "Retail Revenue Studio",
        "description": "Regional revenue, profit, discount, and channel performance.",
        "filename": "sales_analytics.csv",
    },
    "agriculture": {
        "title": "Crop Yield Lab",
        "description": "Crop, soil, moisture, nutrient, and fertilizer recommendations.",
        "filename": "agriculture_analytics.csv",
    },
    "customers": {
        "title": "Marketing Cohort Explorer",
        "description": "Customer spend, churn, tenure, satisfaction, and segment signals.",
        "filename": "customer_segmentation.csv",
    },
}


class DatasetService:
    """Manages dataset uploads, demo datasets, PostgreSQL metadata, and retrieval."""

    def __init__(
        self,
        settings: Settings,
        cache_service: Optional[CacheService] = None,
        storage_service: Optional[StorageService] = None,
    ):
        self.settings = settings
        self.cache_service = cache_service
        self.upload_dir: Path = settings.UPLOAD_DIR
        self.demo_dir: Path = settings.DEMO_DIR
        self.storage_service = storage_service or StorageService(settings)

    @staticmethod
    def parse_uuid(file_id: str) -> uuid.UUID:
        """Validate UUID4 format and return a uuid.UUID instance."""
        if not UUID_PATTERN.match(file_id):
            raise DatasetProcessingError("Invalid file ID format.", status_code=400)
        return uuid.UUID(file_id)

    def get_dataset_record(self, db: Session, file_id: str) -> Dataset:
        """Retrieve a Dataset record from PostgreSQL by UUID."""
        dataset_uuid = self.parse_uuid(file_id)
        try:
            dataset = db.get(Dataset, dataset_uuid)
        except SQLAlchemyError as exc:
            logger.error("Failed to query dataset id=%s: %s", file_id, exc.__class__.__name__)
            raise DatabaseOperationError() from exc

        if dataset is None:
            raise DatasetNotFoundError()
        return dataset

    def get_authorized_dataset(
        self, db: Session, file_id: str, current_user: Optional[User]
    ) -> Dataset:
        """Verify dataset existence and enforce ownership or public demo access."""
        dataset = self.get_dataset_record(db, file_id)
        if dataset.is_demo and dataset.owner_id is None:
            return dataset
        if current_user is None:
            raise AuthenticationError(
                "Authentication required to access this dataset."
            )
        if dataset.owner_id != current_user.id:
            raise AuthorizationError(
                "You do not have permission to access this dataset."
            )
        return dataset

    def list_user_datasets(self, db: Session, owner_id: uuid.UUID) -> List[Dataset]:
        """List datasets owned by the authenticated user."""
        try:
            stmt = (
                select(Dataset)
                .where(Dataset.owner_id == owner_id)
                .order_by(Dataset.created_at.desc())
            )
            return list(db.execute(stmt).scalars().all())
        except SQLAlchemyError as exc:
            logger.error("Failed to list user datasets: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

    def delete_dataset(
        self, db: Session, file_id: str, current_user: User
    ) -> None:
        """Delete a dataset owned by the authenticated user."""
        dataset = self.get_dataset_record(db, file_id)
        if dataset.owner_id != current_user.id:
            raise AuthorizationError(
                "You do not have permission to delete this dataset."
            )
        storage_path = dataset.storage_object_path or dataset.storage_path
        prefix = CacheService.dataset_namespace(
            dataset_id=dataset.id,
            owner_id=dataset.owner_id,
            is_demo=dataset.is_demo,
        )
        try:
            db.delete(dataset)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to delete dataset id=%s: %s", file_id, exc.__class__.__name__)
            raise DatabaseOperationError() from exc
        try:
            self.storage_service.delete(
                str(storage_path), getattr(dataset, "storage_backend", "local")
            )
        except Exception as exc:
            # The metadata is already gone; leave an idempotent cleanup trail for a later retry.
            logger.error(
                "Dataset metadata deleted but storage cleanup failed: id=%s error=%s",
                file_id,
                exc.__class__.__name__,
            )
            cleanup = StorageCleanup(
                storage_backend=getattr(dataset, "storage_backend", "local"),
                storage_bucket=getattr(dataset, "storage_bucket", None),
                storage_object_path=str(storage_path),
                attempts=1,
                status="pending",
                last_error=exc.__class__.__name__,
            )
            db.add(cleanup)
            db.commit()
        if self.cache_service is not None:
            self.cache_service.delete_namespace(prefix)

    def get_file_path(self, db: Session, file_id: str) -> str:
        """Verify dataset exists in PostgreSQL and on local storage."""
        dataset = self.get_dataset_record(db, file_id)
        if getattr(dataset, "storage_backend", "local") == "local":
            if not os.path.exists(dataset.storage_path):
                raise DatasetNotFoundError(
                    "Dataset file is no longer available on storage. Please upload again."
                )
            return dataset.storage_path
        return dataset.storage_object_path or dataset.storage_path

    def load_dataset_df(self, db: Session, file_id: str) -> tuple[Dataset, pd.DataFrame]:
        """Resolve dataset metadata from PostgreSQL and load its DataFrame."""
        dataset = self.get_dataset_record(db, file_id)
        materialized, cleanup_path = self.storage_service.materialize(dataset)
        try:
            df = load_dataframe(materialized)
        except Exception as exc:
            logger.warning("Failed to load dataset file_id=%s: %s", file_id, exc)
            raise DatasetProcessingError(
                f"Failed to load dataset: {exc}", status_code=400
            ) from exc
        finally:
            self.storage_service.cleanup_materialized(cleanup_path)
        return dataset, df

    def retry_pending_storage_cleanups(self, db: Session, limit: int = 25) -> int:
        """Retry durable object cleanup records; safe to run after restarts or on a schedule."""
        now = datetime.now(timezone.utc)
        stmt = (
            select(StorageCleanup)
            .where(StorageCleanup.status == "pending", StorageCleanup.next_attempt_at <= now)
            .order_by(StorageCleanup.created_at)
            .limit(limit)
        )
        records = list(db.execute(stmt).scalars().all())
        completed = 0
        for record in records:
            try:
                self.storage_service.delete(record.storage_object_path, record.storage_backend)
                db.delete(record)
                completed += 1
            except Exception as exc:
                record.attempts += 1
                record.last_error = exc.__class__.__name__
                record.next_attempt_at = now
        db.commit()
        return completed

    async def save_upload(
        self, db: Session, file: UploadFile, owner_id: uuid.UUID
    ) -> tuple[Dataset, pd.DataFrame]:
        """Validate, stream-save, parse, and persist metadata for an uploaded file."""
        filename = file.filename or ""
        logger.info("Received dataset upload request: filename=%s", filename)
        _, ext = os.path.splitext(filename.lower())

        if ext not in ALLOWED_EXTENSIONS:
            logger.warning("Rejected upload with unsupported extension: %s", ext)
            raise InvalidFileFormatError(ext)

        dataset_uuid = uuid.uuid4()
        file_id = str(dataset_uuid)
        stored_filename = f"{file_id}{ext}"
        object_path = self.storage_service.object_path(str(owner_id), file_id, filename)

        total_bytes = 0
        max_bytes = self.settings.max_upload_size_bytes

        uploaded_path = None
        temp_path = None
        try:
            content = bytearray()
            while True:
                chunk = await file.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise FileTooLargeError(self.settings.MAX_UPLOAD_SIZE_MB)
                content.extend(chunk)

            mime_type = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
            uploaded_path = self.storage_service.put_bytes(object_path, bytes(content), mime_type)
            if self.storage_service.backend == "local":
                temp_path = uploaded_path
            else:
                temp = tempfile.NamedTemporaryFile(prefix="xlytics-upload-", suffix=ext, delete=False)
                temp.write(content)
                temp.close()
                temp_path = temp.name

            df = load_dataframe(temp_path)
            if df.empty:
                logger.warning("Rejected upload with empty dataset: %s", filename)
                raise EmptyDatasetError()

            dataset = Dataset(
                id=dataset_uuid,
                owner_id=owner_id,
                filename=stored_filename,
                original_filename=filename,
                file_type=ext.lstrip("."),
                file_size=total_bytes,
                storage_path=str(uploaded_path),
                storage_backend=self.storage_service.backend,
                storage_bucket=(self.settings.SUPABASE_STORAGE_BUCKET if self.storage_service.backend == "supabase" else None),
                storage_object_path=(object_path if self.storage_service.backend == "supabase" else None),
                mime_type=mime_type,
                status="ready",
                is_demo=False,
                rows_count=int(len(df)),
                columns_count=int(len(df.columns)),
            )
            db.add(dataset)
            db.commit()
            db.refresh(dataset)

            logger.info(
                "Persisted dataset: file_id=%s rows=%d cols=%d size_bytes=%d",
                file_id,
                dataset.rows_count,
                dataset.columns_count,
                total_bytes,
            )
            return dataset, df
        except (FileTooLargeError, EmptyDatasetError, InvalidFileFormatError):
            if uploaded_path:
                self.storage_service.delete(str(uploaded_path), self.storage_service.backend)
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            if uploaded_path:
                self.storage_service.delete(str(uploaded_path), self.storage_service.backend)
            logger.error("Database error saving upload %s: %s", filename, exc.__class__.__name__)
            raise DatabaseOperationError() from exc
        except Exception as exc:
            if uploaded_path:
                try:
                    self.storage_service.delete(str(uploaded_path), self.storage_service.backend)
                except Exception:
                    logger.warning("Could not compensate uploaded dataset object")
            logger.warning("Failed to process dataset upload %s: %s", filename, exc)
            raise DatasetProcessingError(
                f"Failed to process dataset file: {exc}", status_code=400
            ) from exc
        finally:
            if self.storage_service.backend == "supabase" and temp_path:
                self._safe_remove(Path(temp_path))

    def list_demo_datasets(self) -> List[Dict[str, str]]:
        """Return available built-in demo datasets."""
        return [
            {
                "id": demo_id,
                "title": meta["title"],
                "description": meta["description"],
            }
            for demo_id, meta in DEMO_DATASETS.items()
        ]

    def load_demo_dataset(
        self, db: Session, dataset_id: str, owner_id: Optional[uuid.UUID] = None
    ) -> tuple[Dataset, str, pd.DataFrame]:
        """Copy a bundled demo dataset into storage, parse it, and persist metadata."""
        if dataset_id not in DEMO_DATASETS:
            raise DatasetNotFoundError("Demo dataset not found.")

        meta = DEMO_DATASETS[dataset_id]
        source_path = self.demo_dir / meta["filename"]
        if not source_path.exists():
            raise DatasetProcessingError(
                "Demo dataset file is missing.", status_code=500
            )

        dataset_uuid = uuid.uuid4()
        ext = source_path.suffix
        stored_filename = f"{dataset_uuid}{ext}"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        save_path = self.upload_dir / stored_filename

        try:
            shutil.copyfile(source_path, save_path)
            df = load_dataframe(str(save_path))
            if df.empty:
                raise EmptyDatasetError("Demo dataset contains no data rows.")

            dataset = Dataset(
                id=dataset_uuid,
                owner_id=owner_id,
                filename=stored_filename,
                original_filename=meta["filename"],
                file_type=ext.lstrip("."),
                file_size=save_path.stat().st_size,
                storage_path=str(save_path),
                status="ready",
                is_demo=True,
                rows_count=int(len(df)),
                columns_count=int(len(df.columns)),
            )
            db.add(dataset)
            db.commit()
            db.refresh(dataset)

            logger.info(
                "Loaded & persisted demo dataset: id=%s file_id=%s rows=%d cols=%d",
                dataset_id,
                str(dataset.id),
                dataset.rows_count,
                dataset.columns_count,
            )
            return dataset, meta["title"], df
        except EmptyDatasetError:
            self._safe_remove(save_path)
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            self._safe_remove(save_path)
            logger.error("Database error loading demo %s: %s", dataset_id, exc.__class__.__name__)
            raise DatabaseOperationError() from exc
        except Exception as exc:
            self._safe_remove(save_path)
            logger.warning("Failed to load demo dataset %s: %s", dataset_id, exc)
            raise DatasetProcessingError(
                f"Failed to load demo dataset: {exc}", status_code=500
            ) from exc

    @staticmethod
    def _safe_remove(path: Path) -> None:
        if path.exists():
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not remove temporary file: %s", path)
