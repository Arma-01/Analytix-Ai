"""AI-assisted, strictly data-grounded dataset report service for Analytix AI."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
import pandas as pd

from app.config import Settings, get_settings
from app.schemas.analysis import (
    AnalysisPlan,
    ChartPayload,
    ExecutionResult,
    MetricItem,
    ResultValidationReport,
)
from app.schemas.report import (
    ALL_REPORT_SECTIONS,
    AnalysisResultsSection,
    CategoricalStatRow,
    ConclusionSection,
    DataQualitySection,
    DatasetColumnOverview,
    DatasetOverviewSection,
    ExploratoryDataAnalysisSection,
    NumericStatRow,
    ReportFinding,
    ReportMetadata,
    ReportResponse,
    ReportSectionKey,
    ReportVisualizationItem,
    SelectedOperationReportItem,
    VisualizationsSection,
    WorkspaceOperationSummary,
)
from app.services.profiling import read_stored_csv
from app.services.visualizer import (
    build_chart_payload,
    build_grounded_insights,
    build_result_explanation,
)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def _fmt_value(val: Any) -> str:
    """Format scalar values consistently for reports."""
    if val is None:
        return "N/A"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int):
        return f"{val:,}"
    if isinstance(val, float):
        if not math.isfinite(val):
            return "N/A"
        if abs(val) >= 1000 and float(val).is_integer():
            return f"{int(val):,}"
        return f"{val:,.4f}".rstrip("0").rstrip(".")
    return str(val)


def _md_cell(val: Any) -> str:
    text = _fmt_value(val)
    return text.replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def normalize_selected_sections(
    sections: Optional[Sequence[ReportSectionKey]],
) -> List[ReportSectionKey]:
    """Preserve canonical section ordering and fall back to all sections when None."""
    if sections is None:
        return list(ALL_REPORT_SECTIONS)
    requested = set(sections)
    return [sec for sec in ALL_REPORT_SECTIONS if sec in requested]


def derive_default_dataset_report_title(filename: str, selected_count: int = 0) -> str:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip() or filename
    if selected_count > 0:
        return f"{stem} — Analytical Intelligence Report ({selected_count} Operations)"[:180]
    return f"{stem} — Dataset Analytical Report"[:180]


def derive_default_report_title(plan: AnalysisPlan, question: str) -> str:
    candidate = (plan.intent_summary or "").strip().rstrip(".")
    if candidate and len(candidate) >= 6:
        return candidate[:180]
    cleaned_q = " ".join((question or "").split()).strip().rstrip("?")
    if cleaned_q:
        return f"Analytical Report: {cleaned_q}"[:180]
    return "Analytical Intelligence Report"


def extract_author_from_markdown(markdown_text: Optional[str], fallback: str = "Analytix AI Analyst") -> str:
    if not markdown_text:
        return fallback
    match = re.search(r"^\-\s+\*\*Author:\*\*\s*(.+)$", markdown_text, flags=re.MULTILINE)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return fallback


def _safe_json_loads(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _compute_numeric_outliers(
    profile: Dict[str, Any],
    csv_path: Optional[Path],
) -> Dict[str, int]:
    """Compute exact 1.5xIQR outlier counts from the stored CSV for numeric columns."""
    counts: Dict[str, int] = {}
    if csv_path is None or not csv_path.exists():
        return counts

    numeric_cols = [
        col for col in profile.get("columns", []) if col.get("inferred_type") == "numeric"
    ]
    if not numeric_cols:
        return counts

    try:
        df = read_stored_csv(
            csv_path,
            encoding=profile.get("encoding") or "utf-8-sig",
            delimiter=profile.get("delimiter") or ",",
        )
    except Exception:
        return counts

    for col in numeric_cols:
        name = col.get("name")
        if not name or name not in df.columns:
            continue
        series = pd.to_numeric(df[name], errors="coerce").dropna()
        if len(series) < 4:
            counts[name] = 0
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        counts[name] = int(((series < lower) | (series > upper)).sum())

    return counts


def build_workspace_operations(
    analysis_rows: Sequence[Dict[str, Any]],
    conversation_titles: Dict[str, str],
) -> List[WorkspaceOperationSummary]:
    """Build selectable operation entries from persisted dataset analyses."""
    operations: List[WorkspaceOperationSummary] = []

    for row in analysis_rows:
        envelope = _safe_json_loads(row.get("plan_json"))
        if not envelope or not isinstance(envelope.get("plan"), dict):
            continue
        plan_dict = envelope["plan"]
        analysis_type = str(plan_dict.get("analysis_type") or "metric")
        intent = str(plan_dict.get("intent_summary") or "").strip()
        question = str(row.get("question") or "").strip()
        op_title = intent or question or "Analysis Operation"
        if len(op_title) > 90:
            op_title = op_title[:87].rstrip() + "..."

        has_result = bool(row.get("result_json"))
        status_val = str(envelope.get("status") or ("executed" if has_result else "planned"))
        if status_val == "planned" and has_result:
            status_val = "executed"
        val_status = str(row.get("validation_status") or "pending")

        chart_dict = _safe_json_loads(row.get("chart_json"))
        has_chart = bool(
            chart_dict
            and chart_dict.get("chart_type") not in (None, "kpi", "table")
            and (chart_dict.get("plotly") or chart_dict.get("validation_gate") == "failed")
        )

        conv_id = row.get("conversation_id")
        conv_title = conversation_titles.get(conv_id) if conv_id else None
        desc_parts = [analysis_type.replace("_", " ").title(), f"Validation: {val_status.replace('_', ' ')}"]
        if conv_title:
            desc_parts.append(f"Session: {conv_title[:32]}")

        operations.append(
            WorkspaceOperationSummary(
                analysis_id=str(row["id"]),
                operation_title=op_title,
                question=question,
                description=" • ".join(desc_parts),
                analysis_type=analysis_type,
                status=status_val,
                validation_status=val_status,
                conversation_id=conv_id,
                conversation_title=conv_title,
                has_result=has_result,
                has_chart=has_chart,
                created_at=str(row.get("created_at") or ""),
            )
        )

    return operations


def build_dataset_overview_section(profile: Dict[str, Any]) -> DatasetOverviewSection:
    """Section 2: Build Dataset Overview strictly from automated profiling data."""
    quality = profile.get("quality") or {}
    columns = [
        DatasetColumnOverview(
            name=str(col.get("name", "")),
            dtype=str(col.get("dtype", "")),
            inferred_type=str(col.get("inferred_type", "string")),
            missing_count=int(col.get("missing_count", 0)),
            missing_pct=float(col.get("missing_pct", 0.0)),
            unique_count=int(col.get("unique_count", 0)),
        )
        for col in profile.get("columns", [])
    ]
    return DatasetOverviewSection(
        dataset_id=str(profile.get("dataset_id", "")),
        filename=str(profile.get("filename", "")),
        file_size_bytes=int(profile.get("file_size_bytes", 0)),
        row_count=int(profile.get("row_count", 0)),
        column_count=int(profile.get("column_count", 0)),
        encoding=str(profile.get("encoding", "utf-8")),
        delimiter=str(profile.get("delimiter", ",")),
        created_at=str(profile.get("created_at", "")),
        type_breakdown=dict(profile.get("type_breakdown") or {}),
        missing_cells=int(quality.get("missing_cells", 0)),
        missing_pct=float(quality.get("missing_pct", 0.0)),
        duplicate_rows=int(quality.get("duplicate_rows", 0)),
        duplicate_pct=float(quality.get("duplicate_pct", 0.0)),
        columns=columns,
    )


def build_eda_section(
    profile: Dict[str, Any],
    csv_path: Optional[Path] = None,
) -> ExploratoryDataAnalysisSection:
    """Section 3: Build Exploratory Data Analysis from profile metrics and IQR outlier checks."""
    row_count = int(profile.get("row_count", 0))
    outlier_counts = _compute_numeric_outliers(profile, csv_path)

    numeric_stats: List[NumericStatRow] = []
    categorical_stats: List[CategoricalStatRow] = []
    datetime_ranges: List[Dict[str, Any]] = []
    outlier_observations: List[str] = []

    for col in profile.get("columns", []):
        name = str(col.get("name", ""))
        inferred = str(col.get("inferred_type", "string"))
        missing = int(col.get("missing_count", 0))
        non_null_count = max(0, row_count - missing)

        if inferred == "numeric":
            out_cnt = int(outlier_counts.get(name, 0))
            numeric_stats.append(
                NumericStatRow(
                    column=name,
                    count=non_null_count,
                    mean=col.get("mean"),
                    median=col.get("median"),
                    mode=col.get("mode"),
                    min=col.get("min"),
                    max=col.get("max"),
                    std=col.get("std"),
                    q25=col.get("q25"),
                    q75=col.get("q75"),
                    outlier_count=out_cnt,
                )
            )
            if out_cnt > 0:
                outlier_observations.append(
                    f"Column '{name}' contains {out_cnt:,} outlier value(s) outside the 1.5×IQR fence "
                    f"(Q25 = {_fmt_value(col.get('q25'))}, Q75 = {_fmt_value(col.get('q75'))})."
                )
        elif inferred == "datetime":
            datetime_ranges.append(
                {
                    "column": name,
                    "min": col.get("min"),
                    "max": col.get("max"),
                    "unique_count": int(col.get("unique_count", 0)),
                }
            )
        else:
            categorical_stats.append(
                CategoricalStatRow(
                    column=name,
                    inferred_type=inferred,
                    unique_count=int(col.get("unique_count", 0)),
                    mode=col.get("mode"),
                    top_values=list(col.get("top_values") or []),
                )
            )

    if numeric_stats and not outlier_observations:
        outlier_observations.append(
            "No extreme numeric outliers were flagged under the 1.5×IQR fence check across numeric columns."
        )

    return ExploratoryDataAnalysisSection(
        numeric_stats=numeric_stats,
        categorical_stats=categorical_stats,
        datetime_ranges=datetime_ranges,
        outlier_observations=outlier_observations,
    )


def build_data_quality_section(profile: Dict[str, Any]) -> DataQualitySection:
    """Section 7: Build Data Quality and Cleaning Summary without inventing cleaning activity."""
    quality = profile.get("quality") or {}
    row_count = int(profile.get("row_count", 0))
    missing_cells = int(quality.get("missing_cells", 0))
    missing_pct = float(quality.get("missing_pct", 0.0))
    duplicate_rows = int(quality.get("duplicate_rows", 0))
    duplicate_pct = float(quality.get("duplicate_pct", 0.0))
    warnings = list(quality.get("warnings") or [])

    cleaning_summary = (
        f"No row-mutating data cleaning operations have been performed on this dataset; "
        f"all {row_count:,} uploaded record(s) remain unmodified. "
        f"Profiling detected {missing_cells:,} missing cell(s) ({missing_pct:.2f}%) and "
        f"{duplicate_rows:,} duplicate row(s) ({duplicate_pct:.2f}%)."
    )

    return DataQualitySection(
        quality_status=str(quality.get("status") or ("needs_review" if warnings else "passed")),
        total_cells=int(quality.get("total_cells", row_count * int(profile.get("column_count", 0)))),
        missing_cells=missing_cells,
        missing_pct=missing_pct,
        duplicate_rows=duplicate_rows,
        duplicate_pct=duplicate_pct,
        empty_columns=list(quality.get("empty_columns") or []),
        constant_columns=list(quality.get("constant_columns") or []),
        warnings=warnings,
        cleaning_performed=False,
        cleaning_operations=[],
        records_before_cleaning=row_count,
        records_after_cleaning=row_count,
        cleaning_summary=cleaning_summary,
    )


def _summarize_operation_result(
    plan: AnalysisPlan,
    result: Optional[ExecutionResult],
    status: str,
) -> str:
    if result is None:
        return f"No computed result available (analysis status: {status})."
    if result.result_type == "empty":
        return f"Query executed cleanly over {result.total_input_rows:,} rows, but 0 rows matched the applied filters."
    if result.metrics:
        metric_strs = [
            f"{m.label} = {m.formatted_value or _fmt_value(m.value)}"
            for m in result.metrics[:4]
        ]
        return "; ".join(metric_strs)
    if result.correlation:
        c = result.correlation
        return (
            f"Pearson correlation between {c.column_x} and {c.column_y}: "
            f"r = {_fmt_value(c.pearson_r)} ({c.strength_label}, n = {c.sample_count:,})."
        )
    if result.box_stats:
        first = result.box_stats[0]
        return (
            f"Distribution summary for {first.label}: median = {_fmt_value(first.median)}, "
            f"Q1 = {_fmt_value(first.q1)}, Q3 = {_fmt_value(first.q3)}, "
            f"outliers = {len(first.outliers):,}."
        )
    if result.rows:
        return (
            f"Returned {result.returned_row_count:,} row(s) across {len(result.columns)} column(s) "
            f"from {result.filtered_row_count:,} filtered record(s)."
        )
    return f"Executed {plan.analysis_type} analysis over {result.filtered_row_count:,} rows."


def _parse_operation_row(row: Dict[str, Any]) -> Optional[Tuple[SelectedOperationReportItem, Optional[ReportVisualizationItem], Optional[ResultValidationReport]]]:
    envelope = _safe_json_loads(row.get("plan_json"))
    if not envelope or not isinstance(envelope.get("plan"), dict):
        return None
    plan = AnalysisPlan.model_validate(envelope["plan"])
    status_val = str(envelope.get("status") or "planned")

    result = (
        ExecutionResult.model_validate(json.loads(row["result_json"]))
        if row.get("result_json")
        else None
    )
    if status_val == "planned" and result is not None:
        status_val = "executed"

    validation = (
        ResultValidationReport.model_validate(json.loads(row["validation_json"]))
        if row.get("validation_json")
        else None
    )

    chart: Optional[ChartPayload] = None
    if row.get("chart_json"):
        chart = ChartPayload.model_validate(json.loads(row["chart_json"]))
    elif result is not None:
        chart = build_chart_payload(plan, result, validation=validation)

    question = str(row.get("question") or "")
    explanation = str(row.get("insight_text") or "").strip()
    if not explanation and result is not None:
        explanation = build_result_explanation(question, plan, result, validation)
    elif not explanation:
        explanation = (
            plan.unsupported_reason
            if not plan.supported and plan.unsupported_reason
            else f"Planned {plan.analysis_type} operation without executed results."
        )

    val_status = validation.validation_status if validation else str(row.get("validation_status") or "pending")
    verified = bool(validation and validation.verified and val_status == "passed")
    op_title = (plan.intent_summary or question or "Analysis Operation").strip()

    op_item = SelectedOperationReportItem(
        analysis_id=str(row["id"]),
        operation_title=op_title,
        question=question,
        analysis_type=plan.analysis_type,
        status=status_val,
        validation_status=val_status,
        verified=verified,
        result_summary=_summarize_operation_result(plan, result, status_val),
        metrics=list(result.metrics) if result else [],
        columns=list(result.columns) if result else [],
        rows=list(result.rows) if result else [],
        chart=chart if (chart and chart.chart_type not in ("kpi", "table") and chart.validation_gate != "failed") else None,
        explanation=explanation,
        created_at=str(row.get("created_at") or ""),
    )

    vis_item: Optional[ReportVisualizationItem] = None
    if (
        result is not None
        and chart is not None
        and chart.chart_type not in ("kpi", "table")
        and chart.validation_gate != "failed"
        and chart.plotly is not None
    ):
        cols_used = list(plan.required_columns) or list(result.columns)
        vis_item = ReportVisualizationItem(
            analysis_id=str(row["id"]),
            title=chart.title or op_title,
            chart_type=chart.chart_type,
            columns_used=cols_used,
            explanation=explanation,
            chart=chart,
        )

    return op_item, vis_item, validation


def _chart_signature(item: ReportVisualizationItem) -> str:
    c = item.chart
    return "::".join(
        [
            c.chart_type,
            c.x_key or "",
            ",".join(c.y_keys or []),
            json.dumps(c.series or [], sort_keys=True),
        ]
    )


def _deterministic_narrative(
    *,
    overview: DatasetOverviewSection,
    eda: ExploratoryDataAnalysisSection,
    quality: DataQualitySection,
    selected_ops: List[SelectedOperationReportItem],
    visualizations: List[ReportVisualizationItem],
    all_validations: List[ResultValidationReport],
) -> Dict[str, Any]:
    """Build strictly data-grounded executive summary, insights, and recommendations in Python."""
    numeric_cols = [s for s in eda.numeric_stats]
    cat_cols = [s for s in eda.categorical_stats]

    summary_parts = [
        f"This report analyzes {overview.filename}, containing {overview.row_count:,} record(s) across "
        f"{overview.column_count} column(s) ({overview.type_breakdown.get('numeric', 0)} numeric, "
        f"{overview.type_breakdown.get('categorical', 0)} categorical, "
        f"{overview.type_breakdown.get('datetime', 0)} datetime)."
    ]
    if quality.missing_cells == 0 and quality.duplicate_rows == 0:
        summary_parts.append("No missing cells or duplicate rows were detected during automated profiling.")
    else:
        summary_parts.append(
            f"Data profiling flagged {quality.missing_cells:,} missing cell(s) ({quality.missing_pct:.2f}%) "
            f"and {quality.duplicate_rows:,} duplicate row(s) ({quality.duplicate_pct:.2f}%)."
        )

    if selected_ops:
        verified_cnt = sum(1 for op in selected_ops if op.verified)
        summary_parts.append(
            f"{len(selected_ops)} selected AI Workspace operation(s) are included "
            f"({verified_cnt} independently verified) alongside {len(visualizations)} saved visualization(s)."
        )
    else:
        summary_parts.append(
            f"No specific AI Workspace operations were selected for inclusion; "
            f"all exploratory metrics reflect the full dataset profile."
        )

    insights: List[ReportFinding] = []
    seen_titles = set()

    # Insights from selected executed operations first
    for op in selected_ops[:5]:
        tone: Any = "success" if op.verified else ("error" if op.validation_status == "failed" else "primary")
        title = op.operation_title
        if title not in seen_titles:
            seen_titles.add(title)
            insights.append(
                ReportFinding(
                    category=f"Analysis ({op.analysis_type})",
                    title=title,
                    detail=f"{op.result_summary} {op.explanation}".strip(),
                    tone=tone,
                )
            )

    # Insights from numeric EDA
    for ns in numeric_cols[:3]:
        title = f"{ns.column}: mean {_fmt_value(ns.mean)}, median {_fmt_value(ns.median)}"
        if title not in seen_titles:
            seen_titles.add(title)
            insights.append(
                ReportFinding(
                    category="Numeric Distribution",
                    title=title,
                    detail=(
                        f"Values span from {_fmt_value(ns.min)} to {_fmt_value(ns.max)} "
                        f"(std = {_fmt_value(ns.std)}) with {ns.outlier_count:,} IQR outlier(s)."
                    ),
                    tone="secondary" if ns.outlier_count > 0 else "primary",
                )
            )

    # Insights from top categorical columns
    for cs in cat_cols[:2]:
        if cs.top_values:
            top = cs.top_values[0]
            title = f"Top '{cs.column}' category: {top.get('value')}"
            if title not in seen_titles:
                seen_titles.add(title)
                insights.append(
                    ReportFinding(
                        category="Category Concentration",
                        title=title,
                        detail=(
                            f"Appears {int(top.get('count', 0)):,} time(s) across "
                            f"{cs.unique_count:,} distinct value(s) in '{cs.column}'."
                        ),
                        tone="primary",
                    )
                )

    if quality.warnings:
        insights.append(
            ReportFinding(
                category="Data Quality",
                title=f"{len(quality.warnings)} profiling quality warning(s) noted",
                detail="; ".join(quality.warnings[:3]),
                tone="warning",
            )
        )

    # Observations & recommendations
    observations: List[str] = [
        f"Dataset '{overview.filename}' comprises {overview.row_count:,} rows and {overview.column_count} columns with {quality.missing_pct:.2f}% missingness.",
    ]
    if numeric_cols:
        outlier_cols = [ns.column for ns in numeric_cols if ns.outlier_count > 0]
        if outlier_cols:
            observations.append(
                f"Statistical outliers (1.5×IQR) were observed in: {', '.join(outlier_cols)}."
            )
    if selected_ops:
        observations.append(
            f"Included {len(selected_ops)} workspace operation(s): "
            + ", ".join(op.operation_title for op in selected_ops[:4])
            + ("..." if len(selected_ops) > 4 else ".")
        )

    data_recs: List[str] = []
    if quality.missing_cells > 0:
        cols_with_nulls = [c.name for c in overview.columns if c.missing_count > 0]
        data_recs.append(
            f"Address {quality.missing_cells:,} missing value(s) across {', '.join(cols_with_nulls[:5])} "
            "before downstream modeling or reporting."
        )
    if quality.duplicate_rows > 0:
        data_recs.append(
            f"Inspect and deduplicate the {quality.duplicate_rows:,} duplicate record(s) identified in profiling."
        )
    if quality.empty_columns or quality.constant_columns:
        flagged = quality.empty_columns + quality.constant_columns
        data_recs.append(
            f"Review zero-information columns ({', '.join(flagged)}) for exclusion from analytical models."
        )
    failed_ops = [op for op in selected_ops if op.validation_status == "failed"]
    if failed_ops:
        data_recs.append(
            f"Re-verify {len(failed_ops)} operation(s) whose independent validation checks failed before sharing outputs."
        )
    if not data_recs:
        data_recs.append(
            "All profiled cells and selected operations passed quality checks; continue monitoring incoming CSV uploads with the same validation pipeline."
        )

    general_suggestions = [
        "Use segmented comparisons or time-series trend queries in the AI Workspace to inspect drivers behind top and bottom categories.",
        "Note that any correlation metrics indicate statistical association rather than causal impact; validate hypotheses with controlled experiments.",
    ]

    overall_conclusion = (
        f"Automated profiling and Python-computed analysis of {overview.filename} ({overview.row_count:,} rows) "
        f"provide a verified quantitative baseline across {len(numeric_cols)} numeric and {len(cat_cols)} categorical features. "
        + (
            f"Together with {len(selected_ops)} selected AI Workspace operation(s), these results highlight key distributions and data quality priorities."
            if selected_ops
            else "Select specific AI Workspace operations when generating future reports to embed targeted query results and visualizations."
        )
    )

    return {
        "executive_summary": " ".join(summary_parts),
        "key_insights": insights,
        "conclusion": overall_conclusion,
        "observations": observations,
        "data_supported_recommendations": data_recs,
        "general_suggestions": general_suggestions,
        "narrative_source": "deterministic",
    }


def _build_ai_narrative_if_configured(
    *,
    overview: DatasetOverviewSection,
    eda: ExploratoryDataAnalysisSection,
    quality: DataQualitySection,
    selected_ops: List[SelectedOperationReportItem],
    visualizations: List[ReportVisualizationItem],
    fallback: Dict[str, Any],
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Use Gemini API to author grounded Executive Summary, Key Insights, and Conclusion when configured."""
    cfg = settings or get_settings()
    if not cfg.gemini_configured:
        return fallback

    facts = {
        "dataset": {
            "filename": overview.filename,
            "row_count": overview.row_count,
            "column_count": overview.column_count,
            "type_breakdown": overview.type_breakdown,
            "missing_cells": overview.missing_cells,
            "missing_pct": overview.missing_pct,
            "duplicate_rows": overview.duplicate_rows,
        },
        "numeric_stats": [ns.model_dump() for ns in eda.numeric_stats[:12]],
        "categorical_stats": [cs.model_dump() for cs in eda.categorical_stats[:8]],
        "data_quality": {
            "status": quality.quality_status,
            "warnings": quality.warnings,
            "cleaning_performed": quality.cleaning_performed,
        },
        "selected_operations": [
            {
                "title": op.operation_title,
                "question": op.question,
                "analysis_type": op.analysis_type,
                "validation_status": op.validation_status,
                "verified": op.verified,
                "result_summary": op.result_summary,
                "explanation": op.explanation,
            }
            for op in selected_ops[:12]
        ],
        "visualizations_count": len(visualizations),
    }

    system_prompt = (
        "You are an executive Business Intelligence analyst writing sections of a formal data report.\n"
        "STRICT DATA INTEGRITY RULES:\n"
        "1. Use ONLY numbers, column names, and findings present in the provided computed_facts JSON.\n"
        "2. NEVER invent statistics, dates, cleaning actions, or percentages.\n"
        "3. NEVER claim causation from correlation.\n"
        "4. If any operation has verified=false or validation_status='failed', NEVER describe it as verified.\n"
        "5. Clearly separate data-supported recommendations from general analytical suggestions.\n"
        "Return ONLY valid JSON with keys: executive_summary (string), "
        "key_insights (array of {category, title, detail, tone} where tone is one of primary, secondary, success, warning, error), "
        "conclusion (string), observations (array of strings), "
        "data_supported_recommendations (array of strings), general_suggestions (array of strings)."
    )

    url = f"{GEMINI_API_BASE}/{cfg.gemini_model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({"computed_facts": facts})}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }

    try:
        with httpx.Client(timeout=12.0) as client:
            resp = client.post(
                url,
                headers={"x-goog-api-key": cfg.gemini_api_key.strip(), "Content-Type": "application/json"},
                json=body,
            )
            if resp.status_code != 200:
                return fallback
            raw_text = (
                resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            )
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict) or not parsed.get("executive_summary"):
                return fallback

            parsed_insights: List[ReportFinding] = []
            for item in (parsed.get("key_insights") or [])[:8]:
                if isinstance(item, dict) and item.get("title") and item.get("detail"):
                    tone = item.get("tone") if item.get("tone") in ("primary", "secondary", "success", "warning", "error") else "primary"
                    parsed_insights.append(
                        ReportFinding(
                            category=str(item.get("category") or "AI Insight"),
                            title=str(item["title"]),
                            detail=str(item["detail"]),
                            tone=tone,
                        )
                    )

            return {
                "executive_summary": str(parsed["executive_summary"]),
                "key_insights": parsed_insights or fallback["key_insights"],
                "conclusion": str(parsed.get("conclusion") or fallback["conclusion"]),
                "observations": [str(x) for x in (parsed.get("observations") or fallback["observations"])][:6],
                "data_supported_recommendations": [
                    str(x) for x in (parsed.get("data_supported_recommendations") or fallback["data_supported_recommendations"])
                ][:6],
                "general_suggestions": [
                    str(x) for x in (parsed.get("general_suggestions") or fallback["general_suggestions"])
                ][:5],
                "narrative_source": "gemini",
            }
    except Exception:
        return fallback


