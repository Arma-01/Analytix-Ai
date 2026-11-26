"""FastAPI router for CSV file validation and upload."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.config import get_settings
from app.database import get_db
from app.schemas.dataset import CsvValidationResponse, DatasetUploadResponse
from app.services.profiling import (
    CsvValidationError,
    parse_and_validate_csv,
    profile_dataframe,
    validate_upload_metadata,
)

router = APIRouter(tags=["Datasets"])

CHUNK_SIZE = 1024 * 1024  # 1 MB


async def _read_bounded_upload(upload_file: UploadFile, max_upload_mb: int) -> bytes:
    """Read an UploadFile up to max_upload_mb + 1 byte to fail fast on oversized files."""
    max_bytes = max_upload_mb * 1024 * 1024
    chunks = []
    total_read = 0

    while True:
        chunk = await upload_file.read(CHUNK_SIZE)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_bytes:
            size_mb = total_read / (1024 * 1024)
            raise CsvValidationError(
                f"File size exceeds the maximum allowed limit of {max_upload_mb} MB (received > {size_mb:.2f} MB)."
            )
        chunks.append(chunk)

    return b"".join(chunks)


@router.post(
    "/api/upload/validate",
    response_model=CsvValidationResponse,
    status_code=status.HTTP_200_OK,
)
async def validate_csv_upload(file: UploadFile = File(...)) -> Dict[str, object]:
    """Validate a CSV file without storing it on disk or registering it in SQLite."""
    settings = get_settings()
    try:
        file_bytes = await _read_bounded_upload(file, settings.max_upload_mb)
        clean_name = validate_upload_metadata(
            filename=file.filename,
            size_bytes=len(file_bytes),
            max_upload_mb=settings.max_upload_mb,
        )
        df, encoding, delimiter, validation_checks = parse_and_validate_csv(file_bytes)
    except CsvValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        await file.close()

    profile = profile_dataframe(
        df=df,
        dataset_id="validation-preview",
        filename=clean_name,
        file_size_bytes=len(file_bytes),
        encoding=encoding,
        delimiter=delimiter,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    return {
        "valid": True,
        "filename": clean_name,
        "file_size_bytes": len(file_bytes),
        "row_count": int(df.shape[0]),
        "column_count": int(df.shape[1]),
        "encoding": encoding,
        "delimiter": delimiter,
        "type_breakdown": profile["type_breakdown"],
        "validation_checks": validation_checks,
    }


@router.post(
    "/api/upload",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/upload",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def upload_dataset(file: UploadFile = File(...)) -> Dict[str, object]:
    """Validate, store, profile, and register an uploaded CSV dataset."""
    settings = get_settings()

    try:
        file_bytes = await _read_bounded_upload(file, settings.max_upload_mb)
        clean_name = validate_upload_metadata(
            filename=file.filename,
            size_bytes=len(file_bytes),
            max_upload_mb=settings.max_upload_mb,
        )
        df, encoding, delimiter, validation_checks = parse_and_validate_csv(file_bytes)
    except CsvValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        await file.close()

    dataset_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    upload_dir = settings.resolved_upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_path = (upload_dir / f"{dataset_id}.csv").resolve()

    profile = profile_dataframe(
        df=df,
        dataset_id=dataset_id,
        filename=clean_name,
        file_size_bytes=len(file_bytes),
        encoding=encoding,
        delimiter=delimiter,
        created_at=created_at,
    )
    profile_json = json.dumps(profile)

    try:
        stored_path.write_bytes(file_bytes)
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO datasets (
                    id, filename, stored_path, file_size_bytes,
                    row_count, column_count, profile_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dataset_id,
                    clean_name,
                    str(stored_path),
                    len(file_bytes),
                    int(df.shape[0]),
                    int(df.shape[1]),
                    profile_json,
                    created_at,
                ),
            )
    except Exception as exc:
        if stored_path.exists():
            stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save uploaded dataset metadata.",
        ) from exc

    quality = profile["quality"]
    dataset_summary = {
        "id": dataset_id,
        "filename": clean_name,
        "file_size_bytes": len(file_bytes),
        "row_count": int(df.shape[0]),
        "column_count": int(df.shape[1]),
        "missing_cells": quality["missing_cells"],
        "missing_pct": quality["missing_pct"],
        "duplicate_rows": quality["duplicate_rows"],
        "quality_status": quality["status"],
        "created_at": created_at,
    }

    return {
        "dataset": dataset_summary,
        "validation_checks": validation_checks,
        "profile": profile,
    }
