"""FastAPI router for dataset listing, automated profiling, preview, and deletion."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query, status

from app.database import get_db
from app.schemas.dataset import (
    DatasetListResponse,
    DatasetPreviewResponse,
    DatasetProfile,
    DatasetSummary,
)
from app.services.profiling import (
    build_preview_payload,
    profile_dataframe,
    read_stored_csv,
)

router = APIRouter(tags=["Datasets"])


def get_dataset_row_or_404(dataset_id: str) -> Dict[str, Any]:
    """Fetch a dataset record from SQLite or raise 404."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT id, filename, stored_path, file_size_bytes,
                   row_count, column_count, profile_json, created_at
            FROM datasets
            WHERE id = ?
            """,
            (dataset_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset '{dataset_id}' was not found.",
        )
    return dict(row)


_get_dataset_row_or_404 = get_dataset_row_or_404


def _row_to_summary(row: Dict[str, Any]) -> DatasetSummary:
    """Convert a SQLite dataset row into a DatasetSummary payload."""
    missing_cells = 0
    missing_pct = 0.0
    duplicate_rows = 0
    quality_status = "passed"

    if row.get("profile_json"):
        try:
            profile = json.loads(row["profile_json"])
            quality = profile.get("quality", {})
            missing_cells = int(quality.get("missing_cells", 0))
            missing_pct = float(quality.get("missing_pct", 0.0))
            duplicate_rows = int(quality.get("duplicate_rows", 0))
            quality_status = quality.get("status", "passed")
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    return DatasetSummary(
        id=row["id"],
        filename=row["filename"],
        file_size_bytes=row["file_size_bytes"],
        row_count=row["row_count"],
        column_count=row["column_count"],
        missing_cells=missing_cells,
        missing_pct=missing_pct,
        duplicate_rows=duplicate_rows,
        quality_status=quality_status,
        created_at=row["created_at"],
    )


@router.get("/api/datasets", response_model=DatasetListResponse)
@router.get("/datasets", response_model=DatasetListResponse, include_in_schema=False)
def list_datasets() -> DatasetListResponse:
    """Return all uploaded datasets ordered from newest to oldest."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, filename, stored_path, file_size_bytes,
                   row_count, column_count, profile_json, created_at
            FROM datasets
            ORDER BY created_at DESC, rowid DESC
            """
        ).fetchall()

    summaries: List[DatasetSummary] = [_row_to_summary(dict(r)) for r in rows]
    return DatasetListResponse(datasets=summaries, total=len(summaries))


@router.get("/api/dataset/{dataset_id}/profile", response_model=DatasetProfile)
@router.get("/dataset/{dataset_id}/profile", response_model=DatasetProfile, include_in_schema=False)
def get_dataset_profile(dataset_id: str) -> Dict[str, Any]:
    """Return the automated profile for a dataset, computing and caching if missing."""
    row = _get_dataset_row_or_404(dataset_id)

    if row.get("profile_json"):
        try:
            return json.loads(row["profile_json"])
        except json.JSONDecodeError:
            pass

    csv_path = Path(row["stored_path"])
    if not csv_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The underlying CSV file for this dataset is missing on disk.",
        )

    df = read_stored_csv(csv_path)
    profile = profile_dataframe(
        df=df,
        dataset_id=row["id"],
        filename=row["filename"],
        file_size_bytes=row["file_size_bytes"],
        encoding="utf-8-sig",
        delimiter=",",
        created_at=row["created_at"],
    )

    with get_db() as conn:
        conn.execute(
            "UPDATE datasets SET profile_json = ? WHERE id = ?",
            (json.dumps(profile), dataset_id),
        )

    return profile


@router.get("/api/dataset/{dataset_id}/preview", response_model=DatasetPreviewResponse)
@router.get("/dataset/{dataset_id}/preview", response_model=DatasetPreviewResponse, include_in_schema=False)
def get_dataset_preview(
    dataset_id: str,
    offset: int = Query(default=0, ge=0, description="Starting row index (0-based)"),
    limit: int = Query(default=50, ge=1, le=200, description="Maximum rows to return"),
) -> Dict[str, Any]:
    """Return paginated preview rows for a dataset."""
    row = _get_dataset_row_or_404(dataset_id)
    csv_path = Path(row["stored_path"])
    if not csv_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The underlying CSV file for this dataset is missing on disk.",
        )

    encoding = "utf-8-sig"
    delimiter = ","
    if row.get("profile_json"):
        try:
            profile = json.loads(row["profile_json"])
            encoding = profile.get("encoding", encoding)
            delimiter = profile.get("delimiter", delimiter)
        except json.JSONDecodeError:
            pass

    return build_preview_payload(
        dataset_id=row["id"],
        filename=row["filename"],
        csv_path=csv_path,
        encoding=encoding,
        delimiter=delimiter,
        offset=offset,
        limit=limit,
    )


@router.delete("/api/dataset/{dataset_id}", status_code=status.HTTP_200_OK)
@router.delete("/dataset/{dataset_id}", status_code=status.HTTP_200_OK, include_in_schema=False)
def delete_dataset(dataset_id: str) -> Dict[str, Any]:
    """Delete a dataset record from SQLite and remove its stored CSV file."""
    row = _get_dataset_row_or_404(dataset_id)
    csv_path = Path(row["stored_path"])

    with get_db() as conn:
        conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))

    if csv_path.exists():
        csv_path.unlink(missing_ok=True)

    return {"deleted": True, "dataset_id": dataset_id, "filename": row["filename"]}
