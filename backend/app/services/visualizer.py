"""Phase 6 Plotly visualization builder and validation-grounded insights generator."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from app.schemas.analysis import (
    AnalysisPlan,
    BoxPlotStat,
    ChartPayload,
    ChartType,
    ExecutionResult,
    InsightItem,
    ResultValidationReport,
)

SERIES_COLORS = ["#3B82F6", "#60A5FA", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899"]

DARK_LAYOUT_BASE: Dict[str, Any] = {
    "paper_bgcolor": "#111111",
    "plot_bgcolor": "#000000",
    "font": {
        "family": "Instrument Sans, sans-serif",
        "color": "#D1D5DB",
        "size": 12,
    },
    "colorway": SERIES_COLORS,
    "hoverlabel": {
        "bgcolor": "#1C1B1B",
        "bordercolor": "#3B82F6",
        "font": {"color": "#FFFFFF", "family": "Spline Sans Mono, monospace", "size": 12},
    },
    "margin": {"l": 64, "r": 24, "t": 44, "b": 56},
    "legend": {
        "orientation": "h",
        "yanchor": "bottom",
        "y": 1.02,
        "xanchor": "right",
        "x": 1,
        "font": {"color": "#D1D5DB", "size": 12},
    },
}


def _fmt(val: Any) -> str:
    """Format numeric or scalar values consistently for prose and chart labels."""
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


def _safe_float(val: Any) -> Optional[float]:
    """Convert numeric values to finite floats, returning None otherwise."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _axis_style(title: Optional[str] = None, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return a consistent dark-theme Plotly axis configuration."""
    axis: Dict[str, Any] = {
        "gridcolor": "#313030",
        "zerolinecolor": "#474646",
        "linecolor": "#474646",
        "tickfont": {"color": "#9CA3AF", "family": "Spline Sans Mono, monospace", "size": 11},
        "automargin": True,
    }
    if title:
        axis["title"] = {"text": title, "font": {"color": "#D1D5DB", "size": 12}}
    if extra:
        axis.update(extra)
    return axis


