import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import Settings
from app.core.exceptions import AuthConfigurationError, AuthenticationError

_PASSWORD_HASHER = PasswordHash((Argon2Hasher(),))


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if not password:
        raise ValueError("Password cannot be empty.")
    return _PASSWORD_HASHER.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash safely."""
    if not plain_password or not hashed_password:
        return False
    try:
        return _PASSWORD_HASHER.verify(plain_password, hashed_password)
    except Exception:
        return False


def hash_token_jti(jti: str) -> str:
    """Hash a refresh token JTI with SHA-256 before storing in PostgreSQL."""
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def _require_jwt_secret(settings: Settings) -> str:
    secret = (settings.JWT_SECRET_KEY or "").strip()
    if not secret:
        raise AuthConfigurationError(
            "JWT_SECRET_KEY is not configured. Set JWT_SECRET_KEY in your environment."
        )
    return secret


def create_access_token(user_id: uuid.UUID, settings: Settings) -> Tuple[str, int]:
    """Create a short-lived signed JWT access token."""
    secret = _require_jwt_secret(settings)
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    exp = now + expires_delta

    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=settings.JWT_ALGORITHM)
    return token, int(expires_delta.total_seconds())


def create_refresh_token(
    user_id: uuid.UUID,
    family_id: uuid.UUID,
    jti: uuid.UUID,
    settings: Settings,
) -> Tuple[str, datetime, datetime]:
    """Create a long-lived signed JWT refresh token with jti and family_id claims."""
    secret = _require_jwt_secret(settings)
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "type": "refresh",
        "family_id": str(family_id),
        "jti": str(jti),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=settings.JWT_ALGORITHM)
    return token, now, exp


def decode_token(
    token: str, expected_type: str, settings: Settings
) -> Dict[str, Any]:
    """Decode and validate a JWT signature, expiration, and token type."""
    secret = _require_jwt_secret(settings)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "type", "exp", "iat", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid authentication credentials.") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type.")

    try:
        uuid.UUID(str(payload["sub"]))
        uuid.UUID(str(payload["jti"]))
        if expected_type == "refresh":
            uuid.UUID(str(payload.get("family_id", "")))
    except (ValueError, TypeError) as exc:
        raise AuthenticationError("Malformed token claims.") from exc

    return payload
