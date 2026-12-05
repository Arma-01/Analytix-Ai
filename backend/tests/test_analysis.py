"""Phase 3 tests for query parsing, Gemini structured planning, plan validation, and endpoints."""

import json
from pathlib import Path
from typing import Any, Dict

import httpx
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import init_db
from app.main import create_app
from app.schemas.analysis import AnalysisPlan
from app.services.planner import validate_analysis_plan
from app.services.query_parser import generate_suggested_questions, parse_user_question

SAMPLE_CSV = (
    "order_id,order_date,region,product,revenue,units\n"
    "ORD-1,2026-07-01,North,Widget A,120.5,4\n"
    "ORD-2,2026-07-15,South,Widget B,250.0,10\n"
    "ORD-3,2026-08-03,North,Widget A,310.0,12\n"
    "ORD-4,2026-08-19,West,Widget C,95.0,3\n"
).encode("utf-8")


def _build_test_client(tmp_path: Path, monkeypatch, api_key: str = "secret-gemini-key") -> TestClient:
    db_file = tmp_path / "test_analytix.db"
    upload_dir = tmp_path / "uploads"

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("GEMINI_API_KEY", api_key)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    get_settings.cache_clear()

    init_db(db_file)
    return TestClient(create_app())


def _sample_profile() -> Dict[str, Any]:
    return {
        "dataset_id": "ds-1",
        "filename": "sales.csv",
        "row_count": 4,
        "column_count": 6,
        "columns": [
            {"name": "order_id", "inferred_type": "string", "missing_count": 0, "unique_count": 4},
            {
                "name": "order_date",
                "inferred_type": "datetime",
                "missing_count": 0,
                "unique_count": 4,
                "min": "2026-07-01",
                "max": "2026-08-19",
            },
            {"name": "region", "inferred_type": "categorical", "missing_count": 0, "unique_count": 3},
            {"name": "product", "inferred_type": "categorical", "missing_count": 0, "unique_count": 3},
            {
                "name": "revenue",
                "inferred_type": "numeric",
                "missing_count": 0,
                "unique_count": 4,
                "min": 95.0,
                "max": 310.0,
                "mean": 193.875,
            },
            {
                "name": "units",
                "inferred_type": "numeric",
                "missing_count": 0,
                "unique_count": 4,
                "min": 3,
                "max": 12,
                "mean": 7.25,
            },
        ],
    }


def test_query_parser_and_suggestions() -> None:
    profile = _sample_profile()
    parsed = parse_user_question("Show top five region by total revenue monthly over order_date", profile)

    assert parsed.requested_limit == 5
    assert parsed.time_granularity_hint == "month"
    assert set(parsed.matched_columns) == {"order_date", "region", "revenue"}
    assert "ranking" in parsed.detected_intents
    assert "sum" in parsed.detected_intents
    assert "trend" in parsed.detected_intents

    suggestions = generate_suggested_questions(profile)
    assert 1 <= len(suggestions) <= 5
    assert any("revenue" in s for s in suggestions)


