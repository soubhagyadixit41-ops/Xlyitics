import json
import logging
import os
import shutil
import time
import uuid
from typing import Any, Dict, List, Optional
from urllib import error, request

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from analytics.llm_assistant import build_dataset_context
from analytics.summary import load_dataframe
from app.core.config import Settings
from app.core.exceptions import (
    DatabaseOperationError,
    DatasetNotFoundError,
    DatasetProcessingError,
    LLMConfigurationError,
    LLMProviderError,
)
from app.db.models.chat_message import ChatMessage
from app.db.models.dataset import Dataset
from app.db.models.dataset_profile import DatasetProfile
from app.services.storage_service import StorageService

logger = logging.getLogger("xlytics.services.llm")


def format_model_name(model_name: str) -> str:
    """Format raw model identifiers into human-readable display names."""
    name_lower = model_name.lower()
    if "llama-3.3-70b" in name_lower:
        return "Llama 3.3 70B"
    if "gpt-oss-120b" in name_lower:
        return "GPT OSS 120B"
    if "llama3.2" in name_lower:
        return "Llama 3.2"

    parts = model_name.replace("-", " ").replace(":", " ").split()
    formatted = []
    for part in parts:
        part_lower = part.lower()
        if part_lower.startswith("llama"):
            rest = part[5:]
            formatted.append(f"Llama {rest}" if rest else "Llama")
        elif part_lower[:-1].isdigit() and part_lower.endswith("b"):
            formatted.append(part_lower.upper())
        else:
            formatted.append(part.capitalize())
    return " ".join(formatted)


