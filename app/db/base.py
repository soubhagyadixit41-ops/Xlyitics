from datetime import datetime, timezone

from sqlalchemy import DateTime, JSON, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


# Native PostgreSQL JSONB with SQLite JSON variant for isolated test portability.
JSONBType = JSONB(astext_type=Text()).with_variant(JSON(), "sqlite")


class Base(DeclarativeBase):
    """Declarative base for all SQLAlchemy ORM models."""


class TimestampMixin:
    """Standard UTC created_at and updated_at columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
        nullable=False,
    )
