"""Comprehensive tests for customizable AI dataset reports, selected workspace operations, PDF export, and history."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.database import get_db, init_db
from app.main import create_app
from app.routers.analysis import execute_saved_analysis
from app.routers.history import (
    delete_history_item,
    get_workspace_diagnostics,
    list_analysis_history,
    purge_workspace_data,
)
from app.routers.report import (
    delete_report,
    download_report,
    generate_analysis_report,
    generate_dataset_report,
    get_dataset_report_operations,
    get_or_create_analysis_report,
    get_report,
    list_reports,
    regenerate_existing_report,
)
from app.schemas.report import ALL_REPORT_SECTIONS, GenerateDatasetReportRequest, GenerateReportRequest
from app.services.chart_renderer import render_chart_png

SAMPLE_CSV = (
    "order_id,order_date,region,revenue,units\n"
    "1,2026-07-01,North,120.5,4\n"
    "2,2026-07-15,South,250.0,10\n"
    "3,2026-08-03,North,310.0,12\n"
    "4,2026-08-19,West,95.0,3\n"
    "5,2026-09-02,East,480.0,16\n"
)

OTHER_CSV = (
    "employee,department,salary\n"
    "Alice,Engineering,120000\n"
    "Bob,Sales,90000\n"
)


def _setup_env(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    db_file = tmp_path / "phase7_test.db"
    upload_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    upload_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("REPORTS_DIR", str(reports_dir))
    # Clear GEMINI_API_KEY in unit tests so offline deterministic narrative is exercised deterministically
    monkeypatch.setenv("GEMINI_API_KEY", "your_gemini_api_key_here")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()
    init_db(db_file)
    return upload_dir, reports_dir


def _seed_dataset(upload_dir: Path, filename: str = "regional_sales.csv", csv_text: str = SAMPLE_CSV) -> str:
    dataset_id = str(uuid.uuid4())
    csv_path = upload_dir / f"{dataset_id}.csv"
    csv_path.write_text(csv_text, encoding="utf-8")

    if filename == "regional_sales.csv":
        profile = {
            "dataset_id": dataset_id,
            "filename": filename,
            "file_size_bytes": csv_path.stat().st_size,
            "row_count": 5,
            "column_count": 5,
            "encoding": "utf-8-sig",
            "delimiter": ",",
            "type_breakdown": {"numeric": 3, "datetime": 1, "categorical": 1, "string": 0, "boolean": 0},
            "quality": {
                "status": "passed",
                "missing_cells": 0,
                "missing_pct": 0.0,
                "total_cells": 25,
                "duplicate_rows": 0,
                "duplicate_pct": 0.0,
                "empty_columns": [],
                "constant_columns": [],
                "warnings": [],
            },
            "columns": [
                {"name": "order_id", "dtype": "int64", "inferred_type": "numeric", "missing_count": 0, "missing_pct": 0.0, "unique_count": 5, "mean": 3.0, "median": 3.0, "std": 1.58, "min": 1, "max": 5, "q25": 2.0, "q75": 4.0, "mode": 1},
                {"name": "order_date", "dtype": "object", "inferred_type": "datetime", "missing_count": 0, "missing_pct": 0.0, "unique_count": 5, "min": "2026-07-01", "max": "2026-09-02"},
                {"name": "region", "dtype": "object", "inferred_type": "categorical", "missing_count": 0, "missing_pct": 0.0, "unique_count": 4, "mode": "North", "top_values": [{"value": "North", "count": 2}, {"value": "South", "count": 1}]},
                {"name": "revenue", "dtype": "float64", "inferred_type": "numeric", "missing_count": 0, "missing_pct": 0.0, "unique_count": 5, "mean": 251.1, "median": 250.0, "std": 156.92, "min": 95.0, "max": 480.0, "q25": 120.5, "q75": 310.0, "mode": 95.0},
                {"name": "units", "dtype": "int64", "inferred_type": "numeric", "missing_count": 0, "missing_pct": 0.0, "unique_count": 5, "mean": 9.0, "median": 10.0, "std": 5.47, "min": 3, "max": 16, "q25": 4.0, "q75": 12.0, "mode": 3},
            ],
            "created_at": "2026-12-05 12:00:00",
        }
        row_count, col_count = 5, 5
    else:
        profile = {
            "dataset_id": dataset_id,
            "filename": filename,
            "file_size_bytes": csv_path.stat().st_size,
            "row_count": 2,
            "column_count": 3,
            "encoding": "utf-8-sig",
            "delimiter": ",",
            "type_breakdown": {"numeric": 1, "datetime": 0, "categorical": 2, "string": 0, "boolean": 0},
            "quality": {"status": "passed", "missing_cells": 0, "missing_pct": 0.0, "total_cells": 6, "duplicate_rows": 0, "duplicate_pct": 0.0, "warnings": []},
            "columns": [
                {"name": "employee", "dtype": "object", "inferred_type": "categorical", "missing_count": 0, "missing_pct": 0.0, "unique_count": 2, "mode": "Alice", "top_values": [{"value": "Alice", "count": 1}]},
                {"name": "department", "dtype": "object", "inferred_type": "categorical", "missing_count": 0, "missing_pct": 0.0, "unique_count": 2, "mode": "Engineering", "top_values": [{"value": "Engineering", "count": 1}]},
                {"name": "salary", "dtype": "int64", "inferred_type": "numeric", "missing_count": 0, "missing_pct": 0.0, "unique_count": 2, "mean": 105000.0, "median": 105000.0, "std": 21213.2, "min": 90000, "max": 120000, "q25": 97500.0, "q75": 112500.0, "mode": 90000},
            ],
            "created_at": "2026-12-05 12:00:00",
        }
        row_count, col_count = 2, 3

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO datasets (id, filename, stored_path, file_size_bytes, row_count, column_count, profile_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (dataset_id, filename, str(csv_path), csv_path.stat().st_size, row_count, col_count, json.dumps(profile)),
        )
    return dataset_id


def _seed_analysis(
    dataset_id: str,
    *,
    question: str,
    intent_summary: str,
    plan_payload: Dict[str, Any],
    execute: bool = True,
) -> str:
    conv_id = str(uuid.uuid4())
    analysis_id = str(uuid.uuid4())
    envelope = {
        "parsed_query": {
            "cleaned_question": question,
            "detected_intents": [plan_payload.get("analysis_type", "metric")],
            "matched_columns": plan_payload.get("required_columns", []),
            "requested_limit": None,
            "time_granularity_hint": None,
        },
        "plan": {
            "supported": True,
            "unsupported_reason": None,
            "intent_summary": intent_summary,
            "selected_columns": [],
            "filters": [],
            "group_by": [],
            "time_column": None,
            "time_granularity": None,
            "aggregations": [],
            "correlation_columns": [],
            "sort": None,
            "limit": None,
            "steps": ["Execute deterministic calculation"],
            **plan_payload,
        },
        "plan_validation": {
            "valid": True,
            "status": "valid",
            "checks": [{"name": "schema_check", "passed": True, "detail": "All columns exist."}],
            "errors": [],
            "warnings": [],
        },
        "status": "planned",
        "planner_source": "gemini",
    }

    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO conversations (id, dataset_id, title) VALUES (?, ?, ?)",
            (conv_id, dataset_id, "Workspace Session"),
        )
        conn.execute(
            """
            INSERT INTO analyses (id, dataset_id, conversation_id, question, plan_json, validation_status)
            VALUES (?, ?, ?, ?, ?, 'pending')
            """,
            (analysis_id, dataset_id, conv_id, question, json.dumps(envelope)),
        )

    if execute:
        execute_saved_analysis(analysis_id)
    return analysis_id


def test_dataset_report_selected_operations_sections_and_pdf(tmp_path: Path, monkeypatch) -> None:
    upload_dir, reports_dir = _setup_env(tmp_path, monkeypatch)
    sales_ds = _seed_dataset(upload_dir, "regional_sales.csv", SAMPLE_CSV)
    hr_ds = _seed_dataset(upload_dir, "employees.csv", OTHER_CSV)

    op1 = _seed_analysis(
        sales_ds,
        question="Compare total revenue across regions",
        intent_summary="Total revenue by region",
        plan_payload={
            "analysis_type": "comparison",
            "required_columns": ["region", "revenue"],
            "group_by": ["region"],
            "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
            "sort": {"by": "total_revenue", "direction": "desc"},
            "recommended_chart": "bar",
        },
        execute=True,
    )
    op2 = _seed_analysis(
        sales_ds,
        question="Show monthly revenue trend",
        intent_summary="Monthly revenue trend",
        plan_payload={
            "analysis_type": "trend",
            "required_columns": ["order_date", "revenue"],
            "time_column": "order_date",
            "time_granularity": "month",
            "aggregations": [{"column": "revenue", "operation": "sum", "alias": "monthly_revenue"}],
            "recommended_chart": "line",
        },
        execute=True,
    )
    hr_op = _seed_analysis(
        hr_ds,
        question="Average salary by department",
        intent_summary="Average salary by department",
        plan_payload={
            "analysis_type": "comparison",
            "required_columns": ["department", "salary"],
            "group_by": ["department"],
            "aggregations": [{"column": "salary", "operation": "mean", "alias": "avg_salary"}],
            "recommended_chart": "bar",
        },
        execute=True,
    )

    # Operations endpoint strictly scopes to selected dataset
    sales_ops = get_dataset_report_operations(sales_ds)
    assert sales_ops.total == 2
    assert {o.analysis_id for o in sales_ops.operations} == {op1, op2}
    assert hr_op not in {o.analysis_id for o in sales_ops.operations}

    # Cross-dataset operation selection must be rejected
    with pytest.raises(HTTPException) as exc_info:
        generate_dataset_report(
            sales_ds,
            GenerateDatasetReportRequest(selected_operation_ids=[hr_op]),
        )
    assert exc_info.value.status_code == 400

    # Generate report selecting ONLY op1 (op2 must NOT appear!) and excluding exploratory_data_analysis
    selected_sections = [
        "executive_summary",
        "dataset_overview",
        "analysis_results",
        "visualizations",
        "key_insights",
        "data_quality",
        "conclusion_recommendations",
    ]
    report = generate_dataset_report(
        sales_ds,
        GenerateDatasetReportRequest(
            title="Executive Regional Revenue Report",
            author="Elena Rostova",
            sections=selected_sections,
            selected_operation_ids=[op1],
        ),
    )

    assert report.title == "Executive Regional Revenue Report"
    assert report.dataset_id == sales_ds
    assert report.metadata.author == "Elena Rostova"
    assert report.metadata.verified is True
    assert report.exploratory_data_analysis is None  # Excluded section omitted!
    assert report.dataset_overview is not None
    assert report.dataset_overview.row_count == 5
    assert report.data_quality is not None
    assert report.data_quality.cleaning_performed is False
    assert report.data_quality.records_before_cleaning == 5
    assert report.data_quality.records_after_cleaning == 5

    # Only op1 included
    assert report.analysis_results is not None
    assert len(report.analysis_results.selected_operations) == 1
    assert report.analysis_results.selected_operations[0].analysis_id == op1
    assert "480" in report.analysis_results.selected_operations[0].result_summary or "430.5" in str(
        report.analysis_results.selected_operations[0].rows
    )

    # Visualization from op1 included and chart PNG renders cleanly
    assert report.visualizations is not None
    assert len(report.visualizations.charts) == 1
    assert report.visualizations.charts[0].analysis_id == op1
    png_bytes = render_chart_png(report.visualizations.charts[0].chart.model_dump())
    assert png_bytes is not None and png_bytes.startswith(b"\x89PNG")

    # Actual PDF generated on disk and downloadable
    saved_pdf = reports_dir / f"{report.id}.pdf"
    assert saved_pdf.exists()
    pdf_resp = download_report(report.id, format="pdf")
    assert pdf_resp.media_type == "application/pdf"
    assert pdf_resp.body.startswith(b"%PDF-")
    assert len(pdf_resp.body) > 3000

    # Verify History persists and lists metadata
    hist_list = list_reports()
    assert hist_list.total == 1
    assert hist_list.reports[0].id == report.id
    assert hist_list.reports[0].pdf_available is True
    assert hist_list.reports[0].selected_operations_count == 1

    # Regenerate adding EDA section & both operations
    regen = regenerate_existing_report(
        report.id,
        GenerateDatasetReportRequest(
            title="Full Regional & Trend Report",
            author="Lead Analyst",
            sections=list(ALL_REPORT_SECTIONS),
            selected_operation_ids=[op1, op2],
        ),
    )
    assert regen.exploratory_data_analysis is not None
    assert len(regen.exploratory_data_analysis.numeric_stats) == 3
    assert len(regen.analysis_results.selected_operations) == 2
    assert len(regen.visualizations.charts) == 2

    # CSV download
    csv_resp = download_report(report.id, format="csv")
    parsed_csv = list(csv.reader(io.StringIO(csv_resp.body.decode("utf-8"))))
    assert parsed_csv[0][0] == "operation"

    # Delete removes DB row AND disk PDF
    del_res = delete_report(report.id)
    assert del_res.deleted is True
    assert not saved_pdf.exists()
    assert list_reports().total == 0


def test_report_never_marks_failed_validation_as_verified_and_rejects_unexecuted(
    tmp_path: Path, monkeypatch
) -> None:
    upload_dir, _ = _setup_env(tmp_path, monkeypatch)
    sales_ds = _seed_dataset(upload_dir, "regional_sales.csv", SAMPLE_CSV)
    unexec_id = _seed_analysis(
        sales_ds,
        question="Pending plan only",
        intent_summary="Pending plan",
        plan_payload={"analysis_type": "metric", "required_columns": ["revenue"], "aggregations": [{"column": "revenue", "operation": "mean"}]},
        execute=False,
    )

    with pytest.raises(HTTPException) as exc_info:
        get_or_create_analysis_report(unexec_id)
    assert exc_info.value.status_code == 400

    exec_id = _seed_analysis(
        sales_ds,
        question="Total revenue by region",
        intent_summary="Total revenue by region",
        plan_payload={
            "analysis_type": "comparison",
            "required_columns": ["region", "revenue"],
            "group_by": ["region"],
            "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
            "recommended_chart": "bar",
        },
        execute=True,
    )
    failed_validation = {
        "analysis_id": exec_id,
        "validation_status": "failed",
        "verified": False,
        "checks_passed": 1,
        "checks_total": 2,
        "checks": [
            {
                "name": "independent_aggregation",
                "passed": False,
                "status": "failed",
                "expected": 430.5,
                "actual": 999.0,
                "detail": "Tampered mismatch detected for North.",
            }
        ],
        "discrepancies": ["Tampered mismatch detected for North."],
        "warnings": [],
        "validated_at": "2026-12-05 12:15:00",
    }
    with get_db() as conn:
        conn.execute(
            "UPDATE analyses SET validation_status = 'failed', validation_json = ?, chart_json = NULL, insight_text = NULL WHERE id = ?",
            (json.dumps(failed_validation), exec_id),
        )

    rep = get_or_create_analysis_report(exec_id)
    assert rep.metadata.verified is False
    assert rep.metadata.validation_status == "failed"
    assert "FAILED" in rep.validation_summary
    assert "Verified: `No`" in rep.markdown_content
    assert "Tampered mismatch detected for North." in rep.discrepancies


def test_history_filtering_legacy_migration_and_workspace_purge(tmp_path: Path, monkeypatch) -> None:
    upload_dir, reports_dir = _setup_env(tmp_path, monkeypatch)
    sales_ds = _seed_dataset(upload_dir, "regional_sales.csv", SAMPLE_CSV)
    op_exec = _seed_analysis(
        sales_ds,
        question="Compare revenue by region",
        intent_summary="Compare revenue by region",
        plan_payload={
            "analysis_type": "comparison",
            "required_columns": ["region", "revenue"],
            "group_by": ["region"],
            "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
            "recommended_chart": "bar",
        },
        execute=True,
    )
    op_pending = _seed_analysis(
        sales_ds,
        question="Pending units query",
        intent_summary="Pending units query",
        plan_payload={"analysis_type": "metric", "required_columns": ["units"], "aggregations": [{"column": "units", "operation": "sum"}]},
        execute=False,
    )

    rep = generate_dataset_report(
        sales_ds,
        GenerateDatasetReportRequest(selected_operation_ids=[op_exec]),
    )
    assert (reports_dir / f"{rep.id}.pdf").exists()

    app = create_app()
    status_route = next(r for r in app.routes if getattr(r, "path", None) == "/api/status")
    status_payload = status_route.endpoint()
    assert status_payload["phase"] == "Phase 7 - Reports & Testing"
    assert status_payload["modules"]["reports_and_history"] == "ready"

    all_hist = list_analysis_history()
    assert all_hist.total == 2
    assert all_hist.summary["passed"] == 1
    assert all_hist.summary["pending"] == 1

    diag = get_workspace_diagnostics()
    assert diag.counts.datasets == 1
    assert diag.counts.analyses == 2
    assert diag.counts.reports == 1

    del_item = delete_history_item(op_pending)
    assert del_item.deleted is True
    assert list_analysis_history().total == 1

    purge_res = purge_workspace_data()
    assert purge_res.purged is True
    assert purge_res.deleted_datasets == 1
    assert purge_res.deleted_reports == 1
    assert list(upload_dir.iterdir()) == []
    assert list(reports_dir.iterdir()) == []

    # Verify legacy reports schema migration works cleanly
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE datasets (id TEXT PRIMARY KEY, filename TEXT, stored_path TEXT, file_size_bytes INTEGER, row_count INTEGER, column_count INTEGER, profile_json TEXT, created_at TEXT);
        CREATE TABLE analyses (id TEXT PRIMARY KEY, dataset_id TEXT, question TEXT, plan_json TEXT, result_json TEXT, validation_status TEXT, validation_json TEXT, chart_json TEXT, insight_text TEXT, created_at TEXT);
        CREATE TABLE reports (id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL, title TEXT NOT NULL, format TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT);
        INSERT INTO datasets VALUES ('d1', 'a.csv', 'a.csv', 10, 1, 1, '{}', '2026-01-01');
        INSERT INTO analyses VALUES ('a1', 'd1', 'q', '{}', '{}', 'passed', '{}', NULL, 'ok', '2026-01-01');
        INSERT INTO reports VALUES ('r1', 'a1', 'Legacy Report', 'markdown', '# Legacy', '2026-01-01');
        """
    )
    conn.close()
    init_db(legacy_db)
    migrated = sqlite3.connect(str(legacy_db))
    cols = {r[1] for r in migrated.execute("PRAGMA table_info(reports)").fetchall()}
    rows = migrated.execute("SELECT id, dataset_id, analysis_id FROM reports").fetchall()
    migrated.close()
    assert {"dataset_id", "pdf_path", "sections_json", "selected_operation_ids_json"}.issubset(cols)
    assert rows == [("r1", "d1", "a1")]
