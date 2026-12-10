import json
import os
import shutil
import logging
import time
from typing import Any, Dict
from urllib import error, request

import numpy as np
import pandas as pd

from analytics.insights import generate_insights
from analytics.quality import get_data_quality

logger = logging.getLogger("excel-ai-platform.llm")

DATASET_CONTEXT_CACHE: Dict[str, Dict[str, Any]] = {}
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")


class LLMAssistantError(RuntimeError):
    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


def _refresh_local_settings() -> None:
    global OLLAMA_URL, OLLAMA_MODEL, GROQ_API_KEY, GROQ_MODEL

    env_path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as env_file:
            for raw_line in env_file:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # Prefer existing environment variables (e.g. from Render/Railway)
                if key and key not in os.environ:
                    os.environ[key] = value

    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")


def _sanitize_for_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _sanitize_for_json(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_sanitize_for_json(item) for item in value]

    if isinstance(value, pd.Timestamp):
        return value.isoformat()

    if isinstance(value, (np.integer,)):
        return int(value)

    if isinstance(value, (np.floating, float)):
        if np.isnan(value) or np.isinf(value):
            return None
        return float(value)

    if isinstance(value, (np.bool_, bool)):
        return bool(value)

    if pd.isna(value):
        return None

    return value


def _compact_missing_values(df: pd.DataFrame) -> Dict[str, int]:
    missing = {str(col): int(count) for col, count in df.isnull().sum().to_dict().items()}
    non_zero = {col: count for col, count in missing.items() if count > 0}
    return non_zero if non_zero else {}


def _build_correlation_findings(df: pd.DataFrame) -> list[dict[str, Any]]:
    numeric_df = df.select_dtypes(include=[np.number])
    if numeric_df.shape[1] < 2:
        return []

    corr_matrix = numeric_df.corr().replace([np.inf, -np.inf], np.nan)
    findings = []
    columns = list(corr_matrix.columns)
    for i, col1 in enumerate(columns):
        for col2 in columns[i + 1:]:
            corr_value = corr_matrix.loc[col1, col2]
            if pd.isna(corr_value):
                continue
            findings.append({
                "pair": [str(col1), str(col2)],
                "correlation": round(float(corr_value), 4),
                "absolute_correlation": round(abs(float(corr_value)), 4)
            })

    findings.sort(key=lambda item: item["absolute_correlation"], reverse=True)
    return findings[:5]


def _build_category_findings(df: pd.DataFrame) -> list[dict[str, Any]]:
    findings = []
    categorical_cols = df.select_dtypes(exclude=[np.number]).columns.tolist()
    for col in categorical_cols[:4]:
        series = df[col].dropna()
        if series.empty:
            continue
        top_counts = series.astype(str).value_counts().head(3)
        findings.append({
            "column": str(col),
            "unique_values": int(series.nunique()),
            "top_categories": [
                {"value": str(index), "count": int(count)}
                for index, count in top_counts.items()
            ]
        })
    return findings


def _build_descriptive_statistics(quality: Dict[str, Any]) -> Dict[str, Any]:
    stats = quality.get("stats", {})
    compact_stats = {}
    for idx, (column, values) in enumerate(stats.items()):
        if idx >= 8:
            break
        compact_stats[str(column)] = {
            "mean": round(float(values["mean"]), 4),
            "median": round(float(values["median"]), 4),
            "std": round(float(values["std"]), 4),
            "min": round(float(values["min"]), 4),
            "max": round(float(values["max"]), 4),
        }
    return compact_stats


def _build_chart_findings(df: pd.DataFrame, quality: Dict[str, Any]) -> list[str]:
    findings = []
    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    categorical_cols = df.select_dtypes(exclude=[np.number]).columns.tolist()

    if numeric_cols:
        findings.append(f"Distribution chart available for numeric column '{numeric_cols[0]}'.")
    if len(numeric_cols) > 1:
        findings.append(f"Box plot available for numeric column '{numeric_cols[1]}'.")

    strongest = _build_correlation_findings(df)
    if strongest:
        pair = strongest[0]["pair"]
        corr = strongest[0]["correlation"]
        findings.append(f"Heatmap highlights strongest correlation between '{pair[0]}' and '{pair[1]}' (r={corr}).")

    anomalies = quality.get("anomalies", {})
    if anomalies and numeric_cols:
        target_col = numeric_cols[0]
        findings.append(f"Anomaly scatter plot marks statistical outliers for '{target_col}'.")

    if categorical_cols:
        series = df[categorical_cols[0]].dropna().astype(str)
        if not series.empty:
            top_value = str(series.value_counts().idxmax())
            findings.append(f"Category frequency chart shows '{top_value}' as a leading category in '{categorical_cols[0]}'.")

    return findings


