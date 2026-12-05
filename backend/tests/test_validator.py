"""Phase 5 tests for independent pure-Python result validation and discrepancy detection."""

from pathlib import Path
from typing import Any, Dict

from app.schemas.analysis import AnalysisPlan
from app.services.executor import execute_analysis_plan
from app.services.validator import validate_execution_result

CSV_DATA = (
    "order_id,order_date,region,revenue,units\n"
    "ORD-1,2026-07-01,North,100.0,2\n"
    "ORD-2,2026-07-15,South,200.0,4\n"
    "ORD-3,2026-08-03,North,300.0,6\n"
    "ORD-4,2026-08-19,West,400.0,8\n"
    "ORD-5,2026-08-25,South,500.0,10\n"
)


def _profile() -> Dict[str, Any]:
    return {
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "columns": [
            {"name": "order_id", "inferred_type": "string"},
            {"name": "order_date", "inferred_type": "datetime"},
            {"name": "region", "inferred_type": "categorical"},
            {"name": "revenue", "inferred_type": "numeric"},
            {"name": "units", "inferred_type": "numeric"},
        ],
    }


def _write_csv(tmp_path: Path) -> Path:
    p = tmp_path / "dataset.csv"
    p.write_text(CSV_DATA, encoding="utf-8")
    return p


def test_validator_passes_all_valid_execution_modes(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    profile = _profile()

    plans = [
        AnalysisPlan(
            supported=True,
            intent_summary="Average and sum of revenue",
            analysis_type="metric",
            required_columns=["revenue"],
            aggregations=[
                {"column": "revenue", "operation": "mean", "alias": "avg_rev"},
                {"column": "revenue", "operation": "sum", "alias": "total_rev"},
            ],
            recommended_chart="kpi",
        ),
        AnalysisPlan(
            supported=True,
            intent_summary="Rank regions by total revenue",
            analysis_type="ranking",
            required_columns=["region", "revenue"],
            group_by=["region"],
            aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
            sort={"by": "total_revenue", "direction": "desc"},
            recommended_chart="bar",
        ),
        AnalysisPlan(
            supported=True,
            intent_summary="Monthly revenue trend",
            analysis_type="trend",
            required_columns=["order_date", "revenue"],
            time_column="order_date",
            time_granularity="month",
            aggregations=[{"column": "revenue", "operation": "sum", "alias": "monthly_revenue"}],
            recommended_chart="line",
        ),
        AnalysisPlan(
            supported=True,
            intent_summary="Correlation between revenue and units",
            analysis_type="correlation",
            required_columns=["revenue", "units"],
            correlation_columns=["revenue", "units"],
            recommended_chart="scatter",
        ),
        AnalysisPlan(
            supported=True,
            intent_summary="Distribution of revenue",
            analysis_type="distribution",
            required_columns=["revenue"],
            aggregations=[{"column": "revenue", "operation": "count"}],
            recommended_chart="histogram",
        ),
    ]

    for idx, plan in enumerate(plans):
        result = execute_analysis_plan(plan, profile, csv_path)
        report = validate_execution_result(f"a-{idx}", plan, result, profile, csv_path)
        assert report.validation_status == "passed"
        assert report.verified is True
        assert report.discrepancies == []
        assert report.checks_passed == report.checks_total


def test_validator_detects_tampered_values_counts_order_and_nan(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    profile = _profile()

    plan = AnalysisPlan(
        supported=True,
        intent_summary="Rank regions by total revenue",
        analysis_type="ranking",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        sort={"by": "total_revenue", "direction": "desc"},
        recommended_chart="bar",
    )
    valid_result = execute_analysis_plan(plan, profile, csv_path)

    # 1. Tampered aggregation value -> must fail & verified=False
    bad_val = valid_result.model_copy(deep=True)
    bad_val.rows[0]["total_revenue"] = 999999.0
    rep_val = validate_execution_result("a-bad-val", plan, bad_val, profile, csv_path)
    assert rep_val.validation_status == "failed"
    assert rep_val.verified is False
    assert any("mismatch" in d.lower() for d in rep_val.discrepancies)

    # 2. Tampered row count -> must fail
    bad_cnt = valid_result.model_copy(deep=True)
    bad_cnt.filtered_row_count = 42
    rep_cnt = validate_execution_result("a-bad-cnt", plan, bad_cnt, profile, csv_path)
    assert rep_cnt.validation_status == "failed"
    assert rep_cnt.verified is False
    assert any("row count mismatch" in d.lower() for d in rep_cnt.discrepancies)

    # 3. Tampered sort order (swapped first two rows) -> must fail Ranking & Sort Consistency
    bad_order = valid_result.model_copy(deep=True)
    bad_order.rows[0], bad_order.rows[1] = bad_order.rows[1], bad_order.rows[0]
    rep_order = validate_execution_result("a-bad-order", plan, bad_order, profile, csv_path)
    assert rep_order.validation_status == "failed"
    assert rep_order.verified is False
    assert any("order violation" in d.lower() for d in rep_order.discrepancies)

    # 4. Non-finite float injected -> must fail Finite & Non-Empty Integrity
    bad_nan = valid_result.model_copy(deep=True)
    bad_nan.rows[0]["total_revenue"] = float("nan")
    rep_nan = validate_execution_result("a-bad-nan", plan, bad_nan, profile, csv_path)
    assert rep_nan.validation_status == "failed"
    assert rep_nan.verified is False
    assert any("non-finite" in d.lower() for d in rep_nan.discrepancies)


def test_validator_marks_empty_filter_result_as_needs_review(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    profile = _profile()

    plan = AnalysisPlan(
        supported=True,
        intent_summary="Revenue in APAC",
        analysis_type="metric",
        required_columns=["revenue", "region"],
        filters=[{"column": "region", "operator": "eq", "value": "APAC"}],
        aggregations=[{"column": "revenue", "operation": "sum"}],
        recommended_chart="kpi",
    )
    res = execute_analysis_plan(plan, profile, csv_path)
    report = validate_execution_result("a-empty", plan, res, profile, csv_path)
    assert report.validation_status == "needs_review"
    assert report.verified is False
    assert len(report.warnings) >= 1
