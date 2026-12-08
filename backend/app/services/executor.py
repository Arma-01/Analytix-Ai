"""Allow-listed Pandas and NumPy execution engine for validated AnalysisPlan objects."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.schemas.analysis import (
    AggregationSpec,
    AnalysisPlan,
    BoxPlotStat,
    CorrelationSummary,
    ExecutionResult,
    FilterCondition,
    MetricItem,
)
from app.services.profiling import read_stored_csv, to_json_safe

DEFAULT_MAX_ROWS = 200
HARD_MAX_ROWS = 500


class PlanExecutionError(RuntimeError):
    """Raised when an approved AnalysisPlan cannot be executed deterministically."""


def _format_scalar(value: Any) -> str:
    """Format scalar values cleanly for display while preserving precision."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if abs(value) >= 1000 and float(value).is_integer():
            return f"{int(value):,}"
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    return str(value)


def _coerce_for_comparison(
    series: pd.Series,
    raw_value: Any,
    inferred_type: Optional[str],
) -> Tuple[pd.Series, Any]:
    """Coerce series and filter target value consistently by inferred column type."""
    if inferred_type == "numeric":
        coerced_series = pd.to_numeric(series, errors="coerce")
        try:
            coerced_val = float(raw_value)
        except (TypeError, ValueError) as exc:
            raise PlanExecutionError(
                f"Filter value '{raw_value}' is not valid for numeric comparison."
            ) from exc
        return coerced_series, coerced_val

    if inferred_type == "datetime":
        coerced_series = pd.to_datetime(series, errors="coerce", format="mixed")
        coerced_val = pd.to_datetime(raw_value, errors="coerce", format="mixed")
        if pd.isna(coerced_val):
            raise PlanExecutionError(
                f"Filter value '{raw_value}' could not be parsed as a valid date/datetime."
            )
        return coerced_series, coerced_val

    return series, raw_value


def _apply_single_filter(
    df: pd.DataFrame,
    flt: FilterCondition,
    col_types: Dict[str, str],
) -> pd.Series:
    """Evaluate a single allow-listed FilterCondition into a boolean mask."""
    if flt.column not in df.columns:
        raise PlanExecutionError(f"Filter column '{flt.column}' does not exist in dataset.")

    series = df[flt.column]
    inferred_type = col_types.get(flt.column)
    op = flt.operator
    val = flt.value

    if op == "is_null":
        return series.isna()
    if op == "not_null":
        return series.notna()

    if op == "contains":
        if val is None:
            return pd.Series(False, index=df.index)
        return series.fillna("").astype(str).str.contains(str(val), case=False, na=False, regex=False)

    if op == "in":
        if isinstance(val, (list, tuple, set)):
            candidates = list(val)
        elif val is None:
            candidates = []
        else:
            candidates = [item.strip() for item in str(val).split(",") if item.strip()]

        if inferred_type == "numeric":
            num_series = pd.to_numeric(series, errors="coerce")
            num_candidates = []
            for item in candidates:
                try:
                    num_candidates.append(float(item))
                except (TypeError, ValueError):
                    continue
            return num_series.isin(num_candidates)

        lowered_candidates = {str(item).strip().lower() for item in candidates}
        return series.fillna("").astype(str).str.strip().str.lower().isin(lowered_candidates)

    if op in ("gt", "gte", "lt", "lte"):
        coerced_series, coerced_val = _coerce_for_comparison(series, val, inferred_type)
        if op == "gt":
            return coerced_series > coerced_val
        if op == "gte":
            return coerced_series >= coerced_val
        if op == "lt":
            return coerced_series < coerced_val
        return coerced_series <= coerced_val

    # eq / neq
    if inferred_type == "numeric":
        try:
            num_val = float(val)
            num_series = pd.to_numeric(series, errors="coerce")
            mask = num_series == num_val
            return mask if op == "eq" else ~mask.fillna(False)
        except (TypeError, ValueError):
            pass

    if inferred_type == "datetime":
        val_str = str(val).strip() if val is not None else ""
        dt_series = pd.to_datetime(series, errors="coerce", format="mixed")
        if len(val_str) == 4 and val_str.isdigit():
            mask = dt_series.dt.year == int(val_str)
            return mask if op == "eq" else ~mask.fillna(False)
        if len(val_str) == 7 and val_str[4] in ("-", "/") and val_str[:4].isdigit() and val_str[5:7].isdigit():
            ym = f"{val_str[:4]}-{val_str[5:7]}"
            mask = dt_series.dt.strftime("%Y-%m") == ym
            return mask if op == "eq" else ~mask.fillna(False)
        dt_val = pd.to_datetime(val, errors="coerce", format="mixed")
        if not pd.isna(dt_val):
            mask = dt_series == dt_val
            return mask if op == "eq" else ~mask.fillna(False)

    target_str = "" if val is None else str(val).strip().lower()
    str_series = series.fillna("").astype(str).str.strip().str.lower()
    mask = (str_series == target_str) & series.notna()
    return mask if op == "eq" else ~mask


