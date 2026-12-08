"""FastAPI router for customizable AI-powered dataset reports, workspace operations, and PDF export."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.config import get_settings
from app.database import get_db
from app.routers.profiling import get_dataset_profile, get_dataset_row_or_404
from app.schemas.report import (
    ALL_REPORT_SECTIONS,
    DatasetOperationsResponse,
    DeleteReportResponse,
    GenerateDatasetReportRequest,
    GenerateReportRequest,
    ReportListItem,
    ReportListResponse,
    ReportResponse,
)
from app.services.pdf_builder import build_report_pdf_bytes, save_report_pdf_to_disk
from app.services.report import (
    build_dataset_report_document,
    build_report_csv,
    build_workspace_operations,
)

router = APIRouter(tags=["Reports"])


def _safe_filename_slug(text: str, fallback: str = "analytix-report") -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip()).strip("-").lower()
    return slug[:64] or fallback


def _load_dataset_analyses_and_conversations(
    dataset_id: str,
) -> tuple[List[Dict[str, Any]], Dict[str, str]]:
    with get_db() as conn:
        conv_rows = conn.execute(
            "SELECT id, title FROM conversations WHERE dataset_id = ?",
            (dataset_id,),
        ).fetchall()
        analysis_rows = conn.execute(
            """
            SELECT id, dataset_id, conversation_id, question, plan_json, result_json,
                   validation_status, validation_json, chart_json, insight_text, created_at
            FROM analyses
            WHERE dataset_id = ? AND plan_json IS NOT NULL
            ORDER BY created_at DESC, rowid DESC
            """,
            (dataset_id,),
        ).fetchall()

    conv_titles = {str(r["id"]): str(r["title"]) for r in conv_rows}
    return [dict(r) for r in analysis_rows], conv_titles


def _validate_selected_operations(
    dataset_id: str,
    selected_ids: List[str],
    dataset_analyses: List[Dict[str, Any]],
) -> List[str]:
    if not selected_ids:
        return []
    valid_ids = {str(r["id"]) for r in dataset_analyses}
    deduped: List[str] = []
    seen = set()
    for op_id in selected_ids:
        if op_id not in valid_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Operation '{op_id}' does not belong to dataset '{dataset_id}' or was not found.",
            )
        if op_id not in seen:
            seen.add(op_id)
            deduped.append(op_id)
    return deduped


def _persist_generated_report(
    *,
    report: ReportResponse,
    report_id: str,
    analysis_id: Optional[str],
    update_existing: bool = False,
) -> ReportResponse:
    settings = get_settings()
    try:
        pdf_path = save_report_pdf_to_disk(report, settings.resolved_reports_dir)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate PDF report: {exc}",
        ) from exc

    serialized_json = json.dumps(report.model_dump())
    sections_json = json.dumps(list(report.selected_sections))
    ops_json = json.dumps(list(report.selected_operation_ids))

    try:
        with get_db() as conn:
            if update_existing:
                conn.execute(
                    """
                    UPDATE reports
                    SET title = ?, format = ?, status = ?, sections_json = ?,
                        selected_operation_ids_json = ?, pdf_path = ?, content = ?, created_at = ?
                    WHERE id = ?
                    """,
                    (
                        report.title,
                        "pdf",
                        report.status,
                        sections_json,
                        ops_json,
                        str(pdf_path),
                        serialized_json,
                        report.created_at,
                        report_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO reports (
                        id, dataset_id, analysis_id, title, format, status,
                        sections_json, selected_operation_ids_json, pdf_path, content, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report_id,
                        report.dataset_id,
                        analysis_id,
                        report.title,
                        "pdf",
                        report.status,
                        sections_json,
                        ops_json,
                        str(pdf_path),
                        serialized_json,
                        report.created_at,
                    ),
                )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store generated report metadata: {exc}",
        ) from exc

    return report


def _row_to_report_response(row: Dict[str, Any]) -> ReportResponse:
    raw_content = row.get("content") or ""
    pdf_path_str = row.get("pdf_path")
    pdf_exists = bool(pdf_path_str and Path(pdf_path_str).exists())

    # Modern JSON-serialized 8-section ReportResponse
    if raw_content.lstrip().startswith("{"):
        try:
            payload = json.loads(raw_content)
            report = ReportResponse.model_validate(payload)
            report.pdf_available = pdf_exists or True
            return report
        except Exception:
            pass

    # Legacy Markdown-only record fallback: rebuild structured document cleanly from dataset/analysis
    dataset_id = row["dataset_id"]
    dataset_row = get_dataset_row_or_404(dataset_id)
    profile = get_dataset_profile(dataset_id)
    analyses_rows, _ = _load_dataset_analyses_and_conversations(dataset_id)
    selected_ops = [row["analysis_id"]] if row.get("analysis_id") else []
    report = build_dataset_report_document(
        report_id=row["id"],
        dataset_row=dataset_row,
        profile=profile,
        all_dataset_analyses=analyses_rows,
        selected_operation_ids=selected_ops,
        selected_sections=list(ALL_REPORT_SECTIONS),
        title=row.get("title"),
        author="Analytix AI Analyst",
        created_at=row["created_at"],
        use_ai_narrative=False,
    )
    report.pdf_available = pdf_exists
    return report


@router.get(
    "/api/dataset/{dataset_id}/report-operations",
    response_model=DatasetOperationsResponse,
)
def get_dataset_report_operations(dataset_id: str) -> DatasetOperationsResponse:
    """List AI Workspace operations belonging strictly to the selected dataset."""
    dataset_row = get_dataset_row_or_404(dataset_id)
    analysis_rows, conv_titles = _load_dataset_analyses_and_conversations(dataset_id)
    operations = build_workspace_operations(analysis_rows, conv_titles)
    return DatasetOperationsResponse(
        dataset_id=dataset_id,
        filename=dataset_row["filename"],
        operations=operations,
        total=len(operations),
    )


@router.post(
    "/api/dataset/{dataset_id}/report",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
)
def generate_dataset_report(
    dataset_id: str,
    payload: Optional[GenerateDatasetReportRequest] = None,
) -> ReportResponse:
    """Generate and persist a customizable 8-section dataset report and PDF."""
    req = payload or GenerateDatasetReportRequest()
    dataset_row = get_dataset_row_or_404(dataset_id)
    profile = get_dataset_profile(dataset_id)
    if int(profile.get("row_count", 0)) <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot generate a report for an empty dataset.",
        )

    analysis_rows, _ = _load_dataset_analyses_and_conversations(dataset_id)
    validated_op_ids = _validate_selected_operations(
        dataset_id,
        list(req.selected_operation_ids or []),
        analysis_rows,
    )

    report_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    report = build_dataset_report_document(
        report_id=report_id,
        dataset_row=dataset_row,
        profile=profile,
        all_dataset_analyses=analysis_rows,
        selected_operation_ids=validated_op_ids,
        selected_sections=req.sections,
        title=req.title,
        author=req.author,
        created_at=now_iso,
        use_ai_narrative=True,
    )
    linked_analysis_id = validated_op_ids[0] if len(validated_op_ids) == 1 else None
    return _persist_generated_report(
        report=report,
        report_id=report_id,
        analysis_id=linked_analysis_id,
        update_existing=False,
    )


def _create_or_get_analysis_linked_report(
    analysis_id: str,
    *,
    title: Optional[str] = None,
    author: Optional[str] = None,
    regenerate: bool = False,
    sections: Optional[List[Any]] = None,
    selected_operation_ids: Optional[List[str]] = None,
) -> ReportResponse:
    with get_db() as conn:
        analysis_row = conn.execute(
            "SELECT id, dataset_id, result_json FROM analyses WHERE id = ?",
            (analysis_id,),
        ).fetchone()
        if analysis_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Analysis '{analysis_id}' was not found.",
            )
        if not analysis_row["result_json"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Analysis has not been executed yet; execute it before generating a report.",
            )

        existing = conn.execute(
            """
            SELECT id, dataset_id, analysis_id, title, format, status,
                   sections_json, selected_operation_ids_json, pdf_path, content, created_at
            FROM reports
            WHERE analysis_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()

    if existing is not None and not regenerate:
        return _row_to_report_response(dict(existing))

    dataset_id = analysis_row["dataset_id"]
    dataset_row = get_dataset_row_or_404(dataset_id)
    profile = get_dataset_profile(dataset_id)
    analyses_rows, _ = _load_dataset_analyses_and_conversations(dataset_id)
    op_ids = _validate_selected_operations(
        dataset_id,
        list(selected_operation_ids) if selected_operation_ids is not None else [analysis_id],
        analyses_rows,
    )

    report_id = existing["id"] if (existing is not None and regenerate) else str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    report = build_dataset_report_document(
        report_id=report_id,
        dataset_row=dataset_row,
        profile=profile,
        all_dataset_analyses=analyses_rows,
        selected_operation_ids=op_ids,
        selected_sections=sections,
        title=title,
        author=author,
        created_at=now_iso,
        use_ai_narrative=True,
    )
    return _persist_generated_report(
        report=report,
        report_id=report_id,
        analysis_id=analysis_id,
        update_existing=bool(existing is not None and regenerate),
    )