def test_validate_analysis_plan_accepts_valid_and_rejects_invalid() -> None:
    profile = _sample_profile()

    valid_plan = AnalysisPlan(
        supported=True,
        intent_summary="Compare total revenue across regions",
        analysis_type="comparison",
        required_columns=["region", "revenue"],
        group_by=["region"],
        aggregations=[{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        sort={"by": "total_revenue", "direction": "desc"},
        recommended_chart="bar",
        steps=["Group by region", "Sum revenue"],
    )
    res_valid = validate_analysis_plan(valid_plan, profile)
    assert res_valid.valid is True
    assert res_valid.status == "valid"
    assert all(chk.passed for chk in res_valid.checks)

    # Hallucinated column + invalid numeric aggregation on string column
    bad_plan = AnalysisPlan(
        supported=True,
        intent_summary="Average profit by region",
        analysis_type="aggregation",
        required_columns=["region", "profit"],
        group_by=["region"],
        aggregations=[{"column": "region", "operation": "mean", "alias": "avg_region"}],
        recommended_chart="bar",
        steps=["Compute mean of region"],
    )
    res_bad = validate_analysis_plan(bad_plan, profile)
    assert res_bad.valid is False
    assert res_bad.status == "invalid"
    assert any("profit" in err for err in res_bad.errors)
    assert any("numeric" in err.lower() for err in res_bad.errors)

    # Unsupported plan
    unsupported_plan = AnalysisPlan(
        supported=False,
        unsupported_reason="Predictive forecasting models are not supported.",
        intent_summary="Predict next year's revenue",
        analysis_type="unsupported",
        recommended_chart="table",
    )
    res_unsup = validate_analysis_plan(unsupported_plan, profile)
    assert res_unsup.valid is False
    assert res_unsup.status == "unsupported"


def test_query_endpoint_with_mocked_gemini(tmp_path: Path, monkeypatch) -> None:
    expected_plan = {
        "supported": True,
        "unsupported_reason": None,
        "intent_summary": "Compare total revenue across regions.",
        "analysis_type": "comparison",
        "required_columns": ["region", "revenue"],
        "filters": [],
        "group_by": ["region"],
        "time_column": None,
        "time_granularity": None,
        "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
        "correlation_columns": [],
        "sort": {"by": "total_revenue", "direction": "desc"},
        "limit": None,
        "recommended_chart": "bar",
        "steps": [
            "Group rows by region.",
            "Compute sum of revenue per region.",
            "Sort descending by total_revenue.",
        ],
    }

    captured_headers: Dict[str, str] = {}

    async def fake_post(self, url: str, headers=None, **kwargs):
        captured_headers.update(headers or {})
        body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps(expected_plan)}
                        ]
                    }
                }
            ]
        }
        return httpx.Response(status_code=200, json=body)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    with _build_test_client(tmp_path, monkeypatch) as client:
        upload_res = client.post(
            "/api/upload",
            files={"file": ("sales.csv", SAMPLE_CSV, "text/csv")},
        )
        assert upload_res.status_code == 201
        dataset_id = upload_res.json()["dataset"]["id"]

        # Suggestions endpoint
        sug_res = client.get(f"/api/dataset/{dataset_id}/suggestions")
        assert sug_res.status_code == 200
        assert len(sug_res.json()["suggestions"]) >= 1

        # Query endpoint
        query_res = client.post(
            f"/api/dataset/{dataset_id}/query",
            json={"question": "Compare total revenue across regions"},
        )
        assert query_res.status_code == 201
        data = query_res.json()
        assert data["status"] == "executed"
        assert data["validation_status"] == "passed"
        assert data["validation"]["verified"] is True
        assert data["validation"]["checks_passed"] == data["validation"]["checks_total"]
        assert data["plan_validation"]["valid"] is True
        assert data["plan"]["analysis_type"] == "comparison"
        assert data["result"] is not None
        assert data["result"]["executed"] is True
        assert data["result"]["rows"][0]["region"] == "North"
        assert data["result"]["rows"][0]["total_revenue"] == 430.5
        assert "secret-gemini-key" not in query_res.text
        assert captured_headers.get("x-goog-api-key") == "secret-gemini-key"

        analysis_id = data["analysis_id"]

        # Validation endpoint (GET /api/analysis/{id}/validation)
        val_get_res = client.get(f"/api/analysis/{analysis_id}/validation")
        assert val_get_res.status_code == 200
        assert val_get_res.json()["validation_status"] == "passed"
        assert val_get_res.json()["verified"] is True

        # Re-validate endpoint (POST /api/analysis/{id}/validate)
        val_post_res = client.post(f"/api/analysis/{analysis_id}/validate")
        assert val_post_res.status_code == 200
        assert val_post_res.json()["validation_status"] == "passed"

        # Re-execute endpoint
        exec_res = client.post(f"/api/analysis/{analysis_id}/execute")
        assert exec_res.status_code == 200
        assert exec_res.json()["result"]["rows"][0]["total_revenue"] == 430.5
        assert exec_res.json()["validation_status"] == "passed"

        # Fetch single analysis & dataset history
        get_res = client.get(f"/api/analysis/{analysis_id}")
        assert get_res.status_code == 200
        assert get_res.json()["analysis_id"] == analysis_id

        list_res = client.get(f"/api/dataset/{dataset_id}/analyses")
        assert list_res.status_code == 200
        assert list_res.json()["total"] == 1


def test_query_endpoint_requires_gemini_key_and_never_leaks_errors(tmp_path: Path, monkeypatch) -> None:
    with _build_test_client(tmp_path, monkeypatch, api_key="your_gemini_api_key_here") as client:
        upload_res = client.post(
            "/api/upload",
            files={"file": ("sales.csv", SAMPLE_CSV, "text/csv")},
        )
        dataset_id = upload_res.json()["dataset"]["id"]

        res = client.post(
            f"/api/dataset/{dataset_id}/query",
            json={"question": "What is the average revenue?"},
        )
        assert res.status_code == 503
        assert "not configured" in res.json()["detail"].lower()
