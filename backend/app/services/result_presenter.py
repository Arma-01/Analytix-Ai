"""Deterministic chart specification and result-grounded explanation builder."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.schemas.analysis import (
    AnalysisPlan,
    ChartPayload,
    ChartType,
    ExecutionResult,
    ResultValidationReport,
)


def _fmt(val: Any) -> str:
    """Format numeric or scalar values consistently for prose explanations."""
    if val is None:
        return "N/A"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int):
        return f"{val:,}"
    if isinstance(val, float):
        if abs(val) >= 1000 and float(val).is_integer():
            return f"{int(val):,}"
        return f"{val:,.4f}".rstrip("0").rstrip(".")
    return str(val)


def build_chart_payload(plan: AnalysisPlan, result: ExecutionResult) -> Optional[ChartPayload]:
    """Generate a chart payload strictly from computed ExecutionResult rows and metrics."""
    if not result.executed or result.result_type == "empty":
        return None

    if result.result_type == "scalar":
        series = [
            {
                "label": m.label,
                "value": m.value,
                "formatted_value": m.formatted_value or _fmt(m.value),
            }
            for m in result.metrics
        ]
        return ChartPayload(
            chart_type="kpi",
            title=plan.intent_summary,
            x_key="label",
            y_keys=["value"],
            series=series,
        )

    if result.result_type == "correlation" and result.correlation:
        cx, cy = result.correlation.column_x, result.correlation.column_y
        return ChartPayload(
            chart_type="scatter",
            title=f"{cx} vs {cy} (r = {_fmt(result.correlation.pearson_r)})",
            x_key=cx,
            y_keys=[cy],
            x_label=cx,
            y_label=cy,
            series=result.rows,
        )

    if result.result_type == "distribution":
        if result.columns and result.columns[0] == "bin_range":
            return ChartPayload(
                chart_type="histogram",
                title=plan.intent_summary,
                x_key="bin_range",
                y_keys=["count"],
                x_label="Value Range",
                y_label="Count",
                series=result.rows,
            )
        if result.columns:
            x_col = result.columns[0]
            chart_type: ChartType = "pie" if plan.recommended_chart == "pie" and len(result.rows) <= 8 else "bar"
            return ChartPayload(
                chart_type=chart_type,
                title=plan.intent_summary,
                x_key=x_col,
                y_keys=["count"],
                x_label=x_col,
                y_label="Count",
                series=result.rows,
            )

    if result.result_type == "missing_values":
        return ChartPayload(
            chart_type="bar",
            title="Missing Values by Column",
            x_key="column",
            y_keys=["missing_count"],
            x_label="Column",
            y_label="Missing Count",
            series=result.rows,
        )

    if result.result_type == "schema":
        return ChartPayload(
            chart_type="table",
            title="Dataset Schema Summary",
            x_key="column",
            y_keys=["non_null_count", "missing_count"],
            series=result.rows,
        )

    if result.result_type == "table" and result.rows and result.columns:
        group_cols = ([plan.time_column] if plan.time_column else []) + [
            c for c in plan.group_by if c != plan.time_column
        ]
        x_col = group_cols[0] if group_cols else result.columns[0]
        # When multiple group_by columns exist, compose a display key on a copy of rows if needed
        if len(group_cols) > 1:
            series_rows: List[Dict[str, Any]] = []
            for row in result.rows:
                item = dict(row)
                item["_group_label"] = " / ".join(str(row.get(g, "—")) for g in group_cols)
                series_rows.append(item)
            x_key = "_group_label"
            x_label = " / ".join(group_cols)
        else:
            series_rows = result.rows
            x_key = x_col
            x_label = x_col

        y_keys = [c for c in result.columns if c not in group_cols]
        if not y_keys:
            return None

        if plan.time_column:
            chosen_type: ChartType = "line" if len(series_rows) > 1 else "bar"
        elif plan.recommended_chart == "pie" and len(series_rows) <= 8 and len(y_keys) == 1:
            chosen_type = "pie"
        elif plan.recommended_chart in ("bar", "line", "pie"):
            chosen_type = plan.recommended_chart if len(series_rows) > 1 else "bar"
        else:
            chosen_type = "bar"

        return ChartPayload(
            chart_type=chosen_type,
            title=plan.intent_summary,
            x_key=x_key,
            y_keys=y_keys,
            x_label=x_label,
            y_label=", ".join(y_keys),
            series=series_rows,
        )

    if result.result_type == "records" and result.rows and result.columns:
        numeric_cols = [
            col for col in result.columns
            if any(isinstance(r.get(col), (int, float)) and not isinstance(r.get(col), bool) for r in result.rows)
        ]
        label_cols = [col for col in result.columns if col not in numeric_cols]
        if plan.sort and plan.sort.by in numeric_cols and label_cols and len(result.rows) <= 25:
            return ChartPayload(
                chart_type="bar",
                title=plan.intent_summary,
                x_key=label_cols[0],
                y_keys=[plan.sort.by],
                x_label=label_cols[0],
                y_label=plan.sort.by,
                series=result.rows,
            )
        return ChartPayload(
            chart_type="table",
            title=plan.intent_summary,
            x_key=result.columns[0],
            y_keys=numeric_cols[:2],
            series=result.rows,
        )

    return None


def build_result_explanation(
    question: str,
    plan: AnalysisPlan,
    result: ExecutionResult,
    validation: Optional[ResultValidationReport] = None,
) -> str:
    """Build a concise, factual explanation strictly grounded in computed ExecutionResult data."""
    if result.result_type == "empty":
        return (
            f"No rows out of {result.total_input_rows:,} total records matched the applied filters "
            "or had valid non-null values for this query."
        )

    if result.result_type == "scalar":
        parts = [f"{m.label} is {m.formatted_value or _fmt(m.value)}" for m in result.metrics]
        joined = "; ".join(parts) if parts else "No scalar metrics were produced"
        scope = (
            f"{result.filtered_row_count:,} matching rows (out of {result.total_input_rows:,} total)"
            if result.filtered_row_count != result.total_input_rows
            else f"{result.total_input_rows:,} rows"
        )
        return f"Computed across {scope}: {joined}."

    if result.result_type == "table":
        group_cols = ([plan.time_column] if plan.time_column else []) + [
            c for c in plan.group_by if c != plan.time_column
        ]
        group_desc = ", ".join(group_cols) if group_cols else "group"
        val_cols = [c for c in result.columns if c not in group_cols]
        primary_col = val_cols[0] if val_cols else None

        if not result.rows:
            return f"Grouped by {group_desc} across {result.filtered_row_count:,} rows, but no groups were returned."

        lead = result.rows[0]
        lead_name = " / ".join(str(lead.get(g, "—")) for g in group_cols) if group_cols else str(lead)
        lead_val = _fmt(lead.get(primary_col)) if primary_col else ""

        total_groups_metric = next((m for m in result.metrics if m.label == "Groups Returned"), None)
        total_groups = total_groups_metric.value if total_groups_metric else len(result.rows)

        summary = (
            f"Analyzed {result.filtered_row_count:,} rows across {total_groups} {group_desc} group(s)"
        )
        if primary_col:
            summary += f". Leading entry: {lead_name} ({primary_col}: {lead_val})"
            if len(result.rows) > 1:
                second = result.rows[1]
                second_name = " / ".join(str(second.get(g, "—")) for g in group_cols) if group_cols else ""
                summary += f", followed by {second_name} ({_fmt(second.get(primary_col))})"
        return summary + "."

    if result.result_type == "records":
        top_hint = ""
        if result.rows and plan.sort and plan.sort.by in result.rows[0]:
            first_row = result.rows[0]
            label_col = next((c for c in result.columns if c != plan.sort.by), None)
            if label_col:
                top_hint = (
                    f" Highest-ranked entry: {first_row.get(label_col)} "
                    f"({plan.sort.by}: {_fmt(first_row.get(plan.sort.by))})."
                )
        return (
            f"Found {result.filtered_row_count:,} matching record(s) out of {result.total_input_rows:,} "
            f"total rows and returned {result.returned_row_count:,} row(s).{top_hint}"
        )

    if result.result_type == "correlation" and result.correlation:
        c = result.correlation
        if c.pearson_r is None:
            return (
                f"Correlation between {c.column_x} and {c.column_y} could not be computed "
                f"({c.sample_count:,} valid paired samples; requires at least 2 pairs with non-zero variance)."
            )
        direction = "positive" if c.pearson_r > 0 else "negative" if c.pearson_r < 0 else "zero"
        return (
            f"Pearson correlation between {c.column_x} and {c.column_y} is r = {_fmt(c.pearson_r)} "
            f"({c.strength_label}, {direction} linear association) across {c.sample_count:,} valid paired rows."
        )

    if result.result_type == "distribution":
        stats_summary = ", ".join(
            f"{m.label}: {m.formatted_value or _fmt(m.value)}" for m in result.metrics[:4]
        )
        return f"Computed distribution across {result.filtered_row_count:,} rows ({stats_summary})."

    if result.result_type == "missing_values":
        total_missing = sum(int(r.get("missing_count", 0)) for r in result.rows)
        cols_with_nulls = [r for r in result.rows if int(r.get("missing_count", 0)) > 0]
        if total_missing == 0:
            return (
                f"No missing values were found across {len(result.rows)} inspected column(s) "
                f"and {result.filtered_row_count:,} row(s)."
            )
        top_cols = ", ".join(
            f"{r['column']} ({r['missing_count']:,} nulls / {r['missing_pct']}%)"
            for r in cols_with_nulls[:3]
        )
        return (
            f"Detected {total_missing:,} total missing value(s) across {len(cols_with_nulls)} of "
            f"{len(result.rows)} column(s). Highest missing counts: {top_cols}."
        )

    if result.result_type == "schema":
        col_list = ", ".join(f"{r['column']} ({r['inferred_type']})" for r in result.rows[:12])
        suffix = f", and {len(result.rows) - 12} more" if len(result.rows) > 12 else ""
        return (
            f"The dataset contains {result.total_input_rows:,} rows and {len(result.rows)} columns: "
            f"{col_list}{suffix}."
        )

    return plan.intent_summary
