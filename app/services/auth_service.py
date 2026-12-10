import logging
import uuid
from datetime import datetime, timezone
from typing import Tuple

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    ConflictError,
    DatabaseOperationError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token_jti,
    verify_password,
)
from app.db.base import utc_now
from app.db.models.refresh_token import RefreshToken
from app.db.models.user import User

logger = logging.getLogger("xlytics.services.auth")


class AuthService:
    """Handles user registration, Argon2 verification, JWT issuance, and token rotation."""

    def __init__(self, settings: Settings):
        self.settings = settings

    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().lower()

    def register_user(
        self, db: Session, full_name: str, email: str, password: str
    ) -> User:
        normalized_email = self.normalize_email(email)
        try:
            existing = db.execute(
                select(User).where(User.email == normalized_email)
            ).scalar_one_or_none()
            if existing is not None:
                raise ConflictError("An account with this email already exists.")

            user = User(
                email=normalized_email,
                full_name=full_name.strip(),
                hashed_password=hash_password(password),
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            logger.info("Registered new user: user_id=%s", user.id)
            return user
        except ConflictError:
            raise
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("An account with this email already exists.") from exc
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error during user registration: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

    def authenticate_user(self, db: Session, email: str, password: str) -> User:
        normalized_email = self.normalize_email(email)
        try:
            user = db.execute(
                select(User).where(User.email == normalized_email)
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            logger.error("Database error during login lookup: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

        if user is None or not verify_password(password, user.hashed_password):
            raise AuthenticationError("Invalid email or password.")

        if not user.is_active:
            raise AuthenticationError("User account is inactive.", status_code=403)

        return user

    def issue_token_pair(
        self, db: Session, user: User
    ) -> Tuple[str, int, str, datetime]:
        """Issue an access token and a persistent tracked refresh token."""
        family_id = uuid.uuid4()
        jti = uuid.uuid4()
        access_token, expires_in = create_access_token(user.id, self.settings)
        refresh_token, issued_at, expires_at = create_refresh_token(
            user.id, family_id, jti, self.settings
        )

        token_row = RefreshToken(
            user_id=user.id,
            token_jti_hash=hash_token_jti(str(jti)),
            family_id=family_id,
            issued_at=issued_at,
            expires_at=expires_at,
        )
        try:
            db.add(token_row)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error persisting refresh token: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

        return access_token, expires_in, refresh_token, expires_at

    def rotate_refresh_token(
        self, db: Session, raw_refresh_token: str
    ) -> Tuple[User, str, int, str, datetime]:
        """Validate, detect reuse, rotate, and revoke previous refresh token."""
        payload = decode_token(raw_refresh_token, "refresh", self.settings)
        user_id = uuid.UUID(str(payload["sub"]))
        jti_hash = hash_token_jti(str(payload["jti"]))

        try:
            token_row = db.execute(
                select(RefreshToken).where(RefreshToken.token_jti_hash == jti_hash)
            ).scalar_one_or_none()

            if token_row is None:
                raise AuthenticationError("Refresh token not recognized.")

            now = utc_now()
            if token_row.revoked_at is not None:
                # Reuse detected: revoke entire token family immediately
                logger.warning(
                    "Refresh token reuse detected! Revoking family_id=%s user_id=%s",
                    token_row.family_id,
                    token_row.user_id,
                )
                db.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.family_id == token_row.family_id,
                        RefreshToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
                db.commit()
                raise AuthenticationError(
                    "Refresh token reuse detected. Please log in again."
                )

            expires_at = token_row.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)

            if expires_at <= now:
                token_row.revoked_at = now
                db.commit()
                raise AuthenticationError("Refresh token has expired.")

            user = db.get(User, user_id)
            if user is None or not user.is_active:
                token_row.revoked_at = now
                db.commit()
                raise AuthenticationError("User account not found or inactive.")

            new_jti = uuid.uuid4()
            access_token, expires_in = create_access_token(user.id, self.settings)
            new_refresh_token, issued_at, new_expires_at = create_refresh_token(
                user.id, token_row.family_id, new_jti, self.settings
            )

            new_row = RefreshToken(
                user_id=user.id,
                token_jti_hash=hash_token_jti(str(new_jti)),
                family_id=token_row.family_id,
                issued_at=issued_at,
                expires_at=new_expires_at,
            )
            db.add(new_row)
            db.flush()

            token_row.revoked_at = now
            token_row.replaced_by_token_id = new_row.id
            db.commit()
            return user, access_token, expires_in, new_refresh_token, new_expires_at
        except AuthenticationError:
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error rotating refresh token: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

    def revoke_refresh_token(self, db: Session, raw_refresh_token: str) -> None:
        """Revoke a refresh token on logout if valid and present in PostgreSQL."""
        if not raw_refresh_token:
            return
        try:
            payload = decode_token(raw_refresh_token, "refresh", self.settings)
        except AuthenticationError:
            return

        jti_hash = hash_token_jti(str(payload["jti"]))
        try:
            token_row = db.execute(
                select(RefreshToken).where(RefreshToken.token_jti_hash == jti_hash)
            ).scalar_one_or_none()
            if token_row is not None and token_row.revoked_at is None:
                token_row.revoked_at = utc_now()
                db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error revoking refresh token: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

    def get_active_user(self, db: Session, user_id: uuid.UUID) -> User:
        try:
            user = db.get(User, user_id)
        except SQLAlchemyError as exc:
            logger.error("Database error loading user: %s", exc.__class__.__name__)
            raise DatabaseOperationError() from exc

        if user is None or not user.is_active:
            raise AuthenticationError("User not found or inactive.")
        return user
