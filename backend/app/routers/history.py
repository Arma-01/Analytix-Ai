"""FastAPI router for Phase 7 global analysis history and workspace management."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, status

from app.config import get_settings
from app.database import get_db
from app.schemas.history import (
    DeleteHistoryItemResponse,
    HistoryItem,
    HistoryListResponse,
    WorkspaceCounts,
    WorkspaceDiagnosticsResponse,
    WorkspacePurgeResponse,
)

router = APIRouter(tags=["History & Workspace"])


def _safe_parse_plan_meta(plan_json_str: Optional[str]) -> Dict[str, Any]:
    if not plan_json_str:
        return {}
    try:
        envelope = json.loads(plan_json_str)
        plan = envelope.get("plan") or {}
        return {
            "intent_summary": plan.get("intent_summary"),
            "analysis_type": plan.get("analysis_type") or "metric",
            "recommended_chart": plan.get("recommended_chart") or "table",
            "status": envelope.get("status") or "planned",
            "planner_source": envelope.get("planner_source") or "gemini",
        }
    except (json.JSONDecodeError, TypeError, AttributeError):
        return {}


def _has_visual_chart(chart_json_str: Optional[str]) -> bool:
    if not chart_json_str:
        return False
    try:
        chart = json.loads(chart_json_str)
        return chart.get("chart_type") not in (None, "kpi", "table") and (
            bool(chart.get("plotly")) or chart.get("validation_gate") == "failed"
        )
    except (json.JSONDecodeError, TypeError, AttributeError):
        return False


@router.get(
    "/api/history",
    response_model=HistoryListResponse,
)
@router.get(
    "/history",
    response_model=HistoryListResponse,
    include_in_schema=False,
)
def list_analysis_history(
    search: Annotated[Optional[str], Query(max_length=200)] = None,
    dataset_id: Annotated[Optional[str], Query()] = None,
    validation_status: Annotated[Optional[str], Query()] = None,
    analysis_status: Annotated[Optional[str], Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HistoryListResponse:
    """List persisted analysis sessions across datasets with optional search and status filters."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, a.question, a.plan_json,
                   a.result_json, a.validation_status, a.chart_json, a.created_at,
                   d.filename AS dataset_filename,
                   (
                       SELECT r.id
                       FROM reports r
                       WHERE r.analysis_id = a.id
                       ORDER BY r.created_at DESC, r.rowid DESC
                       LIMIT 1
                   ) AS report_id
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.plan_json IS NOT NULL
            ORDER BY a.created_at DESC, a.rowid DESC
            """
        ).fetchall()

    search_needle = search.strip().lower() if search and search.strip() else None
    val_filter = validation_status.strip().lower() if validation_status and validation_status.strip() else None
    status_filter = analysis_status.strip().lower() if analysis_status and analysis_status.strip() else None

    filtered: List[HistoryItem] = []
    summary = {"passed": 0, "needs_review": 0, "failed": 0, "pending": 0}

    for row in rows:
        meta = _safe_parse_plan_meta(row["plan_json"])
        if not meta:
            continue

        item_status = meta["status"]
        if item_status == "planned" and row["result_json"]:
            item_status = "executed"
        item_val_status = (row["validation_status"] or "pending").lower()

        if dataset_id and row["dataset_id"] != dataset_id:
            continue
        if val_filter and item_val_status != val_filter:
            continue
        if status_filter and item_status.lower() != status_filter:
            continue
        if search_needle:
            haystack = " ".join(
                [
                    row["question"] or "",
                    row["dataset_filename"] or "",
                    meta.get("intent_summary") or "",
                    meta.get("analysis_type") or "",
                ]
            ).lower()
            if search_needle not in haystack:
                continue

        if item_val_status in summary:
            summary[item_val_status] += 1
        else:
            summary["pending"] += 1

        filtered.append(
            HistoryItem(
                analysis_id=row["id"],
                dataset_id=row["dataset_id"],
                dataset_filename=row["dataset_filename"],
                conversation_id=row["conversation_id"],
                question=row["question"],
                intent_summary=meta.get("intent_summary"),
                analysis_type=meta["analysis_type"],
                recommended_chart=meta["recommended_chart"],
                status=item_status,
                validation_status=item_val_status,
                planner_source=meta["planner_source"],
                report_id=row["report_id"],
                has_visualization=_has_visual_chart(row["chart_json"]),
                created_at=row["created_at"],
            )
        )

    paged = filtered[offset : offset + limit]
    return HistoryListResponse(
        items=paged,
        total=len(filtered),
        summary=summary,
    )


@router.delete(
    "/api/history/{analysis_id}",
    response_model=DeleteHistoryItemResponse,
    status_code=status.HTTP_200_OK,
)
def delete_history_item(analysis_id: str) -> DeleteHistoryItemResponse:
    """Delete a single persisted analysis record (and cascading reports) from SQLite."""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM analyses WHERE id = ?",
            (analysis_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Analysis '{analysis_id}' was not found.",
            )
        conn.execute("DELETE FROM reports WHERE analysis_id = ?", (analysis_id,))
        conn.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))

    return DeleteHistoryItemResponse(deleted=True, analysis_id=analysis_id)


@router.get(
    "/api/workspace/diagnostics",
    response_model=WorkspaceDiagnosticsResponse,
)
def get_workspace_diagnostics() -> WorkspaceDiagnosticsResponse:
    """Return safe workspace configuration, database counts, and storage usage."""
    settings = get_settings()

    with get_db() as conn:
        conn.execute("SELECT 1").fetchone()
        datasets_count = int(conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0])
        conversations_count = int(conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
        analyses_count = int(conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0])
        reports_count = int(conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0])
        db_storage = int(
            conn.execute("SELECT COALESCE(SUM(file_size_bytes), 0) FROM datasets").fetchone()[0]
        )

    disk_storage = 0
    upload_dir = settings.resolved_upload_dir
    if upload_dir.exists():
        for file_path in upload_dir.iterdir():
            if file_path.is_file():
                disk_storage += file_path.stat().st_size

    return WorkspaceDiagnosticsResponse(
        app_name=settings.app_name,
        environment=settings.environment,
        phase="Phase 7 - Reports & Testing",
        database_connected=True,
        gemini_configured=settings.gemini_configured,
        gemini_model=settings.gemini_model,
        max_upload_mb=settings.max_upload_mb,
        storage_bytes=max(db_storage, disk_storage),
        counts=WorkspaceCounts(
            datasets=datasets_count,
            conversations=conversations_count,
            analyses=analyses_count,
            reports=reports_count,
        ),
    )


@router.post(
    "/api/workspace/purge",
    response_model=WorkspacePurgeResponse,
    status_code=status.HTTP_200_OK,
)
def purge_workspace_data() -> WorkspacePurgeResponse:
    """Remove all uploaded CSV files, datasets, conversations, analyses, and reports."""
    settings = get_settings()
    upload_dir = settings.resolved_upload_dir.resolve()
    freed_bytes = 0

    with get_db() as conn:
        datasets_rows = conn.execute("SELECT stored_path, file_size_bytes FROM datasets").fetchall()
        deleted_datasets = len(datasets_rows)
        deleted_conversations = int(conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
        deleted_analyses = int(conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0])
        deleted_reports = int(conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0])

        conn.execute("DELETE FROM reports")
        conn.execute("DELETE FROM analyses")
        conn.execute("DELETE FROM conversations")
        conn.execute("DELETE FROM datasets")

    # Remove tracked dataset files safely within upload_dir
    for row in datasets_rows:
        stored_path = Path(row["stored_path"])
        try:
            resolved_file = stored_path.resolve()
            if resolved_file.exists() and resolved_file.is_file():
                freed_bytes += resolved_file.stat().st_size
                resolved_file.unlink()
        except OSError:
            continue

    # Also clean up any orphaned CSV files in upload_dir and generated PDFs in reports_dir
    if upload_dir.exists():
        for leftover in upload_dir.iterdir():
            if leftover.is_file():
                try:
                    freed_bytes += leftover.stat().st_size
                    leftover.unlink()
                except OSError:
                    continue

    reports_dir = settings.resolved_reports_dir.resolve()
    if reports_dir.exists():
        for pdf_file in reports_dir.iterdir():
            if pdf_file.is_file():
                try:
                    freed_bytes += pdf_file.stat().st_size
                    pdf_file.unlink()
                except OSError:
                    continue

    return WorkspacePurgeResponse(
        purged=True,
        deleted_datasets=deleted_datasets,
        deleted_conversations=deleted_conversations,
        deleted_analyses=deleted_analyses,
        deleted_reports=deleted_reports,
        freed_bytes=freed_bytes,
    )