def _build_plotly_traces_and_layout(
    chart_type: ChartType,
    title: str,
    x_key: Optional[str],
    y_keys: List[str],
    x_label: Optional[str],
    y_label: Optional[str],
    series: List[Dict[str, Any]],
    result: ExecutionResult,
) -> Optional[Dict[str, Any]]:
    """Build Plotly.js-compatible {data, layout} strictly from computed ExecutionResult data."""
    if chart_type in ("kpi", "table"):
        return None

    layout: Dict[str, Any] = {
        **DARK_LAYOUT_BASE,
        "title": {
            "text": title,
            "font": {"family": "Mulish, sans-serif", "color": "#FFFFFF", "size": 15},
            "x": 0.01,
        },
        "autosize": True,
    }

    if chart_type == "box":
        box_stats: List[BoxPlotStat] = result.box_stats or []
        if not box_stats:
            return None

        traces: List[Dict[str, Any]] = []
        outlier_x: List[str] = []
        outlier_y: List[float] = []

        for idx, stat in enumerate(box_stats[:20]):
            color = SERIES_COLORS[idx % len(SERIES_COLORS)]
            traces.append(
                {
                    "type": "box",
                    "name": stat.label,
                    "x": [stat.label],
                    "q1": [stat.q1],
                    "median": [stat.median],
                    "q3": [stat.q3],
                    "lowerfence": [stat.lower_fence],
                    "upperfence": [stat.upper_fence],
                    "mean": [stat.mean] if stat.mean is not None else None,
                    "marker": {"color": color},
                    "line": {"color": color, "width": 2},
                    "fillcolor": "rgba(59, 130, 246, 0.22)" if idx == 0 else "rgba(96, 165, 250, 0.20)",
                    "boxpoints": False,
                    "hoverinfo": "y+name",
                }
            )
            for ov in stat.outliers:
                outlier_x.append(stat.label)
                outlier_y.append(ov)

        if outlier_x:
            traces.append(
                {
                    "type": "scatter",
                    "mode": "markers",
                    "name": "Outliers",
                    "x": outlier_x,
                    "y": outlier_y,
                    "marker": {"color": "#F59E0B", "size": 6, "symbol": "circle-open"},
                    "hovertemplate": "%{x}: %{y}<extra>Outlier</extra>",
                }
            )

        layout["xaxis"] = _axis_style(x_label or "Category / Column")
        layout["yaxis"] = _axis_style(y_label or "Value")
        layout["showlegend"] = len(box_stats) > 1 or bool(outlier_x)
        return {"data": traces, "layout": layout}

    if not series or not x_key or not y_keys:
        return None

    if chart_type == "histogram":
        rows = series[:40]
        x_vals = [str(r.get(x_key, "")) for r in rows]
        y_vals = [_safe_float(r.get(y_keys[0])) or 0.0 for r in rows]
        shares = [_safe_float(r.get("share_pct")) for r in rows]
        custom = [[s if s is not None else 0.0] for s in shares]
        traces = [
            {
                "type": "bar",
                "name": y_label or "Count",
                "x": x_vals,
                "y": y_vals,
                "customdata": custom,
                "marker": {
                    "color": "#3B82F6",
                    "line": {"color": "#60A5FA", "width": 1},
                },
                "hovertemplate": (
                    "<b>%{x}</b><br>"
                    "Count: %{y:,}<br>"
                    "Share: %{customdata[0]:.1f}%<extra></extra>"
                ),
            }
        ]
        layout["bargap"] = 0.06
        layout["xaxis"] = _axis_style(x_label or "Value Range", {"tickangle": -25 if len(rows) > 6 else 0})
        layout["yaxis"] = _axis_style(y_label or "Count")
        layout["showlegend"] = False
        return {"data": traces, "layout": layout}

    if chart_type == "pie":
        y_col = y_keys[0]
        rows = [r for r in series[:10] if (_safe_float(r.get(y_col)) or 0.0) > 0]
        if not rows:
            return None
        labels = [str(r.get(x_key, "—")) for r in rows]
        values = [_safe_float(r.get(y_col)) or 0.0 for r in rows]
        traces = [
            {
                "type": "pie",
                "labels": labels,
                "values": values,
                "hole": 0.45,
                "marker": {
                    "colors": [SERIES_COLORS[i % len(SERIES_COLORS)] for i in range(len(rows))],
                    "line": {"color": "#111111", "width": 2},
                },
                "textinfo": "percent+label",
                "textfont": {"color": "#FFFFFF", "size": 11},
                "hovertemplate": "<b>%{label}</b><br>%{value:,.2f} (%{percent})<extra></extra>",
            }
        ]
        layout["margin"] = {"l": 24, "r": 24, "t": 48, "b": 24}
        layout["showlegend"] = True
        return {"data": traces, "layout": layout}

    if chart_type == "scatter":
        y_col = y_keys[0]
        pts = [
            (xv, yv)
            for r in series
            if (xv := _safe_float(r.get(x_key))) is not None
            and (yv := _safe_float(r.get(y_col))) is not None
        ]
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        traces = [
            {
                "type": "scatter",
                "mode": "markers",
                "name": f"{x_key} vs {y_col}",
                "x": xs,
                "y": ys,
                "marker": {
                    "color": "#3B82F6",
                    "size": 8,
                    "opacity": 0.82,
                    "line": {"color": "#93C5FD", "width": 1},
                },
                "hovertemplate": f"{x_key}: %{{x:,.2f}}<br>{y_col}: %{{y:,.2f}}<extra></extra>",
            }
        ]

        # Add simple OLS regression line when >= 2 points have non-zero x variance
        if len(pts) >= 2:
            mean_x = sum(xs) / len(xs)
            mean_y = sum(ys) / len(ys)
            denom = sum((x - mean_x) ** 2 for x in xs)
            if denom > 0:
                slope = sum((x - mean_x) * (y - mean_y) for x, y in pts) / denom
                intercept = mean_y - slope * mean_x
                min_x, max_x = min(xs), max(xs)
                traces.append(
                    {
                        "type": "scatter",
                        "mode": "lines",
                        "name": "Linear Fit",
                        "x": [min_x, max_x],
                        "y": [slope * min_x + intercept, slope * max_x + intercept],
                        "line": {"color": "#10B981", "width": 2, "dash": "dash"},
                        "hoverinfo": "skip",
                    }
                )

        layout["xaxis"] = _axis_style(x_label or x_key)
        layout["yaxis"] = _axis_style(y_label or y_col)
        layout["showlegend"] = len(traces) > 1
        return {"data": traces, "layout": layout}

    if chart_type == "line":
        rows = series[:200]
        x_vals = [str(r.get(x_key, "")) for r in rows]
        traces = []
        single_series = len(y_keys) == 1
        for idx, y_col in enumerate(y_keys[:5]):
            color = SERIES_COLORS[idx % len(SERIES_COLORS)]
            y_vals = [_safe_float(r.get(y_col)) for r in rows]
            trace: Dict[str, Any] = {
                "type": "scatter",
                "mode": "lines+markers",
                "name": y_col,
                "x": x_vals,
                "y": y_vals,
                "line": {"color": color, "width": 2.5},
                "marker": {"color": color, "size": 6},
                "hovertemplate": f"<b>%{{x}}</b><br>{y_col}: %{{y:,.2f}}<extra></extra>",
            }
            if single_series:
                trace["fill"] = "tozeroy"
                trace["fillcolor"] = "rgba(59, 130, 246, 0.14)"
            traces.append(trace)

        layout["xaxis"] = _axis_style(
            x_label or x_key,
            {"type": "category", "tickangle": -25 if len(rows) > 8 else 0},
        )
        layout["yaxis"] = _axis_style(y_label or ", ".join(y_keys))
        layout["showlegend"] = len(y_keys) > 1
        return {"data": traces, "layout": layout}

    # Default: Bar chart (single or grouped multi-series)
    rows = series[:25]
    x_vals = [str(r.get(x_key, "—")) for r in rows]
    use_horizontal = len(y_keys) == 1 and (
        len(rows) > 8 or any(len(lbl) > 16 for lbl in x_vals)
    )

    traces = []
    if use_horizontal:
        y_col = y_keys[0]
        rev_rows = list(reversed(rows))
        rev_labels = [str(r.get(x_key, "—")) for r in rev_rows]
        rev_vals = [_safe_float(r.get(y_col)) for r in rev_rows]
        traces.append(
            {
                "type": "bar",
                "orientation": "h",
                "name": y_col,
                "y": rev_labels,
                "x": rev_vals,
                "marker": {"color": "#3B82F6"},
                "hovertemplate": f"<b>%{{y}}</b><br>{y_col}: %{{x:,.2f}}<extra></extra>",
            }
        )
        layout["xaxis"] = _axis_style(y_label or y_col)
        layout["yaxis"] = _axis_style(x_label or x_key, {"type": "category"})
        layout["margin"] = {"l": 130, "r": 24, "t": 44, "b": 48}
        layout["showlegend"] = False
    else:
        for idx, y_col in enumerate(y_keys[:5]):
            color = SERIES_COLORS[idx % len(SERIES_COLORS)]
            y_vals = [_safe_float(r.get(y_col)) for r in rows]
            traces.append(
                {
                    "type": "bar",
                    "name": y_col,
                    "x": x_vals,
                    "y": y_vals,
                    "marker": {"color": color},
                    "hovertemplate": f"<b>%{{x}}</b><br>{y_col}: %{{y:,.2f}}<extra></extra>",
                }
            )
        layout["barmode"] = "group"
        layout["xaxis"] = _axis_style(
            x_label or x_key,
            {"type": "category", "tickangle": -25 if len(rows) > 5 else 0},
        )
        layout["yaxis"] = _axis_style(y_label or ", ".join(y_keys))
        layout["showlegend"] = len(y_keys) > 1

    return {"data": traces, "layout": layout}


