"""Pydantic schemas for AI-powered dataset reports, selected workspace operations, and PDF export."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.analysis import ChartPayload, MetricItem

ReportSectionKey = Literal[
    "executive_summary",
    "dataset_overview",
    "exploratory_data_analysis",
    "analysis_results",
    "visualizations",
    "key_insights",
    "data_quality",
    "conclusion_recommendations",
]

ALL_REPORT_SECTIONS: List[ReportSectionKey] = [
    "executive_summary",
    "dataset_overview",
    "exploratory_data_analysis",
    "analysis_results",
    "visualizations",
    "key_insights",
    "data_quality",
    "conclusion_recommendations",
]


class ReportFinding(BaseModel):
    """Single key insight or finding grounded in computed dataset/analysis facts."""

    category: str
    title: str
    detail: str
    tone: Literal["primary", "secondary", "success", "warning", "error"] = "primary"


class WorkspaceOperationSummary(BaseModel):
    """Selectable AI Workspace operation associated with a dataset."""

    analysis_id: str
    operation_title: str
    question: str
    description: str
    analysis_type: str
    status: str
    validation_status: str
    conversation_id: Optional[str] = None
    conversation_title: Optional[str] = None
    has_result: bool = False
    has_chart: bool = False
    created_at: str


class DatasetOperationsResponse(BaseModel):
    """Available AI Workspace operations for a specific dataset."""

    dataset_id: str
    filename: str
    operations: List[WorkspaceOperationSummary] = Field(default_factory=list)
    total: int


class DatasetColumnOverview(BaseModel):
    """Compact column overview entry for Section 2."""

    name: str
    dtype: str
    inferred_type: str
    missing_count: int
    missing_pct: float
    unique_count: int


class DatasetOverviewSection(BaseModel):
    """Section 2: Dataset Overview payload."""

    dataset_id: str
    filename: str
    file_size_bytes: int
    row_count: int
    column_count: int
    encoding: str
    delimiter: str
    created_at: str
    type_breakdown: Dict[str, int] = Field(default_factory=dict)
    missing_cells: int = 0
    missing_pct: float = 0.0
    duplicate_rows: int = 0
    duplicate_pct: float = 0.0
    columns: List[DatasetColumnOverview] = Field(default_factory=list)


class NumericStatRow(BaseModel):
    """Section 3: Numeric exploratory statistic row."""

    column: str
    count: int
    mean: Optional[float] = None
    median: Optional[float] = None
    mode: Optional[Any] = None
    min: Optional[Any] = None
    max: Optional[Any] = None
    std: Optional[float] = None
    q25: Optional[float] = None
    q75: Optional[float] = None
    outlier_count: int = 0


class CategoricalStatRow(BaseModel):
    """Section 3: Categorical/string exploratory distribution row."""

    column: str
    inferred_type: str
    unique_count: int
    mode: Optional[Any] = None
    top_values: List[Dict[str, Any]] = Field(default_factory=list)


class ExploratoryDataAnalysisSection(BaseModel):
    """Section 3: Exploratory Data Analysis payload."""

    numeric_stats: List[NumericStatRow] = Field(default_factory=list)
    categorical_stats: List[CategoricalStatRow] = Field(default_factory=list)
    datetime_ranges: List[Dict[str, Any]] = Field(default_factory=list)
    outlier_observations: List[str] = Field(default_factory=list)


class SelectedOperationReportItem(BaseModel):
    """Single selected AI Workspace operation included in Section 4."""

    analysis_id: str
    operation_title: str
    question: str
    analysis_type: str
    status: str
    validation_status: str
    verified: bool = False
    result_summary: str
    metrics: List[MetricItem] = Field(default_factory=list)
    columns: List[str] = Field(default_factory=list)
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    chart: Optional[ChartPayload] = None
    explanation: str
    created_at: str


class AnalysisResultsSection(BaseModel):
    """Section 4: Analysis Results and Selected AI Workspace Operations."""

    selected_operations: List[SelectedOperationReportItem] = Field(default_factory=list)
    total_available_operations: int = 0
    empty_message: Optional[str] = None


class ReportVisualizationItem(BaseModel):
    """Single dataset chart included in Section 5."""

    analysis_id: str
    title: str
    chart_type: str
    columns_used: List[str] = Field(default_factory=list)
    explanation: str
    chart: ChartPayload


class VisualizationsSection(BaseModel):
    """Section 5: Visualizations retrieved from existing dataset analyses."""

    charts: List[ReportVisualizationItem] = Field(default_factory=list)
    empty_message: Optional[str] = None


class DataQualitySection(BaseModel):
    """Section 7: Data Quality and Cleaning Summary."""

    quality_status: str
    total_cells: int
    missing_cells: int
    missing_pct: float
    duplicate_rows: int
    duplicate_pct: float
    empty_columns: List[str] = Field(default_factory=list)
    constant_columns: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    cleaning_performed: bool = False
    cleaning_operations: List[str] = Field(default_factory=list)
    records_before_cleaning: int
    records_after_cleaning: int
    cleaning_summary: str


class ConclusionSection(BaseModel):
    """Section 8: Conclusion and Recommendations."""

    overall_conclusion: str
    observations: List[str] = Field(default_factory=list)
    data_supported_recommendations: List[str] = Field(default_factory=list)
    general_suggestions: List[str] = Field(default_factory=list)


class ReportMetadata(BaseModel):
    """Metadata block describing dataset provenance, verification state, and export options."""

    report_code: str
    dataset_id: str
    dataset_filename: str
    total_dataset_rows: int
    total_dataset_columns: int
    filtered_row_count: int = 0
    returned_row_count: int = 0
    analysis_type: str = "dataset_report"
    chart_type: Optional[str] = None
    validation_status: Literal["passed", "needs_review", "failed", "pending"] = "passed"
    verified: bool = True
    checks_passed: int = 0
    checks_total: int = 0
    selected_operations_count: int = 0
    visualizations_count: int = 0
    author: str
    generated_at: str
    narrative_source: Literal["gemini", "deterministic"] = "deterministic"
    export_formats: List[str] = Field(
        default_factory=lambda: ["PDF", "Markdown", "CSV", "JSON"]
    )


class ReportResponse(BaseModel):
    """Full structured business intelligence report persisted in SQLite and exported to PDF."""

    id: str
    dataset_id: str
    analysis_id: Optional[str] = None
    dataset_filename: str
    question: str = ""
    title: str
    status: str = "ready"
    format: str = "pdf"
    selected_sections: List[ReportSectionKey] = Field(
        default_factory=lambda: list(ALL_REPORT_SECTIONS)
    )
    selected_operation_ids: List[str] = Field(default_factory=list)
    pdf_available: bool = False
    executive_summary: Optional[str] = None
    dataset_overview: Optional[DatasetOverviewSection] = None
    exploratory_data_analysis: Optional[ExploratoryDataAnalysisSection] = None
    analysis_results: Optional[AnalysisResultsSection] = None
    visualizations: Optional[VisualizationsSection] = None
    key_insights: List[ReportFinding] = Field(default_factory=list)
    data_quality: Optional[DataQualitySection] = None
    conclusion_recommendations: Optional[ConclusionSection] = None
    # Compatibility & summary helpers
    summary: str = ""
    findings: List[ReportFinding] = Field(default_factory=list)
    validation_summary: str = ""
    discrepancies: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    metrics: List[MetricItem] = Field(default_factory=list)
    columns: List[str] = Field(default_factory=list)
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    chart: Optional[ChartPayload] = None
    markdown_content: str = ""
    metadata: ReportMetadata
    created_at: str


class ReportListItem(BaseModel):
    """Lightweight summary of a persisted report for Report History."""

    id: str
    dataset_id: str
    analysis_id: Optional[str] = None
    dataset_filename: str
    question: str = ""
    title: str
    format: str
    status: str = "ready"
    validation_status: str = "passed"
    selected_sections: List[str] = Field(default_factory=list)
    selected_operations_count: int = 0
    pdf_available: bool = False
    created_at: str


class ReportListResponse(BaseModel):
    """List of persisted analytical reports."""

    reports: List[ReportListItem] = Field(default_factory=list)
    total: int


class GenerateDatasetReportRequest(BaseModel):
    """Request payload for generating a customizable dataset report."""

    title: Optional[str] = Field(default=None, max_length=200)
    author: Optional[str] = Field(default="Analytix AI Analyst", max_length=120)
    sections: Optional[List[ReportSectionKey]] = None
    selected_operation_ids: List[str] = Field(default_factory=list)


class GenerateReportRequest(BaseModel):
    """Optional parameters when creating or regenerating an analysis-linked report."""

    title: Optional[str] = Field(default=None, max_length=200)
    author: Optional[str] = Field(default="Analytix AI Analyst", max_length=120)
    regenerate: bool = False
    sections: Optional[List[ReportSectionKey]] = None
    selected_operation_ids: Optional[List[str]] = None


class DeleteReportResponse(BaseModel):
    """Confirmation payload after deleting a saved report."""

    deleted: bool
    report_id: str
