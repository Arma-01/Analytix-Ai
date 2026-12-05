"""Unit tests for dynamic query planning normalization, new execution modes, validation, and presentation."""

from pathlib import Path
from typing import Any, Dict

from app.schemas.analysis import AnalysisPlan
from app.services.executor import execute_analysis_plan
from app.services.planner import normalize_analysis_plan, validate_analysis_plan
from app.services.result_presenter import build_chart_payload, build_result_explanation
from app.services.validator import validate_execution_result

CSV_DATA = (
    "employee_name,department,age,salary,product,region,sale_date,revenue\n"
    "Alice,Engineering,30,120000,Alpha,North,2025-01-10,5000\n"
    "Bob,Engineering,35,100000,Beta,South,2025-01-20,3000\n"
    "Charlie,Sales,28,80000,Alpha,North,2025-02-05,7000\n"
    "Diana,Sales,40,90000,Gamma,West,2025-02-15,4000\n"
    "Evan,HR,,60000,Beta,South,2025-03-01,2000\n"
    "Fiona,Engineering,45,140000,Alpha,West,2025-03-18,\n"
)


def _profile() -> Dict[str, Any]:
    return {
        "filename": "company.csv",
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "columns": [
            {"name": "employee_name", "inferred_type": "string"},
            {"name": "department", "inferred_type": "categorical"},
            {"name": "age", "inferred_type": "numeric"},
            {"name": "salary", "inferred_type": "numeric"},
            {"name": "product", "inferred_type": "categorical"},
            {"name": "region", "inferred_type": "categorical"},
            {"name": "sale_date", "inferred_type": "datetime"},
            {"name": "revenue", "inferred_type": "numeric"},
        ],
    }


def _write_csv(tmp_path: Path) -> Path:
    p = tmp_path / "company.csv"
    p.write_text(CSV_DATA, encoding="utf-8")
    return p


def test_normalize_resolves_case_and_records_and_sort_alias() -> None:
    profile = _profile()
    raw = AnalysisPlan(
        supported=True,
        intent_summary="Show employees in Engineering earning > 90000",
        analysis_type="metric",
        filters=[
            {"column": "Department", "operator": "eq", "value": "Engineering"},
            {"column": "Salary", "operator": "gt", "value": 90000},
        ],
        selected_columns=["Employee Name", "Salary"],
        sort={"by": "Salary", "direction": "desc"},
        recommended_chart="table",
    )
    norm = normalize_analysis_plan(raw, profile)
    assert norm.analysis_type == "records"
    assert norm.filters[0].column == "department"
    assert norm.filters[1].column == "salary"
    assert norm.selected_columns == ["employee_name", "salary"]
    assert norm.sort is not None and norm.sort.by == "salary"
    val = validate_analysis_plan(norm, profile)
    assert val.valid is True


def test_missing_values_schema_and_records_execution_and_validation(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    profile = _profile()

    # 1. Missing values
    mv_plan = AnalysisPlan(
        supported=True,
        intent_summary="Inspect missing values across all columns",
        analysis_type="missing_values",
        recommended_chart="bar",
    )
    assert validate_analysis_plan(mv_plan, profile).valid is True
    mv_res = execute_analysis_plan(mv_plan, profile, csv_path)
    assert mv_res.result_type == "missing_values"
    mv_by_col = {r["column"]: r["missing_count"] for r in mv_res.rows}
    assert mv_by_col["age"] == 1
    assert mv_by_col["revenue"] == 1
    assert mv_by_col["salary"] == 0
    mv_val = validate_execution_result("mv-1", mv_plan, mv_res, profile, csv_path)
    assert mv_val.verified is True
    assert build_chart_payload(mv_plan, mv_res) is not None
    assert "2 total missing" in build_result_explanation("Are there missing values?", mv_plan, mv_res, mv_val)

    # 2. Schema inspection
    sc_plan = AnalysisPlan(
        supported=True,
        intent_summary="List all columns and types",
        analysis_type="schema",
        recommended_chart="table",
    )
    assert validate_analysis_plan(sc_plan, profile).valid is True
    sc_res = execute_analysis_plan(sc_plan, profile, csv_path)
    assert sc_res.result_type == "schema"
    assert len(sc_res.rows) == 8
    sc_val = validate_execution_result("sc-1", sc_plan, sc_res, profile, csv_path)
    assert sc_val.verified is True

    # 3. Row-level filtering and ranking
    rec_plan = AnalysisPlan(
        supported=True,
        intent_summary="Top 2 employees in Engineering by salary",
        analysis_type="records",
        required_columns=["employee_name", "department", "salary"],
        selected_columns=["employee_name", "department", "salary"],
        filters=[{"column": "department", "operator": "eq", "value": "Engineering"}],
        sort={"by": "salary", "direction": "desc"},
        limit=2,
        recommended_chart="bar",
    )
    assert validate_analysis_plan(rec_plan, profile).valid is True
    rec_res = execute_analysis_plan(rec_plan, profile, csv_path)
    assert rec_res.result_type == "records"
    assert rec_res.filtered_row_count == 3
    assert rec_res.returned_row_count == 2
    assert rec_res.rows[0]["employee_name"] == "Fiona"
    assert rec_res.rows[0]["salary"] == 140000
    rec_val = validate_execution_result("rec-1", rec_plan, rec_res, profile, csv_path)
    assert rec_val.validation_status == "needs_review"  # truncated due to limit=2
    assert rec_val.discrepancies == []
    chart = build_chart_payload(rec_plan, rec_res)
    assert chart is not None and chart.chart_type == "bar"


def test_partial_month_filter_consistency(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    profile = _profile()
    plan = AnalysisPlan(
        supported=True,
        intent_summary="Total revenue in 2025-01",
        analysis_type="metric",
        required_columns=["sale_date", "revenue"],
        filters=[{"column": "sale_date", "operator": "eq", "value": "2025-01"}],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "jan_revenue"}],
        recommended_chart="kpi",
    )
    res = execute_analysis_plan(plan, profile, csv_path)
    assert res.filtered_row_count == 2
    assert res.metrics[0].value == 8000.0
    val = validate_execution_result("dt-1", plan, res, profile, csv_path)
    assert val.verified is True
