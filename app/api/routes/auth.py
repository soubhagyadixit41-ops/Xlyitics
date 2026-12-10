from typing import Optional

from fastapi import APIRouter, Body, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import (
    get_auth_service,
    get_current_user,
    verify_csrf_origin,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError
from app.core.rate_limiter import auth_rate_limiter, get_client_ip
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.auth import (
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

REFRESH_COOKIE_NAME = "refresh_token"


def _set_refresh_cookie(
    response: Response, refresh_token: str, settings: Settings
) -> None:
    is_secure = settings.COOKIE_SECURE or settings.ENVIRONMENT.lower() == "production"
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=is_secure,
        samesite=settings.COOKIE_SAMESITE,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    is_secure = settings.COOKIE_SECURE or settings.ENVIRONMENT.lower() == "production"
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        httponly=True,
        secure=is_secure,
        samesite=settings.COOKIE_SAMESITE,
        path="/api/auth",
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    request: Request,
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    """Register a new user account with Argon2id password hashing."""
    auth_rate_limiter.check(
        f"register:{get_client_ip(request, settings)}",
        settings.AUTH_RATE_LIMIT_MAX_ATTEMPTS,
        settings.AUTH_RATE_LIMIT_WINDOW_SECONDS,
        settings=settings,
    )
    user = auth_service.register_user(
        db,
        full_name=payload.full_name,
        email=str(payload.email),
        password=payload.password,
    )
    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Authenticate credentials and issue JWT access token + HttpOnly refresh cookie."""
    auth_rate_limiter.check(
        f"login:{get_client_ip(request, settings)}",
        settings.AUTH_RATE_LIMIT_MAX_ATTEMPTS,
        settings.AUTH_RATE_LIMIT_WINDOW_SECONDS,
        settings=settings,
    )
    user = auth_service.authenticate_user(
        db, email=str(payload.email), password=payload.password
    )
    access_token, expires_in, refresh_token, _ = auth_service.issue_token_pair(
        db, user
    )
    _set_refresh_cookie(response, refresh_token, settings)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    payload: Optional[RefreshRequest] = Body(default=None),
    _: None = Depends(verify_csrf_origin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Rotate refresh token, detect reuse, and issue a new access token."""
    auth_rate_limiter.check(
        f"refresh:{get_client_ip(request, settings)}",
        settings.AUTH_RATE_LIMIT_MAX_ATTEMPTS * 2,
        settings.AUTH_RATE_LIMIT_WINDOW_SECONDS,
        settings=settings,
    )
    raw_token = request.cookies.get(REFRESH_COOKIE_NAME) or (
        payload.refresh_token if payload else None
    )
    if not raw_token:
        raise AuthenticationError("Refresh token is missing.")

    try:
        user, access_token, expires_in, new_refresh, _ = (
            auth_service.rotate_refresh_token(db, raw_token)
        )
    except AuthenticationError:
        _clear_refresh_cookie(response, settings)
        raise

    _set_refresh_cookie(response, new_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    payload: Optional[RefreshRequest] = Body(default=None),
    _: None = Depends(verify_csrf_origin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Revoke active refresh token and clear authentication cookies."""
    raw_token = request.cookies.get(REFRESH_COOKIE_NAME) or (
        payload.refresh_token if payload else None
    )
    if raw_token:
        auth_service.revoke_refresh_token(db, raw_token)
    _clear_refresh_cookie(response, settings)
    return MessageResponse(detail="Logged out successfully.")


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return safe profile details for the currently authenticated user."""
    return UserResponse.model_validate(current_user)