def _apply_filters(
    df: pd.DataFrame,
    filters: List[FilterCondition],
    col_types: Dict[str, str],
) -> pd.DataFrame:
    """Apply all validated FilterConditions sequentially."""
    if not filters:
        return df

    combined_mask = pd.Series(True, index=df.index)
    for flt in filters:
        combined_mask = combined_mask & _apply_single_filter(df, flt, col_types)
    return df.loc[combined_mask].copy()


def _bucket_datetime_series(series: pd.Series, granularity: str) -> pd.Series:
    """Convert a datetime column into chronological bucket strings."""
    parsed = pd.to_datetime(series, errors="coerce", format="mixed")
    if granularity == "day":
        return parsed.dt.strftime("%Y-%m-%d")
    if granularity == "week":
        return parsed.dt.to_period("W").dt.start_time.dt.strftime("%Y-%m-%d")
    if granularity == "quarter":
        return parsed.dt.to_period("Q").astype(str)
    if granularity == "year":
        return parsed.dt.strftime("%Y")
    return parsed.dt.strftime("%Y-%m")


def _compute_series_aggregation(series: pd.Series, operation: str) -> Any:
    """Compute a single allow-listed NumPy/Pandas aggregation on a 1D Series."""
    if operation == "count":
        return int(series.notna().sum())
    if operation == "nunique":
        return int(series.dropna().nunique())

    non_null = series.dropna()
    if non_null.empty:
        return None

    if operation == "mode":
        modes = non_null.mode(dropna=True)
        return to_json_safe(modes.iloc[0]) if not modes.empty else None

    if operation in ("min", "max"):
        numeric_candidate = pd.to_numeric(non_null, errors="coerce")
        if numeric_candidate.notna().sum() == len(non_null):
            arr = numeric_candidate.to_numpy(dtype=float)
            val = float(np.min(arr)) if operation == "min" else float(np.max(arr))
            return to_json_safe(val)
        dt_candidate = pd.to_datetime(non_null, errors="coerce", format="mixed")
        if dt_candidate.notna().any():
            val = dt_candidate.min() if operation == "min" else dt_candidate.max()
            return val.strftime("%Y-%m-%d") if not pd.isna(val) else None
        val = non_null.min() if operation == "min" else non_null.max()
        return to_json_safe(val)

    # Numeric-only operations: mean, median, sum
    numeric = pd.to_numeric(non_null, errors="coerce").dropna()
    if numeric.empty:
        return None
    arr = numeric.to_numpy(dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return None

    if operation == "mean":
        return to_json_safe(float(np.mean(arr)))
    if operation == "median":
        return to_json_safe(float(np.median(arr)))
    if operation == "sum":
        return to_json_safe(float(np.sum(arr)))

    raise PlanExecutionError(f"Unsupported aggregation operation '{operation}'.")


def _agg_output_name(agg: AggregationSpec) -> str:
    """Return the canonical output field name for an AggregationSpec."""
    return agg.alias.strip() if agg.alias and agg.alias.strip() else f"{agg.operation}_{agg.column}"


def _compute_box_stat(label: str, series: pd.Series) -> Optional[BoxPlotStat]:
    """Compute finite five-number summary, whisker bounds, and outliers for a numeric series."""
    numeric = pd.to_numeric(series.dropna(), errors="coerce").dropna()
    arr = numeric.to_numpy(dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return None

    q1, median, q3 = np.percentile(arr, [25.0, 50.0, 75.0])
    iqr = float(q3 - q1)
    fence_low = float(q1 - 1.5 * iqr)
    fence_high = float(q3 + 1.5 * iqr)

    non_outliers = arr[(arr >= fence_low) & (arr <= fence_high)]
    whisker_low = float(np.min(non_outliers)) if non_outliers.size > 0 else float(np.min(arr))
    whisker_high = float(np.max(non_outliers)) if non_outliers.size > 0 else float(np.max(arr))
    outliers = [
        to_json_safe(float(v))
        for v in arr[(arr < fence_low) | (arr > fence_high)][:100]
    ]

    return BoxPlotStat(
        label=label,
        count=int(arr.size),
        min=to_json_safe(float(np.min(arr))),
        q1=to_json_safe(float(q1)),
        median=to_json_safe(float(median)),
        q3=to_json_safe(float(q3)),
        max=to_json_safe(float(np.max(arr))),
        mean=to_json_safe(float(np.mean(arr))),
        lower_fence=to_json_safe(whisker_low),
        upper_fence=to_json_safe(whisker_high),
        outliers=[v for v in outliers if v is not None],
    )


def _correlation_strength(r_val: Optional[float]) -> str:
    """Return an objective magnitude label for a Pearson correlation coefficient."""
    if r_val is None or not math.isfinite(r_val):
        return "Undefined"
    abs_r = abs(r_val)
    if abs_r >= 0.8:
        return "Very Strong"
    if abs_r >= 0.6:
        return "Strong"
    if abs_r >= 0.4:
        return "Moderate"
    if abs_r >= 0.2:
        return "Weak"
    return "Very Weak / Negligible"


def _execute_correlation(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Compute Pearson correlation and sample scatter pairs with NumPy/Pandas."""
    col_x, col_y = plan.correlation_columns[0], plan.correlation_columns[1]
    paired = pd.DataFrame(
        {
            col_x: pd.to_numeric(df[col_x], errors="coerce"),
            col_y: pd.to_numeric(df[col_y], errors="coerce"),
        }
    ).dropna()

    sample_count = int(len(paired))
    pearson_r: Optional[float] = None
    if sample_count >= 2:
        x_arr = paired[col_x].to_numpy(dtype=float)
        y_arr = paired[col_y].to_numpy(dtype=float)
        if np.std(x_arr) > 0 and np.std(y_arr) > 0:
            raw_r = float(np.corrcoef(x_arr, y_arr)[0, 1])
            if math.isfinite(raw_r):
                pearson_r = round(raw_r, 6)

    limit = min(plan.limit or DEFAULT_MAX_ROWS, HARD_MAX_ROWS)
    truncated = sample_count > limit
    sliced = paired.iloc[:limit]
    rows = [
        {col_x: to_json_safe(r[col_x]), col_y: to_json_safe(r[col_y])}
        for r in sliced.to_dict(orient="records")
    ]

    strength = _correlation_strength(pearson_r)
    metrics = [
        MetricItem(
            label=f"Pearson r ({col_x} vs {col_y})",
            column=f"{col_x}, {col_y}",
            operation="correlation",
            value=pearson_r,
            formatted_value=_format_scalar(pearson_r),
        ),
        MetricItem(
            label="Valid Paired Samples",
            column=f"{col_x}, {col_y}",
            operation="count",
            value=sample_count,
            formatted_value=_format_scalar(sample_count),
        ),
        MetricItem(
            label="Association Strength",
            column=f"{col_x}, {col_y}",
            operation="correlation",
            value=strength,
            formatted_value=strength,
        ),
    ]

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="correlation",
        total_input_rows=total_input_rows,
        filtered_row_count=int(len(df)),
        returned_row_count=len(rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=[col_x, col_y],
        rows=rows,
        correlation=CorrelationSummary(
            column_x=col_x,
            column_y=col_y,
            pearson_r=pearson_r,
            sample_count=sample_count,
            strength_label=strength,
        ),
        operations_executed=["pearson_correlation", f"pair({col_x}, {col_y})"],
    )


def _execute_distribution(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    col_types: Dict[str, str],
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Compute numeric histogram bins + summary stats, or categorical frequency counts."""
    target_col = (
        plan.aggregations[0].column
        if plan.aggregations
        else plan.required_columns[0]
    )
    inferred_type = col_types.get(target_col, "string")
    non_null = df[target_col].dropna()

    if inferred_type == "numeric":
        numeric = pd.to_numeric(non_null, errors="coerce").dropna()
        arr = numeric.to_numpy(dtype=float)
        arr = arr[np.isfinite(arr)]
        if arr.size == 0:
            elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
            return ExecutionResult(
                executed=True,
                result_type="empty",
                total_input_rows=total_input_rows,
                filtered_row_count=int(len(df)),
                returned_row_count=0,
                execution_time_ms=elapsed_ms,
                operations_executed=[f"distribution({target_col})"],
            )

        bin_count = min(12, max(3, int(round(np.sqrt(arr.size)))))
        counts, edges = np.histogram(arr, bins=bin_count)
        rows = []
        total_n = int(arr.size)
        for idx in range(len(counts)):
            start_v = to_json_safe(float(edges[idx]))
            end_v = to_json_safe(float(edges[idx + 1]))
            cnt = int(counts[idx])
            rows.append(
                {
                    "bin_range": f"{_format_scalar(start_v)} – {_format_scalar(end_v)}",
                    "bin_start": start_v,
                    "bin_end": end_v,
                    "count": cnt,
                    "share_pct": to_json_safe((cnt / total_n) * 100.0),
                }
            )

        stats = [
            ("Count", "count", int(arr.size)),
            ("Mean", "mean", to_json_safe(float(np.mean(arr)))),
            ("Median", "median", to_json_safe(float(np.median(arr)))),
            ("Std Dev", "std", to_json_safe(float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0)),
            ("Min", "min", to_json_safe(float(np.min(arr)))),
            ("Max", "max", to_json_safe(float(np.max(arr)))),
        ]
        metrics = [
            MetricItem(
                label=f"{label} ({target_col})",
                column=target_col,
                operation=op,
                value=val,
                formatted_value=_format_scalar(val),
            )
            for label, op, val in stats
        ]
        box_stat = _compute_box_stat(target_col, numeric)
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        return ExecutionResult(
            executed=True,
            result_type="distribution",
            total_input_rows=total_input_rows,
            filtered_row_count=int(len(df)),
            returned_row_count=len(rows),
            execution_time_ms=elapsed_ms,
            metrics=metrics,
            columns=["bin_range", "bin_start", "bin_end", "count", "share_pct"],
            rows=rows,
            box_stats=[box_stat] if box_stat is not None else [],
            operations_executed=[f"histogram({target_col})", "descriptive_stats", "quartiles"],
        )

    # Categorical / string / datetime frequency breakdown
    vc = non_null.astype(str).value_counts()
    limit = min(plan.limit or 25, HARD_MAX_ROWS)
    truncated = len(vc) > limit
    total_n = int(len(non_null))
    rows = [
        {
            target_col: str(val),
            "count": int(cnt),
            "share_pct": to_json_safe((int(cnt) / total_n) * 100.0) if total_n > 0 else 0.0,
        }
        for val, cnt in vc.head(limit).items()
    ]
    metrics = [
        MetricItem(
            label=f"Unique {target_col}",
            column=target_col,
            operation="nunique",
            value=int(len(vc)),
            formatted_value=_format_scalar(int(len(vc))),
        ),
        MetricItem(
            label=f"Most Frequent {target_col}",
            column=target_col,
            operation="mode",
            value=rows[0][target_col] if rows else None,
            formatted_value=rows[0][target_col] if rows else "—",
        ),
    ]
    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="distribution",
        total_input_rows=total_input_rows,
        filtered_row_count=int(len(df)),
        returned_row_count=len(rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=[target_col, "count", "share_pct"],
        rows=rows,
        operations_executed=[f"value_counts({target_col})"],
    )


def _execute_grouped(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Execute time-bucketed and/or categorical grouped aggregations."""
    work_df = df.copy()
    group_cols: List[str] = []

    if plan.time_column:
        granularity = plan.time_granularity or "month"
        bucketed = _bucket_datetime_series(work_df[plan.time_column], granularity)
        work_df[plan.time_column] = bucketed
        work_df = work_df.dropna(subset=[plan.time_column]).copy()
        group_cols.append(plan.time_column)

    for col in plan.group_by:
        if col not in group_cols:
            group_cols.append(col)

    if work_df.empty:
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        return ExecutionResult(
            executed=True,
            result_type="empty",
            total_input_rows=total_input_rows,
            filtered_row_count=int(len(df)),
            returned_row_count=0,
            execution_time_ms=elapsed_ms,
            operations_executed=["groupby", *(f"{a.operation}({a.column})" for a in plan.aggregations)],
        )

    grouped = work_df.groupby(group_cols, dropna=False, sort=False)

    # Assemble tabular rows cleanly without column-name collision when group key is also aggregated
    records: List[Dict[str, Any]] = []
    agg_names = [_agg_output_name(agg) for agg in plan.aggregations]
    # Avoid duplicate names if an alias equals a group column
    resolved_agg_names: List[str] = []
    for agg, out_name in zip(plan.aggregations, agg_names):
        if out_name in group_cols:
            out_name = f"{agg.operation}_{out_name}"
        resolved_agg_names.append(out_name)

    compute_grouped_box = (
        (plan.recommended_chart == "box" or plan.analysis_type == "distribution")
        and bool(plan.aggregations)
    )
    box_by_label: Dict[str, BoxPlotStat] = {}

    for key, group_slice in grouped:
        key_tuple = key if isinstance(key, tuple) else (key,)
        row_dict: Dict[str, Any] = {}
        for col_name, key_val in zip(group_cols, key_tuple):
            row_dict[col_name] = to_json_safe(key_val)
        for agg, out_name in zip(plan.aggregations, resolved_agg_names):
            row_dict[out_name] = _compute_series_aggregation(group_slice[agg.column], agg.operation)
        records.append(row_dict)

        if compute_grouped_box and len(box_by_label) < 50:
            group_label = " / ".join(str(row_dict.get(g, "—")) for g in group_cols)
            stat = _compute_box_stat(group_label, group_slice[plan.aggregations[0].column])
            if stat is not None:
                box_by_label[group_label] = stat

    result_df = pd.DataFrame(records)

    # Deterministic sorting
    if plan.sort and plan.sort.by in result_df.columns:
        ascending = plan.sort.direction == "asc"
        result_df = result_df.sort_values(by=plan.sort.by, ascending=ascending, na_position="last")
    elif plan.time_column and plan.time_column in result_df.columns:
        result_df = result_df.sort_values(by=plan.time_column, ascending=True, na_position="last")
    elif resolved_agg_names and resolved_agg_names[0] in result_df.columns:
        result_df = result_df.sort_values(
            by=resolved_agg_names[0],
            ascending=False,
            na_position="last",
        )

    total_groups = int(len(result_df))
    limit = min(plan.limit or DEFAULT_MAX_ROWS, HARD_MAX_ROWS)
    truncated = total_groups > limit
    result_df = result_df.iloc[:limit].reset_index(drop=True)

    output_columns = list(result_df.columns)
    output_rows = [
        {col: to_json_safe(rec[col]) for col in output_columns}
        for rec in result_df.to_dict(orient="records")
    ]

    # Build concise summary KPIs from filtered dataset + leading group
    metrics: List[MetricItem] = [
        MetricItem(
            label="Groups Returned",
            column=", ".join(group_cols),
            operation="count",
            value=total_groups,
            formatted_value=_format_scalar(total_groups),
        )
    ]
    if output_rows and resolved_agg_names:
        primary_col = resolved_agg_names[0]
        primary_agg = plan.aggregations[0]
        lead_row = output_rows[0]
        lead_group = " / ".join(str(lead_row.get(g, "—")) for g in group_cols)
        metrics.append(
            MetricItem(
                label=f"Leading Group ({lead_group})",
                column=primary_agg.column,
                operation=primary_agg.operation,
                value=lead_row.get(primary_col),
                formatted_value=_format_scalar(lead_row.get(primary_col)),
            )
        )
        overall_val = _compute_series_aggregation(work_df[primary_agg.column], primary_agg.operation)
        metrics.append(
            MetricItem(
                label=f"Overall {primary_agg.operation.upper()} ({primary_agg.column})",
                column=primary_agg.column,
                operation=primary_agg.operation,
                value=overall_val,
                formatted_value=_format_scalar(overall_val),
            )
        )

    ordered_box_stats: List[BoxPlotStat] = []
    if compute_grouped_box and box_by_label:
        for row in output_rows[:20]:
            lbl = " / ".join(str(row.get(g, "—")) for g in group_cols)
            if lbl in box_by_label:
                ordered_box_stats.append(box_by_label[lbl])

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    ops_exec = [
        *(["time_bucket(" + plan.time_column + ", " + (plan.time_granularity or "month") + ")"] if plan.time_column else []),
        f"groupby({', '.join(group_cols)})",
        *(f"{a.operation}({a.column})" for a in plan.aggregations),
    ]
    return ExecutionResult(
        executed=True,
        result_type="table",
        total_input_rows=total_input_rows,
        filtered_row_count=int(len(df)),
        returned_row_count=len(output_rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=output_columns,
        rows=output_rows,
        box_stats=ordered_box_stats,
        operations_executed=ops_exec,
    )


def _execute_scalar(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Compute scalar aggregate metrics across the filtered dataset."""
    metrics: List[MetricItem] = []
    summary_row: Dict[str, Any] = {}
    columns: List[str] = []

    for agg in plan.aggregations:
        out_name = _agg_output_name(agg)
        val = _compute_series_aggregation(df[agg.column], agg.operation)
        columns.append(out_name)
        summary_row[out_name] = val
        metrics.append(
            MetricItem(
                label=f"{agg.operation.upper()} of {agg.column}",
                column=agg.column,
                operation=agg.operation,
                value=val,
                formatted_value=_format_scalar(val),
            )
        )

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="scalar",
        total_input_rows=total_input_rows,
        filtered_row_count=int(len(df)),
        returned_row_count=1,
        truncated=False,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=columns,
        rows=[summary_row] if summary_row else [],
        operations_executed=[f"{a.operation}({a.column})" for a in plan.aggregations],
    )


def _execute_missing_values(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    col_types: Dict[str, str],
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Compute exact per-column missing/null counts and percentages using Pandas."""
    target_cols = [c for c in plan.required_columns if c in df.columns] or list(df.columns)
    row_count = int(len(df))
    records: List[Dict[str, Any]] = []
    total_missing = 0
    cols_with_missing = 0

    for col in target_cols:
        missing_cnt = int(df[col].isna().sum())
        non_null_cnt = row_count - missing_cnt
        missing_pct = to_json_safe((missing_cnt / row_count) * 100.0) if row_count > 0 else 0.0
        total_missing += missing_cnt
        if missing_cnt > 0:
            cols_with_missing += 1
        records.append(
            {
                "column": str(col),
                "inferred_type": col_types.get(col, "string"),
                "missing_count": missing_cnt,
                "non_null_count": non_null_cnt,
                "missing_pct": missing_pct,
            }
        )

    records.sort(key=lambda r: r["missing_count"], reverse=True)
    limit = min(plan.limit or DEFAULT_MAX_ROWS, HARD_MAX_ROWS)
    truncated = len(records) > limit
    rows = records[:limit]

    metrics: List[MetricItem] = [
        MetricItem(
            label="Total Missing Values",
            column=", ".join(target_cols) if len(target_cols) <= 3 else "all_columns",
            operation="missing_count",
            value=total_missing,
            formatted_value=_format_scalar(total_missing),
        ),
        MetricItem(
            label="Columns With Nulls",
            column="schema",
            operation="count",
            value=cols_with_missing,
            formatted_value=f"{cols_with_missing} / {len(target_cols)}",
        ),
    ]
    if rows and rows[0]["missing_count"] > 0:
        metrics.append(
            MetricItem(
                label=f"Highest Nulls ({rows[0]['column']})",
                column=rows[0]["column"],
                operation="missing_count",
                value=rows[0]["missing_count"],
                formatted_value=f"{rows[0]['missing_count']:,} ({rows[0]['missing_pct']}%)",
            )
        )

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="missing_values",
        total_input_rows=total_input_rows,
        filtered_row_count=row_count,
        returned_row_count=len(rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=["column", "inferred_type", "missing_count", "non_null_count", "missing_pct"],
        rows=rows,
        operations_executed=[f"isna_summary({len(target_cols)} columns)"],
    )


def _execute_schema(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    col_types: Dict[str, str],
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Return exact dataset column names, inferred types, non-null, missing, and unique counts."""
    target_cols = [c for c in plan.required_columns if c in df.columns] or list(df.columns)
    row_count = int(len(df))
    records: List[Dict[str, Any]] = []
    cols_with_missing = 0

    for col in target_cols:
        series = df[col]
        missing_cnt = int(series.isna().sum())
        if missing_cnt > 0:
            cols_with_missing += 1
        non_null_cnt = row_count - missing_cnt
        unique_cnt = int(series.dropna().nunique())
        records.append(
            {
                "column": str(col),
                "inferred_type": col_types.get(col, "string"),
                "non_null_count": non_null_cnt,
                "missing_count": missing_cnt,
                "unique_count": unique_cnt,
            }
        )

    limit = min(plan.limit or DEFAULT_MAX_ROWS, HARD_MAX_ROWS)
    truncated = len(records) > limit
    rows = records[:limit]

    metrics = [
        MetricItem(
            label="Total Columns",
            column="schema",
            operation="count",
            value=len(target_cols),
            formatted_value=_format_scalar(len(target_cols)),
        ),
        MetricItem(
            label="Total Rows",
            column="dataset",
            operation="count",
            value=row_count,
            formatted_value=_format_scalar(row_count),
        ),
        MetricItem(
            label="Columns With Missing",
            column="schema",
            operation="count",
            value=cols_with_missing,
            formatted_value=_format_scalar(cols_with_missing),
        ),
    ]

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="schema",
        total_input_rows=total_input_rows,
        filtered_row_count=row_count,
        returned_row_count=len(rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=["column", "inferred_type", "non_null_count", "missing_count", "unique_count"],
        rows=rows,
        operations_executed=[f"schema_inspect({len(target_cols)} columns)"],
    )


def _execute_records(
    df: pd.DataFrame,
    plan: AnalysisPlan,
    col_types: Dict[str, str],
    total_input_rows: int,
    started_at: float,
) -> ExecutionResult:
    """Return filtered, sorted, and limited row-level records without aggregation."""
    work_df = df.copy()
    ops_exec: List[str] = []
    if plan.filters:
        ops_exec.append(f"filter({len(plan.filters)})")

    if plan.sort and plan.sort.by in work_df.columns:
        sort_col = plan.sort.by
        ascending = plan.sort.direction == "asc"
        inferred = col_types.get(sort_col, "string")
        if inferred == "numeric":
            work_df["_sort_key"] = pd.to_numeric(work_df[sort_col], errors="coerce")
            work_df = work_df.sort_values(by="_sort_key", ascending=ascending, na_position="last").drop(
                columns=["_sort_key"]
            )
        elif inferred == "datetime":
            work_df["_sort_key"] = pd.to_datetime(work_df[sort_col], errors="coerce", format="mixed")
            work_df = work_df.sort_values(by="_sort_key", ascending=ascending, na_position="last").drop(
                columns=["_sort_key"]
            )
        else:
            work_df = work_df.sort_values(by=sort_col, ascending=ascending, na_position="last")
        ops_exec.append(f"sort({sort_col} {plan.sort.direction})")

    selected = [c for c in (plan.selected_columns or plan.required_columns) if c in work_df.columns]
    if not selected:
        selected = [str(c) for c in work_df.columns]
    if plan.sort and plan.sort.by in work_df.columns and plan.sort.by not in selected:
        selected.append(plan.sort.by)

    matched_count = int(len(work_df))
    limit = min(plan.limit or 50, HARD_MAX_ROWS)
    truncated = matched_count > limit
    sliced = work_df.iloc[:limit]

    rows = [
        {col: to_json_safe(rec[col]) for col in selected}
        for rec in sliced[selected].to_dict(orient="records")
    ]
    if plan.limit:
        ops_exec.append(f"limit({limit})")
    if not ops_exec:
        ops_exec.append("select_rows")

    metrics: List[MetricItem] = [
        MetricItem(
            label="Matching Records",
            column="rows",
            operation="count",
            value=matched_count,
            formatted_value=_format_scalar(matched_count),
        ),
        MetricItem(
            label="Rows Displayed",
            column="rows",
            operation="count",
            value=len(rows),
            formatted_value=_format_scalar(len(rows)),
        ),
    ]
    if rows and plan.sort and plan.sort.by in rows[0]:
        top_val = rows[0][plan.sort.by]
        metrics.append(
            MetricItem(
                label=f"Top {plan.sort.by}",
                column=plan.sort.by,
                operation="top" if plan.sort.direction == "desc" else "bottom",
                value=top_val,
                formatted_value=_format_scalar(top_val),
            )
        )

    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
    return ExecutionResult(
        executed=True,
        result_type="records",
        total_input_rows=total_input_rows,
        filtered_row_count=matched_count,
        returned_row_count=len(rows),
        truncated=truncated,
        execution_time_ms=elapsed_ms,
        metrics=metrics,
        columns=selected,
        rows=rows,
        operations_executed=ops_exec,
    )


def execute_analysis_plan(
    plan: AnalysisPlan,
    profile: Dict[str, Any],
    csv_path: Path,
) -> ExecutionResult:
    """Execute a validated AnalysisPlan deterministically using Pandas and NumPy."""
    if not plan.supported or plan.analysis_type == "unsupported":
        raise PlanExecutionError("Cannot execute an unsupported analysis plan.")

    if not csv_path.exists():
        raise PlanExecutionError("The underlying CSV file for this dataset is missing on disk.")

    started_at = time.perf_counter()
    encoding = profile.get("encoding", "utf-8-sig")
    delimiter = profile.get("delimiter", ",")
    df = read_stored_csv(csv_path, encoding=encoding, delimiter=delimiter)
    total_input_rows = int(df.shape[0])

    col_types = {
        col["name"]: col.get("inferred_type", "string")
        for col in profile.get("columns", [])
        if "name" in col
    }

    if plan.analysis_type == "schema":
        return _execute_schema(df, plan, col_types, total_input_rows, started_at)

    filtered_df = _apply_filters(df, plan.filters, col_types)
    if filtered_df.empty:
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        return ExecutionResult(
            executed=True,
            result_type="empty",
            total_input_rows=total_input_rows,
            filtered_row_count=0,
            returned_row_count=0,
            execution_time_ms=elapsed_ms,
            operations_executed=[f"filter({len(plan.filters)})"],
        )

    if plan.analysis_type == "missing_values":
        return _execute_missing_values(filtered_df, plan, col_types, total_input_rows, started_at)

    if plan.analysis_type == "correlation" or plan.correlation_columns:
        return _execute_correlation(filtered_df, plan, total_input_rows, started_at)

    if plan.analysis_type == "distribution" and not plan.group_by and not plan.time_column:
        return _execute_distribution(filtered_df, plan, col_types, total_input_rows, started_at)

    if plan.group_by or plan.time_column:
        return _execute_grouped(filtered_df, plan, total_input_rows, started_at)

    if plan.analysis_type == "records" or not plan.aggregations:
        return _execute_records(filtered_df, plan, col_types, total_input_rows, started_at)

    return _execute_scalar(filtered_df, plan, total_input_rows, started_at)
