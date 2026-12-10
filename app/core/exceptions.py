import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("xlytics.exceptions")


class XLyticsError(Exception):
    """Base application exception with HTTP status code."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class InvalidFileFormatError(XLyticsError):
    def __init__(self, ext: str):
        super().__init__(
            f"Unsupported file type '{ext}'. Please upload a CSV or Excel (.xlsx/.xls) file.",
            status_code=400,
        )


class FileTooLargeError(XLyticsError):
    def __init__(self, max_mb: int):
        super().__init__(
            f"Uploaded file exceeds the maximum allowed size of {max_mb} MB.",
            status_code=413,
        )


class EmptyDatasetError(XLyticsError):
    def __init__(self, message: str = "The uploaded file contains no data rows."):
        super().__init__(message, status_code=400)


class DatasetNotFoundError(XLyticsError):
    def __init__(self, message: str = "Dataset not found. Please upload again."):
        super().__init__(message, status_code=404)


class DatasetProcessingError(XLyticsError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message, status_code=status_code)


class LLMConfigurationError(XLyticsError):
    def __init__(self, message: str):
        super().__init__(message, status_code=503)


class LLMProviderError(XLyticsError):
    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message, status_code=status_code)


class DatabaseConfigurationError(XLyticsError):
    def __init__(
        self,
        message: str = "Database is not configured. Please set DATABASE_URL.",
    ):
        super().__init__(message, status_code=503)


class DatabaseOperationError(XLyticsError):
    def __init__(
        self,
        message: str = "A database error occurred while processing your request.",
        status_code: int = 503,
    ):
        super().__init__(message, status_code=status_code)


class AuthenticationError(XLyticsError):
    def __init__(self, message: str = "Authentication required.", status_code: int = 401):
        super().__init__(message, status_code=status_code)


class AuthorizationError(XLyticsError):
    def __init__(self, message: str = "You do not have permission to access this resource."):
        super().__init__(message, status_code=403)


class ConflictError(XLyticsError):
    def __init__(self, message: str = "Resource already exists."):
        super().__init__(message, status_code=409)


class RateLimitError(XLyticsError):
    def __init__(
        self,
        message: str = "Too many requests. Please try again shortly.",
        retry_after: int = 60,
    ):
        super().__init__(message, status_code=429)
        self.retry_after = retry_after


class AuthConfigurationError(XLyticsError):
    def __init__(self, message: str = "Authentication secret is not configured."):
        super().__init__(message, status_code=503)


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers without leaking internal stack traces."""

    @app.exception_handler(XLyticsError)
    async def xlytics_exception_handler(request: Request, exc: XLyticsError) -> JSONResponse:
        logger.warning(
            "Handled application error on %s %s: status=%d message=%s",
            request.method,
            request.url.path,
            exc.status_code,
            exc.message,
        )
        headers = {}
        if isinstance(exc, RateLimitError):
            headers["Retry-After"] = str(max(1, exc.retry_after))
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred."},
        )
