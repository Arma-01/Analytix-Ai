"""Tests for persistent chat conversations, legacy backfill, and conversation deletion."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.database import get_db, init_db
from app.routers.analysis import (
    delete_conversation,
    list_conversation_analyses,
    list_dataset_conversations,
    rename_conversation,
)
from app.schemas.analysis import RenameConversationRequest


def _setup_temp_db(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "conv_test.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    get_settings.cache_clear()
    init_db(db_file)
    return db_file


def _insert_dataset(dataset_id: str, upload_dir: Path) -> None:
    csv_path = upload_dir / f"{dataset_id}.csv"
    csv_path.write_text("region,revenue\nNorth,100\nSouth,200\n", encoding="utf-8")
    profile = {
        "dataset_id": dataset_id,
        "filename": "sales.csv",
        "file_size_bytes": csv_path.stat().st_size,
        "row_count": 2,
        "column_count": 2,
        "encoding": "utf-8-sig",
        "delimiter": ",",
        "type_breakdown": {"categorical": 1, "numeric": 1},
        "quality": {
            "status": "passed",
            "missing_cells": 0,
            "missing_pct": 0.0,
            "total_cells": 4,
            "duplicate_rows": 0,
            "duplicate_pct": 0.0,
            "warnings": [],
        },
        "columns": [
            {"name": "region", "inferred_type": "categorical", "missing_count": 0, "unique_count": 2},
            {"name": "revenue", "inferred_type": "numeric", "missing_count": 0, "unique_count": 2},
        ],
        "created_at": "2026-12-05 10:00:00",
    }
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO datasets (id, filename, stored_path, file_size_bytes, row_count, column_count, profile_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dataset_id,
                "sales.csv",
                str(csv_path),
                csv_path.stat().st_size,
                2,
                2,
                json.dumps(profile),
                "2026-12-05 10:00:00",
            ),
        )


def _sample_plan_envelope(question: str) -> str:
    return json.dumps(
        {
            "parsed_query": {
                "cleaned_question": question,
                "detected_intents": ["sum"],
                "matched_columns": ["revenue"],
                "requested_limit": None,
                "time_granularity_hint": None,
            },
            "plan": {
                "supported": True,
                "unsupported_reason": None,
                "intent_summary": question,
                "analysis_type": "metric",
                "required_columns": ["revenue"],
                "selected_columns": [],
                "filters": [],
                "group_by": [],
                "time_column": None,
                "time_granularity": None,
                "aggregations": [{"column": "revenue", "operation": "sum", "alias": "total_revenue"}],
                "correlation_columns": [],
                "sort": None,
                "limit": None,
                "recommended_chart": "kpi",
                "steps": ["Sum revenue"],
            },
            "plan_validation": {
                "valid": True,
                "status": "valid",
                "checks": [],
                "errors": [],
                "warnings": [],
            },
            "status": "executed",
            "execution_error": None,
            "planner_source": "gemini",
        }
    )


def test_legacy_backfill_and_isolated_conversation_deletion(tmp_path: Path, monkeypatch) -> None:
    _setup_temp_db(tmp_path, monkeypatch)
    dataset_id = str(uuid.uuid4())
    _insert_dataset(dataset_id, tmp_path / "uploads")

    # Insert one legacy analysis (conversation_id IS NULL)
    legacy_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO analyses (id, dataset_id, conversation_id, question, plan_json, validation_status, created_at)
            VALUES (?, ?, NULL, ?, ?, 'passed', '2026-12-05 10:01:00')
            """,
            (legacy_id, dataset_id, "What is total revenue?", _sample_plan_envelope("What is total revenue?")),
        )

    # Listing conversations backfills the legacy analysis into a conversation
    convs_resp = list_dataset_conversations(dataset_id)
    assert convs_resp.total == 1
    conv1 = convs_resp.conversations[0]
    assert conv1.title == "What is total revenue?"
    assert conv1.message_count == 1

    # Add a second explicit conversation with its own analysis
    conv2_id = str(uuid.uuid4())
    a2_id = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO conversations (id, dataset_id, title, created_at, updated_at)
            VALUES (?, ?, ?, '2026-12-05 10:05:00', '2026-12-05 10:05:00')
            """,
            (conv2_id, dataset_id, "Revenue by region"),
        )
        conn.execute(
            """
            INSERT INTO analyses (id, dataset_id, conversation_id, question, plan_json, validation_status, created_at)
            VALUES (?, ?, ?, ?, ?, 'passed', '2026-12-05 10:05:00')
            """,
            (a2_id, dataset_id, conv2_id, "Revenue by region", _sample_plan_envelope("Revenue by region")),
        )

    convs_resp2 = list_dataset_conversations(dataset_id)
    assert convs_resp2.total == 2
    assert [c.id for c in convs_resp2.conversations] == [conv2_id, conv1.id]

    # Rename conv1 and verify persistence
    renamed = rename_conversation(conv1.id, RenameConversationRequest(title="  Total Revenue Summary  "))
    assert renamed.title == "Total Revenue Summary"
    assert list_dataset_conversations(dataset_id).conversations[1].title == "Total Revenue Summary"

    # Reject whitespace-only rename
    with pytest.raises(HTTPException) as blank_exc:
        rename_conversation(conv1.id, RenameConversationRequest(title="   "))
    assert blank_exc.value.status_code == 400

    # Delete only conv2; verify conv1 and its analysis remain untouched
    del_resp = delete_conversation(conv2_id)
    assert del_resp.deleted is True
    assert del_resp.conversation_id == conv2_id

    convs_after = list_dataset_conversations(dataset_id)
    assert convs_after.total == 1
    assert convs_after.conversations[0].id == conv1.id

    conv1_analyses = list_conversation_analyses(conv1.id)
    assert conv1_analyses.total == 1
    assert conv1_analyses.analyses[0].analysis_id == legacy_id

    # Deleting a non-existent conversation raises 404
    with pytest.raises(HTTPException) as exc_info:
        delete_conversation(conv2_id)
    assert exc_info.value.status_code == 404