def _compute_available_chart_types(
    chosen_type: ChartType,
    result: ExecutionResult,
    series: List[Dict[str, Any]],
    y_keys: List[str],
) -> List[ChartType]:
    """Return valid interactive chart view options for the computed result."""
    if chosen_type in ("kpi", "table"):
        return [chosen_type]

    options: List[ChartType] = [chosen_type]

    if result.result_type == "correlation":
        return ["scatter"]

    if result.result_type == "distribution":
        if result.columns and result.columns[0] == "bin_range":
            options = ["histogram"]
            if result.box_stats:
                options.append("box")
            return options
        options = ["bar"]
        if len(series) <= 8:
            options.append("pie")
        if chosen_type == "pie":
            options = ["pie", "bar"]
        return options

    if result.result_type == "missing_values":
        return ["bar"]

    if result.result_type == "table":
        if result.box_stats:
            for candidate in ("box", "bar", "line"):
                if candidate not in options:
                    options.append(candidate)
            return options
        if len(series) > 1:
            if "bar" not in options:
                options.append("bar")
            if "line" not in options:
                options.append("line")
            if len(series) <= 8 and len(y_keys) == 1 and "pie" not in options:
                options.append("pie")
        return options

    return options


def build_grounded_insights(
    question: str,
    plan: AnalysisPlan,
    result: ExecutionResult,
    validation: Optional[ResultValidationReport] = None,
) -> List[InsightItem]:
    """Generate factual, strictly data-grounded analytical insights from validated results."""
    insights: List[InsightItem] = []

    if validation is not None:
        if validation.validation_status == "failed":
            reason = "; ".join(validation.discrepancies) if validation.discrepancies else "Independent validation checks detected discrepancies."
            insights.append(
                InsightItem(
                    category="Validation Gate",
                    title="Verification failed — chart withheld",
                    detail=reason,
                    tone="error",
                )
            )
            return insights
        if validation.validation_status == "needs_review":
            warn_text = "; ".join(validation.warnings) if validation.warnings else "Result completed with warnings."
            insights.append(
                InsightItem(
                    category="Validation Review",
                    title=f"Passed {validation.checks_passed}/{validation.checks_total} checks with warnings",
                    detail=warn_text,
                    tone="warning",
                )
            )
        elif validation.verified:
            insights.append(
                InsightItem(
                    category="Reconciliation",
                    title=f"Verified across {validation.checks_passed}/{validation.checks_total} independent checks",
                    detail=(
                        f"Reconciled {result.filtered_row_count:,} matching row(s) out of "
                        f"{result.total_input_rows:,} total dataset rows in {result.execution_time_ms} ms."
                    ),
                    tone="success",
                )
            )

    if result.result_type == "empty":
        insights.append(
            InsightItem(
                category="Scope",
                title="No matching rows returned",
                detail=f"Applied filters matched 0 of {result.total_input_rows:,} rows.",
                tone="warning",
            )
        )
        return insights

    if result.result_type == "scalar":
        for m in result.metrics[:3]:
            insights.append(
                InsightItem(
                    category="Computed Metric",
                    title=m.label,
                    detail=f"Calculated {m.operation}({m.column}) = {m.formatted_value or _fmt(m.value)}.",
                    tone="primary",
                )
            )
        return insights

    if result.result_type == "correlation" and result.correlation:
        c = result.correlation
        if c.pearson_r is not None:
            direction = "positive" if c.pearson_r > 0 else "negative" if c.pearson_r < 0 else "neutral"
            r_sq = c.pearson_r ** 2 * 100.0
            insights.append(
                InsightItem(
                    category="Linear Association",
                    title=f"{c.strength_label} {direction} correlation (r = {_fmt(c.pearson_r)})",
                    detail=(
                        f"Across {c.sample_count:,} valid paired samples, {c.column_x} and {c.column_y} "
                        f"share {r_sq:.1f}% linear variance (R² = {c.pearson_r ** 2:.3f})."
                    ),
                    tone="primary",
                )
            )
        else:
            insights.append(
                InsightItem(
                    category="Correlation",
                    title="Insufficient variance or pairs",
                    detail=f"Only {c.sample_count:,} valid paired rows were available.",
                    tone="warning",
                )
            )
        return insights

    if result.result_type == "distribution":
        if result.box_stats:
            stat = result.box_stats[0]
            iqr = stat.q3 - stat.q1
            insights.append(
                InsightItem(
                    category="Spread & Quartiles",
                    title=f"Median {_fmt(stat.median)} (IQR {_fmt(iqr)})",
                    detail=(
                        f"25th–75th percentile spans {_fmt(stat.q1)} to {_fmt(stat.q3)}; "
                        f"full range is {_fmt(stat.min)} to {_fmt(stat.max)} across {stat.count:,} non-null values."
                    ),
                    tone="primary",
                )
            )
            if stat.outliers:
                insights.append(
                    InsightItem(
                        category="Outlier Detection",
                        title=f"{len(stat.outliers)} fence outlier(s) detected",
                        detail=(
                            f"Values outside whiskers [{_fmt(stat.lower_fence)}, {_fmt(stat.upper_fence)}] "
                            f"were flagged using the 1.5×IQR rule."
                        ),
                        tone="secondary",
                    )
                )
        elif result.rows and result.columns:
            key_col = result.columns[0]
            top = result.rows[0]
            insights.append(
                InsightItem(
                    category="Dominant Category",
                    title=f"{top.get(key_col)} leads with {_fmt(top.get('count'))} records",
                    detail=f"Accounts for {_fmt(top.get('share_pct'))}% of non-null values.",
                    tone="primary",
                )
            )
        return insights

    if result.result_type == "missing_values":
        total_missing = sum(int(r.get("missing_count", 0)) for r in result.rows)
        cols_with_nulls = [r for r in result.rows if int(r.get("missing_count", 0)) > 0]
        if total_missing == 0:
            insights.append(
                InsightItem(
                    category="Data Quality",
                    title="Zero missing values detected",
                    detail=f"All {len(result.rows)} inspected columns are 100% populated across {result.filtered_row_count:,} rows.",
                    tone="success",
                )
            )
        else:
            top = cols_with_nulls[0]
            insights.append(
                InsightItem(
                    category="Null Concentration",
                    title=f"Highest missing count in {top['column']}",
                    detail=f"{top['column']} has {int(top['missing_count']):,} missing entries ({top['missing_pct']}% of rows).",
                    tone="warning",
                )
            )
        return insights

    if result.result_type == "table" and result.rows and result.columns:
        group_cols = ([plan.time_column] if plan.time_column else []) + [
            c for c in plan.group_by if c != plan.time_column
        ]
        val_cols = [c for c in result.columns if c not in group_cols]
        primary_col = val_cols[0] if val_cols else None

        if primary_col:
            numeric_pairs = [
                (
                    " / ".join(str(r.get(g, "—")) for g in group_cols) if group_cols else str(idx + 1),
                    val,
                )
                for idx, r in enumerate(result.rows)
                if (val := _safe_float(r.get(primary_col))) is not None
            ]
            if numeric_pairs:
                if plan.time_column and len(numeric_pairs) >= 2:
                    first_lbl, first_v = numeric_pairs[0]
                    last_lbl, last_v = numeric_pairs[-1]
                    peak_lbl, peak_v = max(numeric_pairs, key=lambda p: p[1])
                    low_lbl, low_v = min(numeric_pairs, key=lambda p: p[1])
                    delta_txt = ""
                    if first_v != 0:
                        pct = ((last_v - first_v) / abs(first_v)) * 100.0
                        sign = "+" if pct >= 0 else ""
                        delta_txt = f" ({sign}{pct:.1f}% change from {first_lbl} to {last_lbl})"
                    insights.append(
                        InsightItem(
                            category="Trend Trajectory",
                            title=f"Peak in {peak_lbl} ({_fmt(peak_v)})",
                            detail=f"Lowest point was {low_lbl} ({_fmt(low_v)}); latest period {last_lbl} recorded {_fmt(last_v)}{delta_txt}.",
                            tone="primary",
                        )
                    )
                else:
                    top_lbl, top_v = max(numeric_pairs, key=lambda p: p[1])
                    low_lbl, low_v = min(numeric_pairs, key=lambda p: p[1])
                    total_sum = sum(v for _, v in numeric_pairs)
                    share_txt = ""
                    if (
                        plan.aggregations
                        and plan.aggregations[0].operation in ("sum", "count")
                        and total_sum > 0
                        and all(v >= 0 for _, v in numeric_pairs)
                        and not result.truncated
                    ):
                        share_txt = f" ({(top_v / total_sum) * 100.0:.1f}% of displayed total)"
                    insights.append(
                        InsightItem(
                            category="Group Comparison",
                            title=f"{top_lbl} ranks highest at {_fmt(top_v)}{share_txt}",
                            detail=(
                                f"Compared against {low_lbl} at {_fmt(low_v)} across "
                                f"{len(numeric_pairs)} returned group(s)."
                            ),
                            tone="primary",
                        )
                    )

        if result.box_stats:
            top_med = max(result.box_stats, key=lambda s: s.median)
            insights.append(
                InsightItem(
                    category="Distribution Comparison",
                    title=f"Highest group median: {top_med.label} ({_fmt(top_med.median)})",
                    detail=f"Interquartile range spans {_fmt(top_med.q1)} to {_fmt(top_med.q3)} (n={top_med.count:,}).",
                    tone="secondary",
                )
            )
        return insights

    if result.result_type == "records" and result.rows:
        insights.append(
            InsightItem(
                category="Record Selection",
                title=f"Displayed {result.returned_row_count:,} of {result.filtered_row_count:,} matching rows",
                detail=(
                    f"Sorted by {plan.sort.by} ({plan.sort.direction.upper()})."
                    if plan.sort
                    else "Returned matching dataset records in source order."
                ),
                tone="primary",
            )
        )

    return insights


