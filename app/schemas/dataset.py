from datetime import datetime
from typing import List
from pydantic import BaseModel


class UploadResponse(BaseModel):
    file_id: str
    filename: str
    rows_count: int
    columns_count: int


class DatasetItem(BaseModel):
    file_id: str
    filename: str
    file_type: str
    file_size: int
    status: str
    is_demo: bool
    rows_count: int
    columns_count: int
    created_at: datetime


class DatasetListResponse(BaseModel):
    datasets: List[DatasetItem]


class DemoDatasetItem(BaseModel):
    id: str
    title: str
    description: str


class DemoDatasetsResponse(BaseModel):
    datasets: List[DemoDatasetItem]


class DemoLoadResponse(BaseModel):
    file_id: str
    dataset: str
    rows_count: int
    columns_count: int
