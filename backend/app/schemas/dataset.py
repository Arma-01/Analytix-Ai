"""Pydantic schemas for dataset upload, profiling, and preview responses."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ValidationCheck(BaseModel):
    """Single validation step result for CSV ingestion."""

    name: str
    passed: bool
    detail: str


class TopValue(BaseModel):
    """Most frequent categorical/string value entry."""

    value: str
    count: int


class ColumnProfile(BaseModel):
    """Statistical and structural profile for a single dataset column."""

    name: str
    dtype: str
    inferred_type: Literal["numeric", "datetime", "boolean", "categorical", "string"]
    missing_count: int
    missing_pct: float
    unique_count: int
    sample_values: List[Any] = Field(default_factory=list)
    mean: Optional[float] = None
    median: Optional[float] = None
    std: Optional[float] = None
    min: Optional[Any] = None
    max: Optional[Any] = None
    q25: Optional[float] = None
    q75: Optional[float] = None
    mode: Optional[Any] = None
    top_values: List[TopValue] = Field(default_factory=list)


class DataQualitySummary(BaseModel):
    """Aggregate data quality assessment for a dataset."""

    status: Literal["passed", "needs_review"]
    total_cells: int
    missing_cells: int
    missing_pct: float
    duplicate_rows: int
    duplicate_pct: float
    empty_columns: List[str] = Field(default_factory=list)
    constant_columns: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class DatasetProfile(BaseModel):
    """Full automated dataset profile stored and served by the backend."""

    dataset_id: str
    filename: str
    file_size_bytes: int
    row_count: int
    column_count: int
    encoding: str
    delimiter: str
    type_breakdown: Dict[str, int]
    quality: DataQualitySummary
    columns: List[ColumnProfile]
    created_at: str


class DatasetSummary(BaseModel):
    """Compact dataset metadata for listing and header context."""

    id: str
    filename: str
    file_size_bytes: int
    row_count: int
    column_count: int
    missing_cells: int = 0
    missing_pct: float = 0.0
    duplicate_rows: int = 0
    quality_status: Literal["passed", "needs_review"] = "passed"
    created_at: str


class DatasetUploadResponse(BaseModel):
    """Response returned after validating, storing, and profiling a CSV upload."""

    dataset: DatasetSummary
    validation_checks: List[ValidationCheck]
    profile: DatasetProfile


class CsvValidationResponse(BaseModel):
    """Dry-run validation result for verifying CSV structure before upload."""

    valid: bool
    filename: str
    file_size_bytes: int
    row_count: int
    column_count: int
    encoding: str
    delimiter: str
    type_breakdown: Dict[str, int]
    validation_checks: List[ValidationCheck]


class DatasetListResponse(BaseModel):
    """List of uploaded datasets."""

    datasets: List[DatasetSummary]
    total: int


class DatasetPreviewResponse(BaseModel):
    """Paginated tabular preview of dataset rows."""

    dataset_id: str
    filename: str
    total_rows: int
    total_columns: int
    offset: int
    limit: int
    columns: List[str]
    rows: List[Dict[str, Any]]