@router.get(
    "/api/analysis/{analysis_id}/report",
    response_model=ReportResponse,
)
@router.get(
    "/analysis/{analysis_id}/report",
    response_model=ReportResponse,
    include_in_schema=False,
)
def get_or_create_analysis_report(
    analysis_id: str,
    author: Annotated[Optional[str], Query(max_length=120)] = None,
) -> ReportResponse:
    """Return or generate a report scoped to a specific executed analysis."""
    return _create_or_get_analysis_linked_report(
        analysis_id,
        author=author,
        regenerate=False,
    )


@router.post(
    "/api/analysis/{analysis_id}/report",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/analysis/{analysis_id}/report",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def generate_analysis_report(
    analysis_id: str,
    payload: Optional[GenerateReportRequest] = None,
) -> ReportResponse:
    """Generate or regenerate a report linked to a specific executed analysis."""
    req = payload or GenerateReportRequest()
    return _create_or_get_analysis_linked_report(
        analysis_id,
        title=req.title,
        author=req.author,
        regenerate=req.regenerate,
        sections=req.sections,
        selected_operation_ids=req.selected_operation_ids,
    )


@router.post(
    "/api/reports/{report_id}/regenerate",
    response_model=ReportResponse,
)
def regenerate_existing_report(
    report_id: str,
    payload: Optional[GenerateDatasetReportRequest] = None,
) -> ReportResponse:
    """Regenerate an existing persisted report and rebuild its PDF file."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT id, dataset_id, analysis_id, title, sections_json, selected_operation_ids_json
            FROM reports
            WHERE id = ?
            """,
            (report_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report '{report_id}' was not found.",
        )

    dataset_id = row["dataset_id"]
    dataset_row = get_dataset_row_or_404(dataset_id)
    profile = get_dataset_profile(dataset_id)
    analyses_rows, _ = _load_dataset_analyses_and_conversations(dataset_id)

    stored_sections = json.loads(row["sections_json"]) if row["sections_json"] else None
    stored_ops = json.loads(row["selected_operation_ids_json"]) if row["selected_operation_ids_json"] else []

    req = payload or GenerateDatasetReportRequest()
    op_ids = _validate_selected_operations(
        dataset_id,
        list(req.selected_operation_ids) if payload and payload.selected_operation_ids is not None else stored_ops,
        analyses_rows,
    )
    sections = req.sections if (payload and req.sections is not None) else stored_sections
    title = req.title if (payload and req.title) else row["title"]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    rebuilt = build_dataset_report_document(
        report_id=report_id,
        dataset_row=dataset_row,
        profile=profile,
        all_dataset_analyses=analyses_rows,
        selected_operation_ids=op_ids,
        selected_sections=sections,
        title=title,
        author=req.author,
        created_at=now_iso,
        use_ai_narrative=True,
    )
    return _persist_generated_report(
        report=rebuilt,
        report_id=report_id,
        analysis_id=row["analysis_id"],
        update_existing=True,
    )


