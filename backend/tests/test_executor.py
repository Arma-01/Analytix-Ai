"""Phase 4 tests for the allow-listed Pandas and NumPy Python Analysis Engine."""

from pathlib import Path
from typing import Any, Dict

from app.schemas.analysis import AnalysisPlan
from app.services.executor import PlanExecutionError, execute_analysis_plan

CSV_DATA = (
    "order_id,order_date,region,product,revenue,units,notes\n"
    "ORD-1,2026-07-01,North,Widget A,100.0,2,priority\n"
    "ORD-2,2026-07-15,South,Widget B,200.0,4,\n"
    "ORD-3,2026-08-03,North,Widget A,300.0,6,priority\n"
    "ORD-4,2026-08-19,West,Widget C,400.0,8,standard\n"
    "ORD-5,2026-08-25,South,Widget B,500.0,10,priority\n"
)


def _profile() -> Dict[str, Any]:
    return {
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "columns": [
            {"name": "order_id", "inferred_type": "string"},
            {"name": "order_date", "inferred_type": "datetime"},
            {"name": "region", "inferred_type": "categorical"},
            {"name": "product", "inferred_type": "categorical"},
            {"name": "revenue", "inferred_type": "numeric"},
            {"name": "units", "inferred_type": "numeric"},
            {"name": "notes", "inferred_type": "string"},
        ],
    }


def _write_csv(tmp_path: Path) -> Path:
    p = tmp_path / "dataset.csv"
    p.write_text(CSV_DATA, encoding="utf-8")
    return p


def test_executor_scalar_metrics_and_filters(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    plan = AnalysisPlan(
        supported=True,
        intent_summary="Compute mean, median, sum, min, max, count, nunique, mode of revenue.",
        analysis_type="metric",
        required_columns=["revenue", "region", "notes"],
        filters=[{"column": "notes", "operator": "not_null"}],
        aggregations=[
            {"column": "revenue", "operation": "mean", "alias": "avg_rev"},
            {"column": "revenue", "operation": "median", "alias": "med_rev"},
            {"column": "revenue", "operation": "sum", "alias": "total_rev"},
            {"column": "revenue", "operation": "min", "alias": "min_rev"},
            {"column": "revenue", "operation": "max", "alias": "max_rev"},
            {"column": "revenue", "operation": "count", "alias": "cnt_rev"},
            {"column": "region", "operation": "nunique", "alias": "unique_regions"},
            {"column": "region", "operation": "mode", "alias": "top_region"},
        ],
        recommended_chart="kpi",
    )

    res = execute_analysis_plan(plan, _profile(), csv_path)
    assert res.executed is True
    assert res.result_type == "scalar"
    assert res.total_input_rows == 5
    assert res.filtered_row_count == 4
    row = res.rows[0]
    assert row["avg_rev"] == 325.0
    assert row["med_rev"] == 350.0
    assert row["total_rev"] == 1300.0
    assert row["min_rev"] == 100.0
    assert row["max_rev"] == 500.0
    assert row["cnt_rev"] == 4
    assert row["unique_regions"] == 3
    assert row["top_region"] == "North"


def test_executor_grouped_ranking_and_time_trend(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)

    # Ranking top 2 regions by total revenue
    rank_plan = AnalysisPlan(
        supported=True,
        intent_summary="Top 2 regions by revenue",
        analysis_type="ranking",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        sort={"by": "total_revenue", "direction": "desc"},
        limit=2,
        recommended_chart="bar",
    )
    rank_res = execute_analysis_plan(rank_plan, _profile(), csv_path)
    assert rank_res.result_type == "table"
    assert rank_res.truncated is True
    assert rank_res.returned_row_count == 2
    assert rank_res.rows[0] == {"region": "South", "total_revenue": 700.0}
    assert rank_res.rows[1] == {"region": "North", "total_revenue": 400.0}

    # Monthly trend
    trend_plan = AnalysisPlan(
        supported=True,
        intent_summary="Monthly revenue trend",
        analysis_type="trend",
        required_columns=["order_date", "revenue"],
        time_column="order_date",
        time_granularity="month",
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "monthly_revenue"}],
        recommended_chart="line",
    )
    trend_res = execute_analysis_plan(trend_plan, _profile(), csv_path)
    assert trend_res.rows == [
        {"order_date": "2026-07", "monthly_revenue": 300.0},
        {"order_date": "2026-08", "monthly_revenue": 1200.0},
    ]


def test_executor_correlation_distribution_and_empty_filters(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)

    # Exact linear relationship: units = revenue / 50 -> r = 1.0
    corr_plan = AnalysisPlan(
        supported=True,
        intent_summary="Correlation between revenue and units",
        analysis_type="correlation",
        required_columns=["revenue", "units"],
        correlation_columns=["revenue", "units"],
        recommended_chart="scatter",
    )
    corr_res = execute_analysis_plan(corr_plan, _profile(), csv_path)
    assert corr_res.result_type == "correlation"
    assert corr_res.correlation is not None
    assert corr_res.correlation.pearson_r == 1.0
    assert corr_res.correlation.sample_count == 5
    assert corr_res.correlation.strength_label == "Very Strong"

    # Numeric distribution
    dist_plan = AnalysisPlan(
        supported=True,
        intent_summary="Distribution of revenue",
        analysis_type="distribution",
        required_columns=["revenue"],
        aggregations=[{"column": "revenue", "operation": "count"}],
        recommended_chart="histogram",
    )
    dist_res = execute_analysis_plan(dist_plan, _profile(), csv_path)
    assert dist_res.result_type == "distribution"
    assert sum(r["count"] for r in dist_res.rows) == 5

    # Empty filter result returns empty cleanly without dummy data
    empty_plan = AnalysisPlan(
        supported=True,
        intent_summary="Revenue where region is APAC",
        analysis_type="metric",
        required_columns=["revenue", "region"],
        filters=[{"column": "region", "operator": "eq", "value": "APAC"}],
        aggregations=[{"column": "revenue", "operation": "sum"}],
        recommended_chart="kpi",
    )
    empty_res = execute_analysis_plan(empty_plan, _profile(), csv_path)
    assert empty_res.result_type == "empty"
    assert empty_res.filtered_row_count == 0
    assert empty_res.rows == []


def test_executor_rejects_unsupported_plan(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path)
    plan = AnalysisPlan(
        supported=False,
        unsupported_reason="Unsupported",
        intent_summary="Unsupported",
        analysis_type="unsupported",
    )
    try:
        execute_analysis_plan(plan, _profile(), csv_path)
        assert False, "Expected PlanExecutionError"
    except PlanExecutionError:
        pass