def build_dataset_context(df: pd.DataFrame) -> Dict[str, Any]:
    quality = get_data_quality(df)
    insights = generate_insights(df)

    context = {
        "dataset_overview": {
            "rows": int(df.shape[0]),
            "columns": int(df.shape[1]),
            "column_names": [str(column) for column in df.columns.tolist()],
            "data_types": {str(column): str(dtype) for column, dtype in df.dtypes.astype(str).to_dict().items()},
        },
        "missing_values": _compact_missing_values(df),
        "descriptive_statistics": _build_descriptive_statistics(quality),
        "correlations": _build_correlation_findings(df),
        "outliers": _sanitize_for_json(quality.get("anomalies", {})),
        "insights": [
            {
                "title": str(insight.get("title", "")),
                "type": str(insight.get("type", "")),
                "text": str(insight.get("text", "")),
            }
            for insight in insights[:6]
        ],
        "chart_findings": _build_chart_findings(df, quality),
        "data_quality": {
            "quality_score": quality.get("quality_score"),
            "completeness_score": quality.get("completeness_score"),
            "duplicate_rows": quality.get("duplicate_rows"),
            "duplication_pct": quality.get("duplication_pct"),
            "warnings": quality.get("warnings", [])[:8],
        },
        "category_findings": _build_category_findings(df),
    }
    return _sanitize_for_json(context)


def cache_dataset_context(file_id: str, df: pd.DataFrame) -> Dict[str, Any]:
    context = build_dataset_context(df)
    DATASET_CONTEXT_CACHE[file_id] = context
    return context


def get_cached_dataset_context(file_id: str) -> Dict[str, Any] | None:
    return DATASET_CONTEXT_CACHE.get(file_id)


def _format_model_name(model_name: str) -> str:
    name_lower = model_name.lower()
    if "llama-3.3-70b" in name_lower:
        return "Llama 3.3 70B"
    if "llama3.2" in name_lower:
        return "Llama 3.2"
    
    # Fallback formatting:
    # e.g., llama-3.1-8b-instant -> Llama 3.1 8B Instant
    parts = model_name.replace("-", " ").replace(":", " ").split()
    formatted = []
    for part in parts:
        part_lower = part.lower()
        if part_lower.startswith("llama"):
            # Handle llama3.2, llama3.1, llama3, etc.
            rest = part[5:]
            if rest:
                formatted.append(f"Llama {rest}")
            else:
                formatted.append("Llama")
        elif part_lower[:-1].isdigit() and part_lower.endswith("b"):
            formatted.append(part_lower.upper())
        else:
            formatted.append(part.capitalize())
    return " ".join(formatted)


