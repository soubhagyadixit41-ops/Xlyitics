from typing import Any, Dict, List
from pydantic import BaseModel


class ColumnProfile(BaseModel):
    name: str
    type: str
    raw_type: str
    missing_count: int
    missing_pct: float
    unique_count: int


class DatasetSummaryResponse(BaseModel):
    rows: int
    columns_count: int
    missing_values: int
    missing_pct: float
    duplicates: int
    memory_usage: str
    columns: List[ColumnProfile]


class InsightItem(BaseModel):
    type: str
    title: str | None = None
    text: str


class InsightsResponse(BaseModel):
    insights: List[InsightItem]


class ExportQualityMetrics(BaseModel):
    quality_score: float
    completeness_score: float
    duplicate_rows: int = 0
    duplication_pct: float
    warnings: List[str]


class ExportResponse(BaseModel):
    file_id: str
    filename: str
    summary: Dict[str, Any]
    quality_metrics: ExportQualityMetrics
