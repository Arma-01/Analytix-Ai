"""Phase 2 tests for CSV upload, validation, automated profiling, preview, and deletion."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import init_db
from app.main import create_app


def _build_test_client(tmp_path: Path, monkeypatch, max_upload_mb: int = 25) -> TestClient:
    db_file = tmp_path / "test_analytix.db"
    upload_dir = tmp_path / "uploads"

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("MAX_UPLOAD_MB", str(max_upload_mb))
    monkeypatch.setenv("GEMINI_API_KEY", "secret-test-key-should-never-leak")
    get_settings.cache_clear()

    init_db(db_file)
    app = create_app()
    return TestClient(app)


SAMPLE_CSV = (
    "order_id,order_date,region,revenue,discount_code\n"
    "ORD-1,2026-07-01,North,100.0,PROMO10\n"
    "ORD-2,2026-07-02,South,200.0,\n"
    "ORD-3,2026-07-03,North,300.0,PROMO10\n"
    "ORD-3,2026-07-03,North,300.0,PROMO10\n"
).encode("utf-8")


def test_upload_profile_preview_and_delete(tmp_path: Path, monkeypatch) -> None:
    with _build_test_client(tmp_path, monkeypatch) as client:
        # 1. Dry-run validation should not register dataset
        val_res = client.post(
            "/api/upload/validate",
            files={"file": ("sales.csv", SAMPLE_CSV, "text/csv")},
        )
        assert val_res.status_code == 200
        val_data = val_res.json()
        assert val_data["valid"] is True
        assert val_data["row_count"] == 4
        assert val_data["column_count"] == 5

        assert client.get("/api/datasets").json()["total"] == 0

        # 2. Upload CSV
        upload_res = client.post(
            "/api/upload",
            files={"file": ("sales.csv", SAMPLE_CSV, "text/csv")},
        )
        assert upload_res.status_code == 201
        payload = upload_res.json()
        dataset_id = payload["dataset"]["id"]

        assert payload["dataset"]["filename"] == "sales.csv"
        assert payload["dataset"]["row_count"] == 4
        assert payload["dataset"]["column_count"] == 5
        assert payload["dataset"]["duplicate_rows"] == 1
        assert payload["dataset"]["missing_cells"] == 1
        assert payload["dataset"]["quality_status"] == "needs_review"

        # 3. Verify stored CSV file exists on disk
        stored_files = list((tmp_path / "uploads").glob("*.csv"))
        assert len(stored_files) == 1

        # 4. List datasets
        list_res = client.get("/api/datasets")
        assert list_res.status_code == 200
        assert list_res.json()["total"] == 1

        # 5. Get dataset profile
        profile_res = client.get(f"/api/dataset/{dataset_id}/profile")
        assert profile_res.status_code == 200
        profile = profile_res.json()
        assert profile["row_count"] == 4
        assert profile["quality"]["duplicate_rows"] == 1
        assert profile["quality"]["missing_cells"] == 1

        cols_by_name = {c["name"]: c for c in profile["columns"]}
        assert cols_by_name["revenue"]["inferred_type"] == "numeric"
        assert cols_by_name["revenue"]["mean"] == 225.0
        assert cols_by_name["revenue"]["median"] == 250.0
        assert cols_by_name["revenue"]["min"] == 100.0
        assert cols_by_name["revenue"]["max"] == 300.0
        assert cols_by_name["order_date"]["inferred_type"] == "datetime"
        assert cols_by_name["discount_code"]["missing_count"] == 1

        # 6. Paginated preview
        preview_res = client.get(f"/api/dataset/{dataset_id}/preview?offset=1&limit=2")
        assert preview_res.status_code == 200
        preview = preview_res.json()
        assert preview["total_rows"] == 4
        assert preview["offset"] == 1
        assert preview["limit"] == 2
        assert len(preview["rows"]) == 2
        assert preview["rows"][0]["order_id"] == "ORD-2"
        assert preview["rows"][0]["discount_code"] is None

        # 7. Delete dataset
        del_res = client.delete(f"/api/dataset/{dataset_id}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
        assert list((tmp_path / "uploads").glob("*.csv")) == []
        assert client.get("/api/datasets").json()["total"] == 0
        assert client.get(f"/api/dataset/{dataset_id}/profile").status_code == 404


def test_upload_rejects_invalid_files(tmp_path: Path, monkeypatch) -> None:
    with _build_test_client(tmp_path, monkeypatch, max_upload_mb=1) as client:
        # Non-CSV extension
        res_ext = client.post(
            "/api/upload",
            files={"file": ("notes.txt", b"a,b\n1,2\n", "text/plain")},
        )
        assert res_ext.status_code == 400
        assert "Only .csv files" in res_ext.json()["detail"]

        # Empty file
        res_empty = client.post(
            "/api/upload",
            files={"file": ("empty.csv", b"", "text/csv")},
        )
        assert res_empty.status_code == 400
        assert "empty" in res_empty.json()["detail"].lower()

        # Binary content renamed to .csv
        res_bin = client.post(
            "/api/upload",
            files={"file": ("fake.csv", b"\x89PNG\r\n\x1a\nbinary", "text/csv")},
        )
        assert res_bin.status_code == 400
        assert "binary" in res_bin.json()["detail"].lower()

        # Header-only CSV (0 data rows)
        res_no_rows = client.post(
            "/api/upload",
            files={"file": ("headers_only.csv", b"col1,col2\n", "text/csv")},
        )
        assert res_no_rows.status_code == 400
        assert "zero data rows" in res_no_rows.json()["detail"].lower()

        # Oversized CSV (> 1 MB)
        big_csv = b"a,b\n" + (b"1,2\n" * 300_000)
        res_big = client.post(
            "/api/upload",
            files={"file": ("too_big.csv", big_csv, "text/csv")},
        )
        assert res_big.status_code == 400
        assert "exceeds" in res_big.json()["detail"].lower()


def test_semicolon_csv_and_clean_quality_passed(tmp_path: Path, monkeypatch) -> None:
    clean_csv = b"product;units;price\nWidget A;10;12.5\nWidget B;20;25.0\n"
    with _build_test_client(tmp_path, monkeypatch) as client:
        res = client.post(
            "/upload",
            files={"file": ("semicolon.csv", clean_csv, "text/csv")},
        )
        assert res.status_code == 201
        data = res.json()
        assert data["dataset"]["quality_status"] == "passed"
        assert data["profile"]["delimiter"] == ";"
        assert data["profile"]["row_count"] == 2
