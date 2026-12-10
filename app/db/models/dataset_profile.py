import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import ForeignKey, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONBType, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.dataset import Dataset


class DatasetProfile(Base, TimestampMixin):
    """Persisted analytical profile (summary, quality, charts, insights, LLM context)."""

    __tablename__ = "dataset_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    summary: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONBType, nullable=True)
    data_quality: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONBType, nullable=True)
    charts: Mapped[Optional[Dict[str, str]]] = mapped_column(JSONBType, nullable=True)
    insights: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSONBType, nullable=True)
    llm_context: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONBType, nullable=True)

    dataset: Mapped["Dataset"] = relationship("Dataset", back_populates="profile")
