"""Pydantic schemas for Phase 3 natural-language query parsing, AI planning, and plan validation."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


AnalysisType = Literal[
    "metric",
    "aggregation",
    "ranking",
    "trend",
    "correlation",
    "distribution",
    "comparison",
    "records",
    "missing_values",
    "schema",
    "unsupported",
]

AggregationOperation = Literal[
    "mean",
    "median",
    "mode",
    "sum",
    "min",
    "max",
    "count",
    "nunique",
]

FilterOperator = Literal[
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "in",
    "is_null",
    "not_null",
]

TimeGranularity = Literal["day", "week", "month", "quarter", "year"]

ChartType = Literal[
    "kpi",
    "table",
    "bar",
    "line",
    "pie",
    "histogram",
    "scatter",
    "box",
]


class FilterCondition(BaseModel):
    """Single allow-listed filter condition applied before aggregation."""

    column: str = Field(..., min_length=1)
    operator: FilterOperator
    value: Optional[Any] = None


class AggregationSpec(BaseModel):
    """Single deterministic aggregation operation on a dataset column."""

    column: str = Field(..., min_length=1)
    operation: AggregationOperation
    alias: Optional[str] = None


class SortSpec(BaseModel):
    """Sorting specification for grouped or ranked outputs."""

    by: str = Field(..., min_length=1)
    direction: Literal["asc", "desc"] = "desc"


class AnalysisPlan(BaseModel):
    """Structured JSON analysis plan produced by Gemini and validated before execution."""

    supported: bool
    unsupported_reason: Optional[str] = None
    intent_summary: str = Field(..., min_length=1)
    analysis_type: AnalysisType
    required_columns: List[str] = Field(default_factory=list)
    selected_columns: List[str] = Field(default_factory=list)
    filters: List[FilterCondition] = Field(default_factory=list)
    group_by: List[str] = Field(default_factory=list)
    time_column: Optional[str] = None
    time_granularity: Optional[TimeGranularity] = None
    aggregations: List[AggregationSpec] = Field(default_factory=list)
    correlation_columns: List[str] = Field(default_factory=list)
    sort: Optional[SortSpec] = None
    limit: Optional[int] = Field(default=None, ge=1, le=500)
    recommended_chart: ChartType = "table"
    steps: List[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_null_defaults(cls, data: Any) -> Any:
        """Convert explicit JSON nulls from LLM output into safe schema defaults."""
        if not isinstance(data, dict):
            return data
        coerced = dict(data)
        for list_field in (
            "required_columns",
            "selected_columns",
            "filters",
            "group_by",
            "aggregations",
            "correlation_columns",
            "steps",
        ):
            if coerced.get(list_field) is None:
                coerced[list_field] = []
        if coerced.get("recommended_chart") is None:
            coerced["recommended_chart"] = "table"
        if not coerced.get("intent_summary") and coerced.get("unsupported_reason"):
            coerced["intent_summary"] = str(coerced["unsupported_reason"])
        return coerced


class PlanValidationCheck(BaseModel):
    """Individual deterministic validation check on an AI-generated analysis plan."""

    name: str
    passed: bool
    detail: str


class PlanValidationResult(BaseModel):
    """Aggregate validation outcome for an AnalysisPlan against a dataset profile."""

    valid: bool
    status: Literal["valid", "unsupported", "invalid"]
    checks: List[PlanValidationCheck] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class QueryParseResult(BaseModel):
    """Preprocessed natural-language query metadata extracted deterministically."""

    cleaned_question: str
    detected_intents: List[str] = Field(default_factory=list)
    matched_columns: List[str] = Field(default_factory=list)
    requested_limit: Optional[int] = None
    time_granularity_hint: Optional[TimeGranularity] = None


class DatasetQueryRequest(BaseModel):
    """Request payload for submitting a natural-language question about a dataset."""

    question: str = Field(..., min_length=2, max_length=1000)
    conversation_id: Optional[str] = None


class SuggestedQuestionsResponse(BaseModel):
    """Dataset-grounded suggested natural-language questions."""

    dataset_id: str
    filename: str
    suggestions: List[str]


class MetricItem(BaseModel):
    """Single deterministic scalar metric produced by the Python analysis engine."""

    label: str
    column: str
    operation: str
    value: Any = None
    formatted_value: Optional[str] = None


class CorrelationSummary(BaseModel):
    """Summary of Pearson correlation computed between two numeric columns."""

    column_x: str
    column_y: str
    pearson_r: Optional[float] = None
    sample_count: int
    strength_label: str


class BoxPlotStat(BaseModel):
    """Five-number summary and fence outliers computed for box plot visualizations."""

    label: str
    count: int
    min: float
    q1: float
    median: float
    q3: float
    max: float
    mean: Optional[float] = None
    lower_fence: float
    upper_fence: float
    outliers: List[float] = Field(default_factory=list)


class InsightItem(BaseModel):
    """Single analytical insight strictly grounded in computed and validated results."""

    category: str
    title: str
    detail: str
    tone: Literal["primary", "secondary", "success", "warning", "error"] = "primary"


class ExecutionResult(BaseModel):
    """Structured Pandas/NumPy computation output for an approved AnalysisPlan."""

    executed: bool = True
    result_type: Literal[
        "scalar",
        "table",
        "correlation",
        "distribution",
        "records",
        "missing_values",
        "schema",
        "empty",
    ]
    total_input_rows: int
    filtered_row_count: int
    returned_row_count: int
    truncated: bool = False
    execution_time_ms: float
    metrics: List[MetricItem] = Field(default_factory=list)
    columns: List[str] = Field(default_factory=list)
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    correlation: Optional[CorrelationSummary] = None
    box_stats: List[BoxPlotStat] = Field(default_factory=list)
    operations_executed: List[str] = Field(default_factory=list)


class ChartPayload(BaseModel):
    """Structured Plotly chart specification and insights derived from validated results."""

    chart_type: ChartType
    title: str
    x_key: Optional[str] = None
    y_keys: List[str] = Field(default_factory=list)
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    series: List[Dict[str, Any]] = Field(default_factory=list)
    available_chart_types: List[ChartType] = Field(default_factory=list)
    plotly: Optional[Dict[str, Any]] = None
    insights: List[InsightItem] = Field(default_factory=list)
    validation_gate: Literal["passed", "needs_review", "failed", "pending"] = "pending"


class ValidationCheckDetail(BaseModel):
    """Single independent cross-check performed on computed results."""

    name: str
    passed: bool
    status: Literal["passed", "warning", "failed"]
    expected: Optional[Any] = None
    actual: Optional[Any] = None
    detail: str


class ResultValidationReport(BaseModel):
    """Independent validation report verifying row counts, aggregations, ranking, and finiteness."""

    analysis_id: str
    validation_status: Literal["passed", "needs_review", "failed", "pending"]
    verified: bool
    checks_passed: int
    checks_total: int
    checks: List[ValidationCheckDetail] = Field(default_factory=list)
    discrepancies: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    validated_at: str


class AnalysisPlanResponse(BaseModel):
    """Persisted response containing parsed query, structured plan, validation, and computed results."""

    analysis_id: str
    dataset_id: str
    conversation_id: Optional[str] = None
    dataset_filename: str
    question: str
    parsed_query: QueryParseResult
    plan: AnalysisPlan
    plan_validation: PlanValidationResult
    status: Literal["planned", "executed", "unsupported", "invalid_plan", "execution_failed"]
    validation_status: str = "pending"
    result: Optional[ExecutionResult] = None
    validation: Optional[ResultValidationReport] = None
    explanation: Optional[str] = None
    chart: Optional[ChartPayload] = None
    execution_error: Optional[str] = None
    planner_source: str
    created_at: str


class DatasetAnalysesResponse(BaseModel):
    """List of saved analyses for a specific dataset."""

    dataset_id: str
    analyses: List[AnalysisPlanResponse]
    total: int


class ConversationSummary(BaseModel):
    """Summary metadata for a single AI Analysis chat conversation."""

    id: str
    dataset_id: str
    title: str
    message_count: int = 0
    created_at: str
    updated_at: str


class DatasetConversationsResponse(BaseModel):
    """List of saved chat conversations for a specific dataset."""

    dataset_id: str
    conversations: List[ConversationSummary]
    total: int


class RenameConversationRequest(BaseModel):
    """Request payload for renaming a chat conversation."""

    title: str = Field(..., min_length=1, max_length=120)


class DeleteConversationResponse(BaseModel):
    """Confirmation payload after deleting a chat conversation."""

    deleted: bool
    conversation_id: str
