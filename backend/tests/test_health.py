"""Phase 1 foundation tests for FastAPI app, SQLite setup, and security boundaries."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import init_db
from app.main import create_app


def _build_test_client(tmp_path: Path, monkeypatch) -> TestClient:
    db_file = tmp_path / "test_analytix.db"
    upload_dir = tmp_path / "uploads"

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "secret-test-key-should-never-leak")
    get_settings.cache_clear()

    init_db(db_file)
    app = create_app()
    return TestClient(app)


def test_health_endpoint(tmp_path: Path, monkeypatch) -> None:
    with _build_test_client(tmp_path, monkeypatch) as client:
        response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == "Analytix AI"
    assert payload["database"] == "connected"
    assert payload["counts"] == {"datasets": 0, "analyses": 0, "reports": 0}
    assert payload["gemini_configured"] is True
    assert "secret-test-key-should-never-leak" not in response.text


def test_api_status_endpoint(tmp_path: Path, monkeypatch) -> None:
    with _build_test_client(tmp_path, monkeypatch) as client:
        response = client.get("/api/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["phase"] == "Phase 7 - Reports & Testing"
    assert payload["modules"]["foundation"] == "ready"
    assert payload["modules"]["dataset_management"] == "ready"
    assert payload["modules"]["ai_planner"] == "ready"
    assert payload["modules"]["analysis_engine"] == "ready"
    assert payload["modules"]["validation"] == "ready"
    assert payload["modules"]["visualization"] == "ready"
    assert payload["modules"]["reports_and_history"] == "ready"
    assert "secret-test-key-should-never-leak" not in response.text