def build_dataset_report_markdown(report: ReportResponse) -> str:
    """Render all selected sections into a clean Markdown document."""
    selected = set(report.selected_sections)
    lines: List[str] = [
        f"# {report.title}",
        "",
        f"**Report ID:** `{report.metadata.report_code}`  ",
        f"**Generated:** {report.metadata.generated_at}  ",
        f"- **Author:** {report.metadata.author}",
        f"- **Dataset:** `{report.dataset_filename}` ({report.metadata.total_dataset_rows:,} rows × {report.metadata.total_dataset_columns} columns)",
        f"- **Validation Status:** `{report.metadata.validation_status}` (Verified: `{'Yes' if report.metadata.verified else 'No'}`)",
        "",
    ]

    if "executive_summary" in selected and report.executive_summary:
        lines.extend(["## 1. Executive Summary", "", report.executive_summary, ""])
        if report.validation_summary:
            lines.extend([f"> **Validation Disclosure:** {report.validation_summary}", ""])

    if "dataset_overview" in selected and report.dataset_overview:
        ov = report.dataset_overview
        lines.extend(
            [
                "## 2. Dataset Overview",
                "",
                f"- **Dataset Name:** `{ov.filename}`",
                f"- **Rows:** {ov.row_count:,}",
                f"- **Columns:** {ov.column_count}",
                f"- **Missing Values:** {ov.missing_cells:,} ({ov.missing_pct:.2f}%)",
                f"- **Duplicate Records:** {ov.duplicate_rows:,} ({ov.duplicate_pct:.2f}%)",
                f"- **Encoding / Delimiter:** `{ov.encoding}` / `{ov.delimiter}`",
                "",
                "| Column | Inferred Type | Dtype | Unique | Missing |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for col in ov.columns:
            lines.append(
                f"| {_md_cell(col.name)} | `{col.inferred_type}` | `{_md_cell(col.dtype)}` | "
                f"{col.unique_count:,} | {col.missing_count:,} ({col.missing_pct:.2f}%) |"
            )
        lines.append("")

    if "exploratory_data_analysis" in selected and report.exploratory_data_analysis:
        eda = report.exploratory_data_analysis
        lines.extend(["## 3. Exploratory Data Analysis", ""])
        if eda.numeric_stats:
            lines.extend(
                [
                    "### Numeric Statistics",
                    "",
                    "| Column | Mean | Median | Mode | Std Dev | Min | Max | Outliers |",
                    "| --- | --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for ns in eda.numeric_stats:
                lines.append(
                    f"| {_md_cell(ns.column)} | {_fmt_value(ns.mean)} | {_fmt_value(ns.median)} | "
                    f"{_md_cell(ns.mode)} | {_fmt_value(ns.std)} | {_fmt_value(ns.min)} | "
                    f"{_fmt_value(ns.max)} | {ns.outlier_count:,} |"
                )
            lines.append("")
        if eda.categorical_stats:
            lines.extend(["### Categorical Distributions", ""])
            for cs in eda.categorical_stats:
                top_str = ", ".join(
                    f"{tv.get('value')} ({int(tv.get('count', 0)):,})" for tv in cs.top_values[:3]
                ) or "N/A"
                lines.append(
                    f"- **`{cs.column}`** ({cs.inferred_type}, {cs.unique_count:,} unique, mode `{_fmt_value(cs.mode)}`): {top_str}"
                )
            lines.append("")

    if "analysis_results" in selected and report.analysis_results:
        lines.extend(["## 4. Analysis Results — Selected AI Workspace Operations", ""])
        if not report.analysis_results.selected_operations:
            lines.append(
                report.analysis_results.empty_message
                or "No AI Workspace operations were selected for this report."
            )
            lines.append("")
        else:
            for idx, op in enumerate(report.analysis_results.selected_operations, start=1):
                lines.extend(
                    [
                        f"### 4.{idx} {op.operation_title}",
                        "",
                        f"- **Original Query:** {op.question}",
                        f"- **Analysis Type:** `{op.analysis_type}`",
                        f"- **Validation:** `{op.validation_status}` ({'Verified' if op.verified else 'Not Verified'})",
                        f"- **Computed Result:** {op.result_summary}",
                        f"- **Explanation:** {op.explanation}",
                        "",
                    ]
                )
                if op.rows and op.columns:
                    lines.append("| " + " | ".join(_md_cell(c) for c in op.columns) + " |")
                    lines.append("| " + " | ".join("---" for _ in op.columns) + " |")
                    for r in op.rows[:25]:
                        lines.append("| " + " | ".join(_md_cell(r.get(c)) for c in op.columns) + " |")
                    lines.append("")

    if "visualizations" in selected and report.visualizations:
        lines.extend(["## 5. Visualizations", ""])
        if not report.visualizations.charts:
            lines.append(report.visualizations.empty_message or "No visualizations available.")
            lines.append("")
        else:
            for idx, v in enumerate(report.visualizations.charts, start=1):
                lines.extend(
                    [
                        f"### 5.{idx} {v.title}",
                        f"- **Chart Type:** `{v.chart_type}`",
                        f"- **Columns:** {', '.join(f'`{c}`' for c in v.columns_used) or 'N/A'}",
                        f"- **Explanation:** {v.explanation}",
                        "",
                    ]
                )

    if "key_insights" in selected and report.key_insights:
        lines.extend(["## 6. Key Insights", ""])
        for idx, ins in enumerate(report.key_insights, start=1):
            lines.append(f"{idx}. **[{ins.category}] {ins.title}** — {ins.detail}")
        lines.append("")

    if "data_quality" in selected and report.data_quality:
        dq = report.data_quality
        lines.extend(
            [
                "## 7. Data Quality and Cleaning Summary",
                "",
                dq.cleaning_summary,
                "",
                f"- **Records Before Cleaning:** {dq.records_before_cleaning:,}",
                f"- **Records After Cleaning:** {dq.records_after_cleaning:,}",
                "",
            ]
        )

    if "conclusion_recommendations" in selected and report.conclusion_recommendations:
        conc = report.conclusion_recommendations
        lines.extend(["## 8. Conclusion and Recommendations", "", conc.overall_conclusion, ""])
        if conc.data_supported_recommendations:
            lines.append("### Data-Supported Recommendations")
            lines.append("")
            for rec in conc.data_supported_recommendations:
                lines.append(f"- {rec}")
            lines.append("")
        if conc.general_suggestions:
            lines.append("### General Analytical Suggestions")
            lines.append("")
            for sug in conc.general_suggestions:
                lines.append(f"- {sug}")
            lines.append("")

    return "\n".join(lines)


def build_dataset_report_document(
    *,
    report_id: str,
    dataset_row: Dict[str, Any],
    profile: Dict[str, Any],
    all_dataset_analyses: Sequence[Dict[str, Any]],
    selected_operation_ids: Sequence[str],
    selected_sections: Optional[Sequence[ReportSectionKey]],
    title: Optional[str],
    author: Optional[str],
    created_at: str,
    use_ai_narrative: bool = True,
) -> ReportResponse:
    """Assemble the complete 8-section customizable ReportResponse from real dataset & workspace records."""
    normalized_sections = normalize_selected_sections(selected_sections)
    selected_set = set(normalized_sections)
    resolved_author = " ".join((author or "").split()) or "Analytix AI Analyst"

    # Build chronological index of dataset analyses so selected operations retain execution order
    chronological_rows = list(reversed(list(all_dataset_analyses)))
    requested_ids_set = set(selected_operation_ids)

    selected_ops: List[SelectedOperationReportItem] = []
    selected_vis: List[ReportVisualizationItem] = []
    all_dataset_vis: List[ReportVisualizationItem] = []
    selected_validations: List[ResultValidationReport] = []
    seen_vis_sigs = set()
    seen_all_vis_sigs = set()

    for row in chronological_rows:
        parsed = _parse_operation_row(row)
        if parsed is None:
            continue
        op_item, vis_item, val_report = parsed

        if vis_item is not None:
            sig = _chart_signature(vis_item)
            if sig not in seen_all_vis_sigs:
                seen_all_vis_sigs.add(sig)
                all_dataset_vis.append(vis_item)

        if str(row["id"]) in requested_ids_set:
            selected_ops.append(op_item)
            if val_report is not None:
                selected_validations.append(val_report)
            if vis_item is not None:
                sig = _chart_signature(vis_item)
                if sig not in seen_vis_sigs:
                    seen_vis_sigs.add(sig)
                    selected_vis.append(vis_item)

    # Use charts from selected operations when operations are chosen; otherwise dataset's saved charts
    effective_visualizations = selected_vis if selected_operation_ids else all_dataset_vis

    csv_path = Path(dataset_row["stored_path"]) if dataset_row.get("stored_path") else None
    overview = build_dataset_overview_section(profile)
    eda = build_eda_section(profile, csv_path=csv_path)
    quality = build_data_quality_section(profile)

    # Overall validation state across included operations (or dataset quality if none selected)
    discrepancies: List[str] = []
    warnings: List[str] = list(quality.warnings)
    checks_passed = 0
    checks_total = 0

    for vr in selected_validations:
        checks_passed += vr.checks_passed
        checks_total += vr.checks_total
        discrepancies.extend(vr.discrepancies)
        warnings.extend(vr.warnings)

    if any(op.validation_status == "failed" for op in selected_ops):
        overall_val_status = "failed"
        verified = False
        validation_summary = (
            "One or more selected AI Workspace operations FAILED independent validation checks. "
            "Do NOT treat failed operation outputs as verified."
        )
    elif any(op.validation_status == "needs_review" for op in selected_ops) or quality.quality_status == "needs_review":
        overall_val_status = "needs_review"
        verified = False
        validation_summary = (
            "Dataset profiling or selected operations flagged items requiring review. "
            "Review data quality warnings and validation details."
        )
    elif selected_ops and all(op.validation_status == "pending" for op in selected_ops):
        overall_val_status = "pending"
        verified = False
        validation_summary = "Selected operations have pending validation status."
    else:
        overall_val_status = "passed"
        verified = True
        validation_summary = (
            f"All dataset profiling checks and {len(selected_ops)} selected operation(s) passed verification."
            if selected_ops
            else "All automated dataset profiling checks passed without quality warnings."
        )

    fallback_narrative = _deterministic_narrative(
        overview=overview,
        eda=eda,
        quality=quality,
        selected_ops=selected_ops,
        visualizations=effective_visualizations,
        all_validations=selected_validations,
    )
    narrative = (
        _build_ai_narrative_if_configured(
            overview=overview,
            eda=eda,
            quality=quality,
            selected_ops=selected_ops,
            visualizations=effective_visualizations,
            fallback=fallback_narrative,
        )
        if use_ai_narrative
        else fallback_narrative
    )

    resolved_title = (
        " ".join(title.split())
        if title and title.strip()
        else derive_default_dataset_report_title(overview.filename, len(selected_ops))
    )

    analysis_results_sec = AnalysisResultsSection(
        selected_operations=selected_ops,
        total_available_operations=len(all_dataset_analyses),
        empty_message=(
            None
            if selected_ops
            else (
                "No AI Workspace operations were selected. Choose operations from the 'Select Operations' dropdown to include them."
                if len(all_dataset_analyses) > 0
                else "No AI Workspace analyses have been run on this dataset yet."
            )
        ),
    )

    visualizations_sec = VisualizationsSection(
        charts=effective_visualizations,
        empty_message=(
            None
            if effective_visualizations
            else (
                "No visualizable charts were generated for the selected operations."
                if selected_operation_ids
                else "No saved visualizations exist for this dataset yet."
            )
        ),
    )

    conclusion_sec = ConclusionSection(
        overall_conclusion=narrative["conclusion"],
        observations=narrative["observations"],
        data_supported_recommendations=narrative["data_supported_recommendations"],
        general_suggestions=narrative["general_suggestions"],
    )

    # Compatibility fields (for callers inspecting flat metrics/rows/chart on single-analysis reports)
    primary_op = selected_ops[0] if len(selected_ops) == 1 else None
    flat_metrics: List[MetricItem] = primary_op.metrics if primary_op else []
    flat_columns: List[str] = primary_op.columns if primary_op else []
    flat_rows: List[Dict[str, Any]] = primary_op.rows if primary_op else []
    flat_chart: Optional[ChartPayload] = (
        effective_visualizations[0].chart if len(effective_visualizations) == 1 else None
    )

    metadata = ReportMetadata(
        report_code=f"REP-{report_id[:8].upper()}",
        dataset_id=overview.dataset_id,
        dataset_filename=overview.filename,
        total_dataset_rows=overview.row_count,
        total_dataset_columns=overview.column_count,
        filtered_row_count=overview.row_count,
        returned_row_count=len(flat_rows),
        analysis_type="dataset_report" if len(selected_ops) != 1 else selected_ops[0].analysis_type,
        chart_type=flat_chart.chart_type if flat_chart else None,
        validation_status=overall_val_status,
        verified=verified,
        checks_passed=checks_passed,
        checks_total=checks_total,
        selected_operations_count=len(selected_ops),
        visualizations_count=len(effective_visualizations),
        author=resolved_author,
        generated_at=created_at,
        narrative_source=narrative.get("narrative_source", "deterministic"),
    )

    report = ReportResponse(
        id=report_id,
        dataset_id=overview.dataset_id,
        analysis_id=primary_op.analysis_id if primary_op else None,
        dataset_filename=overview.filename,
        question=primary_op.question if primary_op else f"Comprehensive report for {overview.filename}",
        title=resolved_title,
        status="needs_review" if overall_val_status in ("failed", "needs_review") else "ready",
        format="pdf",
        selected_sections=normalized_sections,
        selected_operation_ids=[op.analysis_id for op in selected_ops],
        pdf_available=True,
        executive_summary=narrative["executive_summary"] if "executive_summary" in selected_set else None,
        dataset_overview=overview if "dataset_overview" in selected_set else None,
        exploratory_data_analysis=eda if "exploratory_data_analysis" in selected_set else None,
        analysis_results=analysis_results_sec if "analysis_results" in selected_set else None,
        visualizations=visualizations_sec if "visualizations" in selected_set else None,
        key_insights=narrative["key_insights"] if "key_insights" in selected_set else [],
        data_quality=quality if "data_quality" in selected_set else None,
        conclusion_recommendations=conclusion_sec if "conclusion_recommendations" in selected_set else None,
        summary=narrative["executive_summary"],
        findings=narrative["key_insights"] if "key_insights" in selected_set else [],
        validation_summary=validation_summary,
        discrepancies=discrepancies,
        warnings=warnings,
        metrics=flat_metrics,
        columns=flat_columns,
        rows=flat_rows,
        chart=flat_chart,
        markdown_content="",
        metadata=metadata,
        created_at=created_at,
    )
    report.markdown_content = build_dataset_report_markdown(report)
    return report


def build_report_csv(report: ReportResponse) -> str:
    """Serialize report tabular statistics or selected operation rows as RFC-4180 CSV."""
    output = io.StringIO()
    writer = csv.writer(output)

    if report.analysis_results and report.analysis_results.selected_operations:
        for op in report.analysis_results.selected_operations:
            if op.rows and op.columns:
                writer.writerow(["operation", *op.columns])
                for row in op.rows:
                    writer.writerow([op.operation_title, *[row.get(col, "") for col in op.columns]])
                return output.getvalue()

    if report.exploratory_data_analysis and report.exploratory_data_analysis.numeric_stats:
        writer.writerow(["column", "count", "mean", "median", "mode", "std", "min", "max", "q25", "q75", "outlier_count"])
        for ns in report.exploratory_data_analysis.numeric_stats:
            writer.writerow(
                [ns.column, ns.count, ns.mean, ns.median, ns.mode, ns.std, ns.min, ns.max, ns.q25, ns.q75, ns.outlier_count]
            )
        return output.getvalue()

    if report.dataset_overview and report.dataset_overview.columns:
        writer.writerow(["column", "inferred_type", "dtype", "unique_count", "missing_count", "missing_pct"])
        for col in report.dataset_overview.columns:
            writer.writerow([col.name, col.inferred_type, col.dtype, col.unique_count, col.missing_count, col.missing_pct])
        return output.getvalue()

    writer.writerow(["title", "dataset", "validation_status"])
    writer.writerow([report.title, report.dataset_filename, report.metadata.validation_status])
    return output.getvalue()