@router.get(
    "/api/reports",
    response_model=ReportListResponse,
)
def list_reports(
    dataset_id: Annotated[Optional[str], Query()] = None,
) -> ReportListResponse:
    """List all persisted analytical reports ordered newest-first."""
    query = """
        SELECT r.id, r.dataset_id, r.analysis_id, d.filename AS dataset_filename,
               COALESCE(a.question, '') AS question, r.title, r.format, r.status,
               r.sections_json, r.selected_operation_ids_json, r.pdf_path, r.content, r.created_at
        FROM reports r
        JOIN datasets d ON d.id = r.dataset_id
        LEFT JOIN analyses a ON a.id = r.analysis_id
    """
    params: List[Any] = []
    if dataset_id:
        query += " WHERE r.dataset_id = ?"
        params.append(dataset_id)
    query += " ORDER BY r.created_at DESC, r.rowid DESC"

    with get_db() as conn:
        rows = conn.execute(query, tuple(params)).fetchall()

    items: List[ReportListItem] = []
    for r in rows:
        sections_list = json.loads(r["sections_json"]) if r["sections_json"] else list(ALL_REPORT_SECTIONS)
        ops_list = json.loads(r["selected_operation_ids_json"]) if r["selected_operation_ids_json"] else []
        val_status = "passed"
        if r["content"] and r["content"].lstrip().startswith("{"):
            try:
                parsed = json.loads(r["content"])
                val_status = parsed.get("metadata", {}).get("validation_status", "passed")
            except json.JSONDecodeError:
                pass
        items.append(
            ReportListItem(
                id=r["id"],
                dataset_id=r["dataset_id"],
                analysis_id=r["analysis_id"],
                dataset_filename=r["dataset_filename"],
                question=r["question"] or "",
                title=r["title"],
                format=r["format"],
                status=r["status"] or "ready",
                validation_status=val_status,
                selected_sections=sections_list,
                selected_operations_count=len(ops_list),
                pdf_available=bool(r["pdf_path"] and Path(r["pdf_path"]).exists()),
                created_at=r["created_at"],
            )
        )

    return ReportListResponse(reports=items, total=len(items))


