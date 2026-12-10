from datetime import datetime
from typing import Any, List
from pydantic import BaseModel, Field


class ProviderResponse(BaseModel):
    provider: str


class ChatRequest(BaseModel):
    file_id: str = Field(..., min_length=1, description="UUID of the uploaded dataset")
    query: str = Field(
        ..., min_length=1, max_length=2000, description="User question about the dataset"
    )


class ChatResponse(BaseModel):
    answer: str
    provider: str


class ChatMessageItem(BaseModel):
    role: str
    content: str
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    file_id: str
    messages: List[ChatMessageItem]


class LegacyQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)


class LegacyQueryResponse(BaseModel):
    success: bool
    provider: str
    summary: str
    columns: List[str] = []
    data: List[Any] = []
