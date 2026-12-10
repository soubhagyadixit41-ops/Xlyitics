"""XLytics V2 modular FastAPI application package.

Exports `app` so both `uvicorn app.main:app` and legacy `uvicorn app:app` resolve cleanly.
"""

from app.main import app

__all__ = ["app"]
