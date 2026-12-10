import logging
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_optional_current_user
from app.api.deps import get_dataset_service, get_llm_service
from app.core.config import Settings, get_settings
from app.core.rate_limiter import auth_rate_limiter, get_client_ip
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.chat import (
    ChatHistoryResponse,
    ChatMessageItem,
    ChatRequest,
    ChatResponse,
    LegacyQueryRequest,
    LegacyQueryResponse,
    ProviderResponse,
)
from app.services.dataset_service import DatasetService
from app.services.llm_service import LLMService

logger = logging.getLogger("xlytics.routes.chat")

router = APIRouter()


@router.get("/api/ai-provider", response_model=ProviderResponse)
def get_ai_provider_api(
    llm_service: LLMService = Depends(get_llm_service),
) -> ProviderResponse:
    """Return the active LLM provider currently selected by the server."""
    return ProviderResponse(provider=llm_service.get_active_provider_name())


@router.get("/api/chat/{file_id}/history", response_model=ChatHistoryResponse)
def get_chat_history_api(
    file_id: str,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    dataset_service: DatasetService = Depends(get_dataset_service),
    llm_service: LLMService = Depends(get_llm_service),
) -> ChatHistoryResponse:
    """Retrieve persisted conversation history for an authorized dataset."""
    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    user_id = current_user.id if (current_user and dataset.owner_id is not None) else None
    rows = llm_service.get_chat_history(db, dataset, user_id=user_id)
    return ChatHistoryResponse(
        file_id=file_id,
        messages=[
            ChatMessageItem(
                role=m.role,
                content=m.content,
                created_at=m.created_at,
            )
            for m in rows
        ],
    )


@router.post("/api/chat", response_model=ChatResponse)
def dataset_chat_api(
    request: Request,
    payload: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    llm_service: LLMService = Depends(get_llm_service),
) -> ChatResponse:
    """Answer a dataset question using persisted context and store chat messages."""
    subject = (
        f"user:{current_user.id}"
        if current_user is not None
        else f"ip:{get_client_ip(request, settings)}"
    )
    auth_rate_limiter.check(
        f"chat:{subject}",
        settings.RATE_LIMIT_CHAT_MAX,
        settings.RATE_LIMIT_CHAT_WINDOW,
        settings=settings,
    )
    logger.info("Received dataset chat request: file_id=%s", payload.file_id)

    dataset = dataset_service.get_authorized_dataset(db, payload.file_id, current_user)
    dataset_context = llm_service.get_or_build_dataset_context(db, dataset)

    provider = llm_service.get_active_provider_name()
    answer = llm_service.ask_dataset(payload.query, dataset_context)
    user_id = current_user.id if (current_user and dataset.owner_id is not None) else None
    llm_service.save_chat_exchange(
        db, dataset.id, payload.query, answer, user_id=user_id
    )
    logger.info("Successfully generated & persisted chat answer using provider=%s", provider)
    return ChatResponse(answer=answer, provider=provider)


@router.post("/api/query/{file_id}", response_model=LegacyQueryResponse)
def query_dataset_api(
    file_id: str,
    request: Request,
    payload: LegacyQueryRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    dataset_service: DatasetService = Depends(get_dataset_service),
    llm_service: LLMService = Depends(get_llm_service),
) -> LegacyQueryResponse:
    """Backward-compatible query endpoint delegating to the dataset chat engine."""
    subject = (
        f"user:{current_user.id}"
        if current_user is not None
        else f"ip:{get_client_ip(request, settings)}"
    )
    auth_rate_limiter.check(
        f"chat:{subject}",
        settings.RATE_LIMIT_CHAT_MAX,
        settings.RATE_LIMIT_CHAT_WINDOW,
        settings=settings,
    )
    logger.info("Received legacy query API call: file_id=%s", file_id)

    dataset = dataset_service.get_authorized_dataset(db, file_id, current_user)
    dataset_context = llm_service.get_or_build_dataset_context(db, dataset)

    provider = llm_service.get_active_provider_name()
    answer = llm_service.ask_dataset(payload.query, dataset_context)
    user_id = current_user.id if (current_user and dataset.owner_id is not None) else None
    llm_service.save_chat_exchange(
        db, dataset.id, payload.query, answer, user_id=user_id
    )
    logger.info("Successfully executed legacy query call using provider=%s", provider)
    return LegacyQueryResponse(
        success=True,
        provider=provider,
        summary=answer,
        columns=[],
        data=[],
    )