def _is_ollama_running() -> bool:
    _refresh_local_settings()
    try:
        req = request.Request(OLLAMA_URL, method="GET")
        with request.urlopen(req, timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def get_llm_provider() -> str:
    _refresh_local_settings()
    if GROQ_API_KEY:
        return "groq"
    elif _is_ollama_running():
        return "ollama"
    else:
        if os.getenv("RENDER") or os.getenv("RAILWAY_STATIC_URL"):
            raise LLMAssistantError(
                "GROQ_API_KEY is not configured in your hosting environment settings. "
                "Please configure GROQ_API_KEY under Environment variables in your platform settings.",
                status_code=503
            )
        raise LLMAssistantError(
            "No active LLM provider available. Please set GROQ_API_KEY in your environment or start Ollama locally.",
            status_code=503
        )


def ask_groq(question: str, dataset_context: Dict[str, Any]) -> str:
    _refresh_local_settings()
    
    if not GROQ_API_KEY:
        raise LLMAssistantError("GROQ_API_KEY is not configured.", status_code=503)

    question = question.strip()
    if not question:
        raise LLMAssistantError("Query string is empty.", status_code=400)

    context_json = json.dumps(dataset_context, indent=2, ensure_ascii=True)
    
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "You are a dataset analysis assistant.\n\nAnswer only using the supplied dataset context.\n\nNever invent information.\n\nIf the answer cannot be derived from the dataset context, say:\n\"The uploaded dataset does not contain enough information to answer that.\"\n\nBe concise and analytical."
            },
            {
                "role": "user",
                "content": f"Dataset Context:\n{context_json}\n\nUser Question:\n{question}"
            }
        ],
        "temperature": 0.2
    }
    
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        },
        method="POST"
    )

    logger.info("Executing Groq request: provider=Groq, model=%s (timeout=30)", GROQ_MODEL)
    start_time = time.time()
    try:
        with request.urlopen(req, timeout=30) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            duration = time.time() - start_time
            choices = res_data.get("choices", [])
            if not choices:
                logger.error("Groq execution failed: empty choices list (duration=%.2fs)", duration)
                raise LLMAssistantError("Groq response choice list is empty.", status_code=503)
            answer = choices[0].get("message", {}).get("content", "").strip()
            if not answer:
                logger.error("Groq execution failed: empty response content (duration=%.2fs)", duration)
                raise LLMAssistantError("Groq returned an empty response.", status_code=503)
            logger.info("Groq request completed successfully (duration=%.2fs)", duration)
            return answer
    except error.HTTPError as exc:
        duration = time.time() - start_time
        error_body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(error_body)
            detail = err_json.get("error", {}).get("message", error_body)
        except Exception:
            detail = error_body
        logger.error("Groq HTTP Error %d: %s (duration=%.2fs)", exc.code, detail, duration)
        raise LLMAssistantError(f"Groq API request failed ({exc.code}): {detail}", status_code=exc.code) from exc
    except error.URLError as exc:
        duration = time.time() - start_time
        logger.error("Groq connection failed: URL Error %s (duration=%.2fs)", str(exc.reason), duration)
        raise LLMAssistantError(f"Failed to reach Groq API: {str(exc.reason)}", status_code=503) from exc
    except Exception as exc:
        duration = time.time() - start_time
        logger.error("Unexpected error in Groq request: %s (duration=%.2fs)", str(exc), duration)
        raise LLMAssistantError(f"An unexpected error occurred: {str(exc)}", status_code=500) from exc


def _post_ollama(payload: Dict[str, Any]) -> Dict[str, Any]:
    _refresh_local_settings()
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    logger.info("Executing Ollama request: provider=Ollama, model=%s (timeout=120)", OLLAMA_MODEL)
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
            logger.error("Ollama HTTP Error %d: Model not found (duration=%.2fs)", exc.code, duration)
            raise LLMAssistantError(
                f"Model {OLLAMA_MODEL} is not installed.\n\nRun:\n\nollama pull {OLLAMA_MODEL}",
                status_code=503
            ) from exc
        logger.error("Ollama HTTP Error %d: %s (duration=%.2fs)", exc.code, error_body, duration)
        raise LLMAssistantError(f"Ollama request failed ({exc.code}).", status_code=exc.code) from exc
    except error.URLError as exc:
        duration = time.time() - start_time
        if shutil.which("ollama") is None:
            logger.error("Ollama integration failed: Ollama not installed (duration=%.2fs)", duration)
            raise LLMAssistantError(
                "Ollama is not installed.\n\nInstall Ollama first, then run:\n\nollama pull llama3.2",
                status_code=503
            ) from exc
        logger.error("Ollama integration failed: Ollama not running (duration=%.2fs)", duration)
        raise LLMAssistantError(
            "Ollama server is not running.\nStart it with:\n\nollama serve",
            status_code=503
        ) from exc


def ask_dataset(question: str, dataset_context: Dict[str, Any]) -> str:
    _refresh_local_settings()

    question = question.strip()
    if not question:
        raise LLMAssistantError("Query string is empty.", status_code=400)

    provider = get_llm_provider()
    if provider == "groq":
        return ask_groq(question, dataset_context)

    # Fallback to Ollama
    context_json = json.dumps(dataset_context, indent=2, ensure_ascii=True)
    prompt = f"""
You are a dataset analysis assistant.

Answer only using the supplied dataset context.

Never invent information.

If the answer cannot be derived from the dataset context, say:
"The uploaded dataset does not contain enough information to answer that."

Be concise and analytical.

Dataset Context:
{context_json}

User Question:
{question}
""".strip()

    response_json = _post_ollama({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.2
        }
    })

    answer = str(response_json.get("response", "")).strip()
    if not answer:
        raise LLMAssistantError("The local Llama model returned an empty response.", status_code=503)
    return answer


def get_active_provider_name() -> str:
    _refresh_local_settings()
    try:
        provider = get_llm_provider()
        if provider == "groq":
            return f"Groq ({_format_model_name(GROQ_MODEL)})"
        elif provider == "ollama":
            return f"Ollama ({_format_model_name(OLLAMA_MODEL)})"
    except Exception:
        pass
    return "No active provider"
