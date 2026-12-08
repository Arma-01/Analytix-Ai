"""Pydantic schemas for Phase 7 global analysis history and workspace diagnostics."""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class HistoryItem(BaseModel):
    """Single persisted analysis session entry in the global audit log."""

    analysis_id: str
    dataset_id: str
    dataset_filename: str
    conversation_id: Optional[str] = None
    question: str
    intent_summary: Optional[str] = None
    analysis_type: str
    recommended_chart: str
    status: str
    validation_status: str
    planner_source: str
    report_id: Optional[str] = None
    has_visualization: bool = False
    created_at: str


class HistoryListResponse(BaseModel):
    """Filtered audit log of historical analysis sessions."""

    items: List[HistoryItem] = Field(default_factory=list)
    total: int
    summary: Dict[str, int] = Field(default_factory=dict)


class DeleteHistoryItemResponse(BaseModel):
    """Confirmation payload after deleting a historical analysis record."""

    deleted: bool
    analysis_id: str


class WorkspaceCounts(BaseModel):
    """Real SQLite table row counts for workspace diagnostics."""

    datasets: int
    conversations: int
    analyses: int
    reports: int


class WorkspaceDiagnosticsResponse(BaseModel):
    """Safe workspace configuration and storage diagnostics for the Settings view."""

    app_name: str
    environment: str
    phase: str
    database_connected: bool
    gemini_configured: bool
    gemini_model: str
    max_upload_mb: int
    storage_bytes: int
    counts: WorkspaceCounts


class WorkspacePurgeResponse(BaseModel):
    """Summary of workspace data removed during a purge operation."""

    purged: bool
    deleted_datasets: int
    deleted_conversations: int
    deleted_analyses: int
    deleted_reports: int
    freed_bytes: int
