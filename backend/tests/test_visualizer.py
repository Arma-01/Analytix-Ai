"""Phase 6 tests for Plotly visualization specs, box plots, grounded insights, and validation gating."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict

from app.config import get_settings
from app.database import get_db, init_db
from app.main import create_app
from app.routers.analysis import execute_saved_analysis, get_analysis_visualization
from app.routers.profiling import get_dataset_profile
from app.schemas.analysis import AnalysisPlan, ResultValidationReport
from app.services.executor import execute_analysis_plan
from app.services.validator import validate_execution_result
from app.services.visualizer import build_chart_payload, build_grounded_insights

SAMPLE_CSV = (
    "order_id,order_date,region,revenue,units\n"
    "1,2026-07-01,North,100,2\n"
    "2,2026-07-10,North,120,3\n"
    "3,2026-07-15,North,140,4\n"
    "4,2026-07-20,North,500,15\n"
    "5,2026-08-01,South,200,5\n"
    "6,2026-08-12,South,240,6\n"
    "7,2026-08-20,South,260,7\n"
    "8,2026-09-05,West,300,8\n"
)


def _sample_profile() -> Dict[str, Any]:
    return {
        "dataset_id": "ds-vis",
        "filename": "sales.csv",
        "row_count": 8,
        "column_count": 5,
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "columns": [
            {"name": "order_id", "inferred_type": "numeric"},
            {"name": "order_date", "inferred_type": "datetime"},
            {"name": "region", "inferred_type": "categorical"},
            {"name": "revenue", "inferred_type": "numeric"},
            {"name": "units", "inferred_type": "numeric"},
        ],
    }


def test_visualizer_generates_all_six_plotly_chart_types(tmp_path: Path) -> None:
    csv_path = tmp_path / "sales.csv"
    csv_path.write_text(SAMPLE_CSV, encoding="utf-8")
    profile = _sample_profile()

    # 1 & 2. Bar + Pie from grouped comparison
    bar_plan = AnalysisPlan(
        supported=True,
        intent_summary="Total revenue by region",
        analysis_type="comparison",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        recommended_chart="bar",
    )
    bar_res = execute_analysis_plan(bar_plan, profile, csv_path)
    bar_val = validate_execution_result("a-bar", bar_plan, bar_res, profile, csv_path)
    bar_chart = build_chart_payload(bar_plan, bar_res, validation=bar_val)
    assert bar_chart is not None
    assert bar_chart.chart_type == "bar"
    assert bar_chart.validation_gate == "passed"
    assert bar_chart.plotly["data"][0]["type"] == "bar"
    assert set(["bar", "line", "pie"]).issubset(set(bar_chart.available_chart_types))
    assert any(ins.tone == "success" for ins in bar_chart.insights)

    pie_chart = build_chart_payload(bar_plan, bar_res, validation=bar_val, chart_type_override="pie")
    assert pie_chart is not None
    assert pie_chart.chart_type == "pie"
    assert pie_chart.plotly["data"][0]["type"] == "pie"

    # 3. Line chart from time-series trend
    line_plan = AnalysisPlan(
        supported=True,
        intent_summary="Monthly revenue trend",
        analysis_type="trend",
        required_columns=["order_date", "revenue"],
        time_column="order_date",
        time_granularity="month",
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "monthly_revenue"}],
        recommended_chart="line",
    )
    line_res = execute_analysis_plan(line_plan, profile, csv_path)
    line_val = validate_execution_result("a-line", line_plan, line_res, profile, csv_path)
    line_chart = build_chart_payload(line_plan, line_res, validation=line_val)
    assert line_chart is not None
    assert line_chart.chart_type == "line"
    assert line_chart.plotly["data"][0]["type"] == "scatter"
    assert line_chart.plotly["data"][0]["mode"] == "lines+markers"
    assert any(ins.category == "Trend Trajectory" for ins in line_chart.insights)

    # 4 & 5. Histogram + Box Plot from numeric distribution
    hist_plan = AnalysisPlan(
        supported=True,
        intent_summary="Distribution of revenue",
        analysis_type="distribution",
        required_columns=["revenue"],
        recommended_chart="histogram",
    )
    hist_res = execute_analysis_plan(hist_plan, profile, csv_path)
    assert len(hist_res.box_stats) == 1
    assert hist_res.box_stats[0].q1 <= hist_res.box_stats[0].median <= hist_res.box_stats[0].q3
    hist_val = validate_execution_result("a-hist", hist_plan, hist_res, profile, csv_path)
    hist_chart = build_chart_payload(hist_plan, hist_res, validation=hist_val)
    assert hist_chart is not None
    assert hist_chart.chart_type == "histogram"
    assert "box" in hist_chart.available_chart_types
    assert hist_chart.plotly["data"][0]["type"] == "bar"

    box_chart = build_chart_payload(hist_plan, hist_res, validation=hist_val, chart_type_override="box")
    assert box_chart is not None
    assert box_chart.chart_type == "box"
    assert box_chart.plotly["data"][0]["type"] == "box"
    assert any(t["type"] == "scatter" and t["name"] == "Outliers" for t in box_chart.plotly["data"])

    # Grouped Box Plot
    grouped_box_plan = AnalysisPlan(
        supported=True,
        intent_summary="Revenue distribution by region",
        analysis_type="comparison",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "median", "alias": "median_revenue"}],
        recommended_chart="box",
    )
    grouped_box_res = execute_analysis_plan(grouped_box_plan, profile, csv_path)
    assert len(grouped_box_res.box_stats) == 3
    grouped_box_chart = build_chart_payload(grouped_box_plan, grouped_box_res)
    assert grouped_box_chart is not None
    assert grouped_box_chart.chart_type == "box"
    assert sum(1 for t in grouped_box_chart.plotly["data"] if t["type"] == "box") == 3

    # 6. Scatter plot with regression fit from correlation
    corr_plan = AnalysisPlan(
        supported=True,
        intent_summary="Correlation between units and revenue",
        analysis_type="correlation",
        required_columns=["units", "revenue"],
        correlation_columns=["units", "revenue"],
        recommended_chart="scatter",
    )
    corr_res = execute_analysis_plan(corr_plan, profile, csv_path)
    corr_val = validate_execution_result("a-corr", corr_plan, corr_res, profile, csv_path)
    corr_chart = build_chart_payload(corr_plan, corr_res, validation=corr_val)
    assert corr_chart is not None
    assert corr_chart.chart_type == "scatter"
    assert corr_chart.plotly["data"][0]["mode"] == "markers"
    assert corr_chart.plotly["data"][1]["name"] == "Linear Fit"


def test_visualizer_withholds_chart_when_validation_fails(tmp_path: Path) -> None:
    csv_path = tmp_path / "sales.csv"
    csv_path.write_text(SAMPLE_CSV, encoding="utf-8")
    profile = _sample_profile()

    plan = AnalysisPlan(
        supported=True,
        intent_summary="Total revenue by region",
        analysis_type="comparison",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        recommended_chart="bar",
    )
    res = execute_analysis_plan(plan, profile, csv_path)
    failed_val = ResultValidationReport(
        analysis_id="a-fail",
        validation_status="failed",
        verified=False,
        checks_passed=2,
        checks_total=4,
        checks=[],
        discrepancies=["Aggregation mismatch detected in independent check."],
        warnings=[],
        validated_at="2026-12-05 12:00:00",
    )

    chart = build_chart_payload(plan, res, validation=failed_val)
    assert chart is not None
    assert chart.validation_gate == "failed"
    assert chart.plotly is None
    assert any(ins.tone == "error" for ins in chart.insights)
    insights = build_grounded_insights("Total revenue by region", plan, res, failed_val)
    assert insights[0].category == "Validation Gate"


def test_visualization_endpoint_and_status_phase_6(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "vis_test.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()
    init_db(db_file)

    app = create_app()
    status_route = next(r for r in app.routes if getattr(r, "path", None) == "/api/status")
    status_payload = status_route.endpoint()
    assert status_payload["modules"]["visualization"] == "ready"
    assert status_payload["phase"].startswith("Phase ")

    dataset_id = str(uuid.uuid4())
    csv_path = upload_dir / f"{dataset_id}.csv"
    csv_path.write_text(SAMPLE_CSV, encoding="utf-8")
    profile = {**_sample_profile(), "dataset_id": dataset_id}

    analysis_id = str(uuid.uuid4())
    conv_id = str(uuid.uuid4())
    envelope = {
        "parsed_query": {
            "cleaned_question": "Compare revenue by region",
            "detected_intents": ["comparison", "sum"],
            "matched_columns": ["region", "revenue"],
            "requested_limit": None,
            "time_granularity_hint": None,
        },
        "plan": {
            "supported": True,
            "unsupported_reason": None,
            "intent_summary": "Compare total revenue by region",
            "analysis_type": "comparison",
            "required_columns": ["region", "revenue"],
            "selected_columns": [],
            "filters": [],
            "group_by": ["region"],
            "time_column": None,
            "time_granularity": None,
            "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
            "correlation_columns": [],
            "sort": {"by": "total_revenue", "direction": "desc"},
            "limit": None,
            "recommended_chart": "bar",
            "steps": ["Group by region", "Sum revenue"],
        },
        "plan_validation": {
            "valid": True,
            "status": "valid",
            "checks": [],
            "errors": [],
            "warnings": [],
        },
        "status": "planned",
        "execution_error": None,
        "planner_source": "gemini",
    }

    with get_db(db_file) as conn:
        conn.execute(
            """
            INSERT INTO datasets (id, filename, stored_path, file_size_bytes, row_count, column_count, profile_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (dataset_id, "sales.csv", str(csv_path), csv_path.stat().st_size, 8, 5, json.dumps(profile)),
        )
        conn.execute(
            "INSERT INTO conversations (id, dataset_id, title) VALUES (?, ?, ?)",
            (conv_id, dataset_id, "Compare revenue by region"),
        )
        conn.execute(
            """
            INSERT INTO analyses (id, dataset_id, conversation_id, question, plan_json, validation_status)
            VALUES (?, ?, ?, ?, ?, 'pending')
            """,
            (analysis_id, dataset_id, conv_id, "Compare revenue by region", json.dumps(envelope)),
        )

    assert get_dataset_profile(dataset_id)["filename"] == "sales.csv"

    exec_resp = execute_saved_analysis(analysis_id)
    assert exec_resp.chart is not None
    assert exec_resp.chart.validation_gate == "passed"
    assert exec_resp.chart.plotly["data"][0]["type"] == "bar"

    vis_pie = get_analysis_visualization(analysis_id, chart_type="pie")
    assert vis_pie.chart_type == "pie"
    assert vis_pie.plotly["data"][0]["type"] == "pie"
