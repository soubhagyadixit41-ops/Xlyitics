import uuid
from typing import Optional
from urllib.parse import urlparse

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import decode_token
from app.db.models.user import User
from app.db.session import get_db
from app.services.auth_service import AuthService

_BEARER_SCHEME = HTTPBearer(auto_error=False)


def get_auth_service(settings: Settings = Depends(get_settings)) -> AuthService:
    return AuthService(settings)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_BEARER_SCHEME),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> User:
    """Validate Bearer JWT access token and return the active authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Authentication credentials were not provided.")

    payload = decode_token(credentials.credentials, "access", settings)
    user_id = uuid.UUID(str(payload["sub"]))
    return auth_service.get_active_user(db, user_id)


def get_optional_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_BEARER_SCHEME),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> Optional[User]:
    """Return authenticated User when Bearer token is provided, or None for public demo access."""
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Invalid authentication scheme.")

    payload = decode_token(credentials.credentials, "access", settings)
    user_id = uuid.UUID(str(payload["sub"]))
    return auth_service.get_active_user(db, user_id)


def verify_csrf_origin(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Validate Origin/Referer on cookie-authenticated state-changing requests."""
    if "refresh_token" not in request.cookies:
        return

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    candidate = origin
    if not candidate and referer:
        parsed = urlparse(referer)
        if parsed.scheme and parsed.netloc:
            candidate = f"{parsed.scheme}://{parsed.netloc}"

    if candidate and candidate not in settings.ALLOWED_ORIGINS:
        raise AuthorizationError("Cross-site request origin is not permitted.")