class LLMService:
    """Manages persistent dataset LLM context, chat message storage, and Groq/Ollama Q&A."""

    def __init__(self, settings: Settings, storage_service: Optional[StorageService] = None):
        self.settings = settings
        self.storage_service = storage_service or StorageService(settings)

    def cache_dataset_context(
        self, db: Session, dataset_id: uuid.UUID, df: pd.DataFrame
    ) -> Dict[str, Any]:
        """Build and persist dataset LLM context in PostgreSQL."""
        context = build_dataset_context(df)
        try:
            stmt = select(DatasetProfile).where(
                DatasetProfile.dataset_id == dataset_id
            )
            profile = db.execute(stmt).scalar_one_or_none()
            if profile is None:
                profile = DatasetProfile(dataset_id=dataset_id, llm_context=context)
                db.add(profile)
            else:
                profile.llm_context = context
            db.commit()
            return context
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error(
                "Database error persisting llm_context for dataset=%s: %s",
                dataset_id,
                exc.__class__.__name__,
            )
            raise DatabaseOperationError() from exc

    def get_or_build_dataset_context(
        self,
        db: Session,
        dataset: Dataset,
        df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        """Retrieve persisted LLM context from PostgreSQL, or build and persist it."""
        try:
            stmt = select(DatasetProfile).where(
                DatasetProfile.dataset_id == dataset.id
            )
            profile = db.execute(stmt).scalar_one_or_none()
            if profile is not None and profile.llm_context is not None:
                return profile.llm_context
        except SQLAlchemyError as exc:
            logger.error(
                "Database error reading llm_context for dataset=%s: %s",
                dataset.id,
                exc.__class__.__name__,
            )
            raise DatabaseOperationError() from exc

        if df is None:
            materialized, cleanup_path = self.storage_service.materialize(dataset)
            try:
                df = load_dataframe(materialized)
            finally:
                self.storage_service.cleanup_materialized(cleanup_path)

        return self.cache_dataset_context(db, dataset.id, df)

    def save_chat_exchange(
        self,
        db: Session,
        dataset_id: uuid.UUID,
        question: str,
        answer: str,
        user_id: Optional[uuid.UUID] = None,
    ) -> None:
        """Persist user question and assistant response to chat_messages."""
        try:
            db.add_all(
                [
                    ChatMessage(
                        dataset_id=dataset_id,
                        user_id=user_id,
                        role="user",
                        content=question,
                    ),
                    ChatMessage(
                        dataset_id=dataset_id,
                        user_id=user_id,
                        role="assistant",
                        content=answer,
                    ),
                ]
            )
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error(
                "Database error saving chat exchange for dataset=%s: %s",
                dataset_id,
                exc.__class__.__name__,
            )
            raise DatabaseOperationError() from exc

    def get_chat_history(
        self,
        db: Session,
        dataset: Dataset,
        user_id: Optional[uuid.UUID] = None,
    ) -> List[ChatMessage]:
        """Retrieve conversation history scoped by dataset and user identity."""
        try:
            stmt = select(ChatMessage).where(ChatMessage.dataset_id == dataset.id)
            if dataset.owner_id is not None:
                stmt = stmt.where(ChatMessage.user_id == user_id)
            else:
                stmt = stmt.where(ChatMessage.user_id.is_(None))
            stmt = stmt.order_by(ChatMessage.created_at.asc())
            return list(db.execute(stmt).scalars().all())
        except SQLAlchemyError as exc:
            logger.error(
                "Database error loading chat history for dataset=%s: %s",
                dataset.id,
                exc.__class__.__name__,
            )
            raise DatabaseOperationError() from exc

    def is_ollama_running(self) -> bool:
        try:
            req = request.Request(self.settings.ollama_base_url, method="GET")
            with request.urlopen(req, timeout=2) as response:
                return response.status == 200
        except Exception:
            return False

    def get_llm_provider(self) -> str:
        """Prefer Groq when configured; only check local Ollama if Groq key is absent."""
        if self.settings.GROQ_API_KEY:
            return "groq"
        if self.is_ollama_running():
            return "ollama"

        if self.settings.ENVIRONMENT.lower() == "production":
            raise LLMConfigurationError(
                "GROQ_API_KEY is not configured in your hosting environment settings. "
                "Please configure GROQ_API_KEY under Environment variables."
            )
        raise LLMConfigurationError(
            "No active LLM provider available. Please set GROQ_API_KEY in your environment or start Ollama locally."
        )

    def get_active_provider_name(self) -> str:
        try:
            provider = self.get_llm_provider()
            if provider == "groq":
                return f"Groq ({format_model_name(self.settings.GROQ_MODEL)})"
            if provider == "ollama":
                return f"Ollama ({format_model_name(self.settings.OLLAMA_MODEL)})"
        except Exception:
            pass
        return "No active provider"

    def ask_groq(self, question: str, dataset_context: Dict[str, Any]) -> str:
        api_key = self.settings.GROQ_API_KEY
        model = self.settings.GROQ_MODEL

        if not api_key:
            raise LLMConfigurationError("GROQ_API_KEY is not configured.")

        question = question.strip()
        if not question:
            raise DatasetProcessingError("Query string is empty.", status_code=400)

        context_json = json.dumps(dataset_context, indent=2, ensure_ascii=True)
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a dataset analysis assistant.\n\n"
                        "Answer only using the supplied dataset context.\n\n"
                        "Never invent information.\n\n"
                        "If the answer cannot be derived from the dataset context, say:\n"
                        '"The uploaded dataset does not contain enough information to answer that."\n\n'
                        "Be concise and analytical."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Dataset Context:\n{context_json}\n\nUser Question:\n{question}",
                },
            ],
            "temperature": 0.2,
        }

        models = [model]
        fallback = getattr(self.settings, "GROQ_FALLBACK_MODEL", "").strip()
        if fallback and fallback not in models:
            models.append(fallback)

        for attempt_model in models:
            body = json.dumps({**payload, "model": attempt_model}).encode("utf-8")
            req = request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                    "User-Agent": "XLYTICS/2.0",
                },
                method="POST",
            )

            logger.info("Executing Groq request: provider=Groq model=%s timeout=30s", attempt_model)
            start_time = time.time()
            try:
                with request.urlopen(req, timeout=30) as response:
                    res_data = json.loads(response.read().decode("utf-8"))
                    duration = time.time() - start_time
                    choices = res_data.get("choices", [])
                    if not choices:
                        logger.error("Groq execution failed: empty choices (duration=%.2fs)", duration)
                        raise LLMProviderError("Groq response choice list is empty.")
                    answer = choices[0].get("message", {}).get("content", "").strip()
                    if not answer:
                        logger.error("Groq execution failed: empty content (duration=%.2fs)", duration)
                        raise LLMProviderError("Groq returned an empty response.")
                    logger.info("Groq request completed successfully (model=%s duration=%.2fs)", attempt_model, duration)
                    return answer
            except error.HTTPError as exc:
                duration = time.time() - start_time
                error_body = exc.read().decode("utf-8", errors="replace")
                try:
                    err_json = json.loads(error_body)
                    detail = err_json.get("error", {}).get("message", error_body)
                except Exception:
                    detail = error_body
                if exc.code == 404 and attempt_model != models[-1]:
                    logger.warning("Groq model %s was not found; retrying with configured fallback", attempt_model)
                    continue
                logger.error("Groq HTTP Error %d (duration=%.2fs): %s", exc.code, duration, detail)
                raise LLMProviderError(
                    f"Groq API request failed ({exc.code}).",
                    status_code=exc.code if exc.code >= 400 else 503,
                ) from exc
            except error.URLError as exc:
                duration = time.time() - start_time
                logger.error("Groq connection failed (duration=%.2fs): %s", duration, exc.reason)
                raise LLMProviderError(f"Failed to reach Groq API: {exc.reason}") from exc
            except LLMProviderError:
                raise
            except Exception as exc:
                duration = time.time() - start_time
                logger.error("Unexpected Groq request error (duration=%.2fs): %s", duration, exc)
                raise LLMProviderError("Failed to generate answer from Groq provider.") from exc

        raise LLMProviderError("No usable Groq model is configured.")

    def _post_ollama(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        model = self.settings.OLLAMA_MODEL
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(
            f"{self.settings.ollama_base_url}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        logger.info("Executing Ollama request: provider=Ollama model=%s timeout=120s", model)
        start_time = time.time()
        try:
            with request.urlopen(req, timeout=120) as response:
                res_data = json.loads(response.read().decode("utf-8"))
                duration = time.time() - start_time
                logger.info("Ollama request completed successfully (duration=%.2fs)", duration)
                return res_data
        except error.HTTPError as exc:
            duration = time.time() - start_time
            error_body = exc.read().decode("utf-8", errors="replace")
            lowered = error_body.lower()
            if "not found" in lowered or "model" in lowered:
                logger.error("Ollama HTTP Error %d: model not found (duration=%.2fs)", exc.code, duration)
                raise LLMProviderError(
                    f"Model {model} is not installed. Run: ollama pull {model}",
                    status_code=503,
                ) from exc
            logger.error("Ollama HTTP Error %d (duration=%.2fs)", exc.code, duration)
            raise LLMProviderError(f"Ollama request failed ({exc.code}).", status_code=exc.code) from exc
        except error.URLError as exc:
            duration = time.time() - start_time
            if shutil.which("ollama") is None:
                logger.error("Ollama not installed (duration=%.2fs)", duration)
                raise LLMProviderError(
                    "Ollama is not installed. Install Ollama first, then run: ollama pull llama3.2",
                    status_code=503,
                ) from exc
            logger.error("Ollama server not running (duration=%.2fs)", duration)
            raise LLMProviderError(
                "Ollama server is not running. Start it with: ollama serve",
                status_code=503,
            ) from exc

    def ask_dataset(self, question: str, dataset_context: Dict[str, Any]) -> str:
        question = question.strip()
        if not question:
            raise DatasetProcessingError("Query string is empty.", status_code=400)

        provider = self.get_llm_provider()
        if provider == "groq":
            return self.ask_groq(question, dataset_context)

        context_json = json.dumps(dataset_context, indent=2, ensure_ascii=True)
        prompt = (
            "You are a dataset analysis assistant.\n\n"
            "Answer only using the supplied dataset context.\n\n"
            "Never invent information.\n\n"
            "If the answer cannot be derived from the dataset context, say:\n"
            '"The uploaded dataset does not contain enough information to answer that."\n\n'
            "Be concise and analytical.\n\n"
            f"Dataset Context:\n{context_json}\n\n"
            f"User Question:\n{question}"
        )

        response_json = self._post_ollama(
            {
                "model": self.settings.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2},
            }
        )

        answer = str(response_json.get("response", "")).strip()
        if not answer:
            raise LLMProviderError("The local Llama model returned an empty response.")
        return answer