def _load_report_row_or_404(report_id: str) -> Dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT r.id, r.dataset_id, r.analysis_id, r.title, r.format, r.status,
                   r.sections_json, r.selected_operation_ids_json, r.pdf_path, r.content, r.created_at
            FROM reports r
            WHERE r.id = ?
            """,
            (report_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report '{report_id}' was not found.",
        )
    return dict(row)


@router.get(
    "/api/reports/{report_id}",
    response_model=ReportResponse,
)
def get_report(report_id: str) -> ReportResponse:
    """Fetch a full structured analytical report by its ID."""
    row = _load_report_row_or_404(report_id)
    return _row_to_report_response(row)


@router.get("/api/reports/{report_id}/download")
def download_report(
    report_id: str,
    format: Annotated[Literal["pdf", "markdown", "csv", "json"], Query()] = "pdf",
) -> Response:
    """Download a persisted report as PDF, Markdown, CSV, or structured JSON."""
    row = _load_report_row_or_404(report_id)
    report = _row_to_report_response(row)
    slug = _safe_filename_slug(report.title)

    if format == "pdf":
        pdf_path = Path(row["pdf_path"]) if row.get("pdf_path") else None
        if pdf_path is not None and pdf_path.exists():
            pdf_bytes = pdf_path.read_bytes()
        else:
            settings = get_settings()
            pdf_bytes = build_report_pdf_bytes(report)
            saved_path = save_report_pdf_to_disk(report, settings.resolved_reports_dir)
            with get_db() as conn:
                conn.execute(
                    "UPDATE reports SET pdf_path = ? WHERE id = ?",
                    (str(saved_path), report_id),
                )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{slug}.pdf"',
            },
        )

    if format == "markdown":
        return Response(
            content=report.markdown_content.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{slug}.md"',
            },
        )

    if format == "csv":
        csv_text = build_report_csv(report)
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{slug}-data.csv"',
            },
        )

    return Response(
        content=json.dumps(report.model_dump(), indent=2).encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{slug}.json"',
        },
    )


@router.get("/api/reports/{report_id}/pdf")
def download_report_pdf(report_id: str) -> Response:
    """Direct PDF download endpoint for a persisted report."""
    return download_report(report_id=report_id, format="pdf")


@router.delete(
    "/api/reports/{report_id}",
    response_model=DeleteReportResponse,
    status_code=status.HTTP_200_OK,
)
def delete_report(report_id: str) -> DeleteReportResponse:
    """Delete a saved report record from SQLite and remove its PDF artifact from disk."""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id, pdf_path FROM reports WHERE id = ?",
            (report_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Report '{report_id}' was not found.",
            )
        pdf_path = existing["pdf_path"]
        conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))

    if pdf_path:
        try:
            p = Path(pdf_path)
            if p.exists() and p.is_file():
                p.unlink()
        except OSError:
            pass

    return DeleteReportResponse(deleted=True, report_id=report_id)
