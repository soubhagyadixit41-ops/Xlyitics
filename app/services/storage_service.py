import logging
import json
import mimetypes
import os
import re
import tempfile
from pathlib import Path
from typing import Optional
from urllib import error, request

from app.core.config import Settings
from app.core.exceptions import DatasetNotFoundError, DatasetProcessingError

logger = logging.getLogger("xlytics.services.storage")


class StorageService:
    """Private dataset storage with local compatibility and Supabase REST support."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.backend = settings.STORAGE_BACKEND.strip().lower()
        if self.backend not in {"local", "supabase"}:
            raise DatasetProcessingError("Unsupported storage backend configuration.", 503)
        if self.backend == "supabase" and (
            not settings.SUPABASE_URL.strip() or not settings.SUPABASE_SERVICE_ROLE_KEY.strip()
        ):
            raise DatasetProcessingError(
                "Supabase Storage is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.",
                503,
            )

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        name = Path(filename or "dataset").name
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip(".")
        return name[:255] or "dataset"

    def object_path(self, user_id: str, dataset_id: str, filename: str) -> str:
        safe_name = self.sanitize_filename(filename)
        return f"users/{user_id}/datasets/{dataset_id}/{safe_name}"

    def _supabase_request(self, method: str, path: str, body: Optional[bytes] = None, content_type: str = "", endpoint: str = "object") -> bytes:
        normalized = Path(path)
        if normalized.is_absolute() or ".." in normalized.parts:
            raise DatasetProcessingError("Invalid dataset storage path.", 400)
        base = self.settings.SUPABASE_URL.rstrip("/")
        bucket = self.settings.SUPABASE_STORAGE_BUCKET
        suffix = "" if not path else f"/{normalized.as_posix()}"
        url = f"{base}/storage/v1/{endpoint}/{bucket}{suffix}"
        headers = {
            "apikey": self.settings.SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {self.settings.SUPABASE_SERVICE_ROLE_KEY}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        try:
            with request.urlopen(
                request.Request(url, data=body, headers=headers, method=method),
                timeout=self.settings.STORAGE_TIMEOUT_SECONDS,
            ) as response:
                return response.read()
        except error.HTTPError as exc:
            status_code = exc.code
            exc.close()
            logger.warning("Supabase Storage request failed: method=%s status=%s", method, status_code)
            if status_code == 404:
                raise DatasetNotFoundError("Dataset file was not found in storage.") from exc
            raise DatasetProcessingError("Dataset storage operation failed.", 503) from exc
        except (error.URLError, TimeoutError, OSError) as exc:
            logger.warning("Supabase Storage unavailable: %s", exc.__class__.__name__)
            raise DatasetProcessingError("Dataset storage is temporarily unavailable.", 503) from exc

    def put_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        if self.backend == "local":
            target = self.settings.UPLOAD_DIR / Path(object_path).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            return str(target)
        self._supabase_request("POST", object_path, content, content_type)
        return object_path

    def verify_private_bucket(self) -> bool:
        """Verify that the configured bucket exists and is private."""
        base = self.settings.SUPABASE_URL.rstrip("/")
        url = f"{base}/storage/v1/bucket/{self.settings.SUPABASE_STORAGE_BUCKET}"
        headers = {
            "apikey": self.settings.SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {self.settings.SUPABASE_SERVICE_ROLE_KEY}",
        }
        try:
            with request.urlopen(request.Request(url, headers=headers, method="GET"), timeout=self.settings.STORAGE_TIMEOUT_SECONDS) as response:
                details = json.loads(response.read().decode("utf-8"))
            return details.get("public") is False
        except Exception as exc:
            logger.warning("Supabase bucket verification failed: %s", exc.__class__.__name__)
            raise DatasetProcessingError("Supabase Storage bucket could not be verified.", 503) from exc

    def delete(self, storage_path: str, storage_backend: Optional[str] = None) -> None:
        backend = (storage_backend or self.backend).lower()
        if backend == "local":
            try:
                Path(storage_path).unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Local dataset deletion failed: %s", exc.__class__.__name__)
            return
        self._supabase_request("DELETE", storage_path)

    def materialize(self, dataset) -> tuple[str, Optional[str]]:
        backend = (getattr(dataset, "storage_backend", None) or "local").lower()
        path = dataset.storage_path
        if backend == "local":
            if not os.path.exists(path):
                raise DatasetNotFoundError("Dataset file is no longer available on storage. Please upload again.")
            return path, None
        content = self._supabase_request("GET", dataset.storage_object_path or path)
        suffix = Path(dataset.original_filename or path).suffix
        temp = tempfile.NamedTemporaryFile(prefix="xlytics-", suffix=suffix, delete=False)
        try:
            temp.write(content)
            temp.close()
            return temp.name, temp.name
        except Exception:
            temp.close()
            Path(temp.name).unlink(missing_ok=True)
            raise

    def cleanup_materialized(self, cleanup_path: Optional[str]) -> None:
        if cleanup_path:
            Path(cleanup_path).unlink(missing_ok=True)