def build_chart_payload(
    plan: AnalysisPlan,
    result: ExecutionResult,
    validation: Optional[ResultValidationReport] = None,
    chart_type_override: Optional[ChartType] = None,
) -> Optional[ChartPayload]:
    """Generate a Plotly-ready chart specification strictly from computed ExecutionResult data."""
    if not result.executed or result.result_type == "empty":
        return None

    validation_gate = validation.validation_status if validation is not None else "pending"
    insights = build_grounded_insights("", plan, result, validation)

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
            available_chart_types=["kpi"],
            plotly=None,
            insights=insights,
            validation_gate=validation_gate,
        )

    chart_type: ChartType = "table"
    title = plan.intent_summary
    x_key: Optional[str] = None
    y_keys: List[str] = []
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    series: List[Dict[str, Any]] = result.rows

    if result.result_type == "correlation" and result.correlation:
        cx, cy = result.correlation.column_x, result.correlation.column_y
        chart_type = "scatter"
        title = f"{cx} vs {cy} (r = {_fmt(result.correlation.pearson_r)})"
        x_key = cx
        y_keys = [cy]
        x_label = cx
        y_label = cy

    elif result.result_type == "distribution":
        if result.columns and result.columns[0] == "bin_range":
            chart_type = "box" if plan.recommended_chart == "box" and result.box_stats else "histogram"
            x_key = "bin_range"
            y_keys = ["count"]
            x_label = plan.required_columns[0] if plan.required_columns else "Value Range"
            y_label = "Value" if chart_type == "box" else "Count"
        elif result.columns:
            x_col = result.columns[0]
            chart_type = "pie" if plan.recommended_chart == "pie" and len(result.rows) <= 8 else "bar"
            x_key = x_col
            y_keys = ["count"]
            x_label = x_col
            y_label = "Count"
        else:
            return None

    elif result.result_type == "missing_values":
        chart_type = "bar"
        title = "Missing Values by Column"
        x_key = "column"
        y_keys = ["missing_count"]
        x_label = "Column"
        y_label = "Missing Count"

    elif result.result_type == "schema":
        chart_type = "table"
        title = "Dataset Schema Summary"
        x_key = "column"
        y_keys = ["non_null_count", "missing_count"]

    elif result.result_type == "table" and result.rows and result.columns:
        group_cols = ([plan.time_column] if plan.time_column else []) + [
            c for c in plan.group_by if c != plan.time_column
        ]
        x_col = group_cols[0] if group_cols else result.columns[0]
        if len(group_cols) > 1:
            series_rows: List[Dict[str, Any]] = []
            for row in result.rows:
                item = dict(row)
                item["_group_label"] = " / ".join(str(row.get(g, "—")) for g in group_cols)
                series_rows.append(item)
            series = series_rows
            x_key = "_group_label"
            x_label = " / ".join(group_cols)
        else:
            series = result.rows
            x_key = x_col
            x_label = x_col

        y_keys = [c for c in result.columns if c not in group_cols]
        if not y_keys:
            return None
        y_label = ", ".join(y_keys)

        if plan.recommended_chart == "box" and result.box_stats:
            chart_type = "box"
        elif plan.time_column:
            chart_type = "line" if len(series) > 1 else "bar"
        elif plan.recommended_chart == "pie" and len(series) <= 8 and len(y_keys) == 1:
            chart_type = "pie"
        elif plan.recommended_chart in ("bar", "line", "pie"):
            chart_type = plan.recommended_chart if len(series) > 1 else "bar"
        else:
            chart_type = "bar"

    elif result.result_type == "records" and result.rows and result.columns:
        numeric_cols = [
            col
            for col in result.columns
            if any(
                isinstance(r.get(col), (int, float)) and not isinstance(r.get(col), bool)
                for r in result.rows
            )
        ]
        label_cols = [col for col in result.columns if col not in numeric_cols]
        if plan.sort and plan.sort.by in numeric_cols and label_cols and len(result.rows) <= 25:
            chart_type = "bar"
            x_key = label_cols[0]
            y_keys = [plan.sort.by]
            x_label = label_cols[0]
            y_label = plan.sort.by
        else:
            chart_type = "table"
            x_key = result.columns[0]
            y_keys = numeric_cols[:2]
    else:
        return None

    available_types = _compute_available_chart_types(chart_type, result, series, y_keys)
    effective_type = chart_type
    if chart_type_override and chart_type_override in available_types:
        effective_type = chart_type_override

    plotly_fig = None
    if validation_gate != "failed":
        plotly_fig = _build_plotly_traces_and_layout(
            chart_type=effective_type,
            title=title,
            x_key=x_key,
            y_keys=y_keys,
            x_label=x_label,
            y_label=y_label,
            series=series,
            result=result,
        )

    return ChartPayload(
        chart_type=effective_type,
        title=title,
        x_key=x_key,
        y_keys=y_keys,
        x_label=x_label,
        y_label=y_label,
        series=series,
        available_chart_types=available_types,
        plotly=plotly_fig,
        insights=insights,
        validation_gate=validation_gate,
    )


def build_result_explanation(
    question: str,
    plan: AnalysisPlan,
    result: ExecutionResult,
    validation: Optional[ResultValidationReport] = None,
) -> str:
    """Build a concise, factual explanation strictly grounded in computed ExecutionResult data."""
    if validation is not None and validation.validation_status == "failed":
        reasons = "; ".join(validation.discrepancies) if validation.discrepancies else "Validation failed."
        return f"Validation failed — results cannot be marked verified. Discrepancies: {reasons}"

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
