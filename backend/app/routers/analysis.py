"""FastAPI router for natural-language planning, Python execution, and result validation."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, status

from app.database import get_db
from app.routers.profiling import get_dataset_profile, get_dataset_row_or_404
from app.schemas.analysis import (
    AnalysisPlan,
    AnalysisPlanResponse,
    ChartPayload,
    ChartType,
    ConversationSummary,
    DatasetAnalysesResponse,
    DatasetConversationsResponse,
    DatasetQueryRequest,
    DeleteConversationResponse,
    ExecutionResult,
    RenameConversationRequest,
    ResultValidationReport,
    SuggestedQuestionsResponse,
)
from app.services.executor import PlanExecutionError, execute_analysis_plan
from app.services.planner import (
    PlannerConfigurationError,
    PlannerUpstreamError,
    call_gemini_generate_plan,
    normalize_analysis_plan,
    validate_analysis_plan,
)
from app.services.query_parser import (
    QueryParseError,
    generate_suggested_questions,
    parse_user_question,
)
from app.services.result_presenter import build_chart_payload, build_result_explanation
from app.services.validator import validate_execution_result

router = APIRouter(tags=["AI Analysis"])


def _row_to_analysis_response(row: Dict[str, Any]) -> AnalysisPlanResponse:
    """Reconstruct an AnalysisPlanResponse from a SQLite analyses row."""
    envelope = json.loads(row["plan_json"])
    result_payload: Optional[Dict[str, Any]] = None
    if row.get("result_json"):
        try:
            result_payload = json.loads(row["result_json"])
        except json.JSONDecodeError:
            result_payload = None

    validation_payload: Optional[Dict[str, Any]] = None
    if row.get("validation_json"):
        try:
            validation_payload = json.loads(row["validation_json"])
        except json.JSONDecodeError:
            validation_payload = None

    chart_payload: Optional[Dict[str, Any]] = None
    if row.get("chart_json"):
        try:
            chart_payload = json.loads(row["chart_json"])
        except json.JSONDecodeError:
            chart_payload = None

    explanation_text: Optional[str] = row.get("insight_text")
    if envelope.get("status") == "executed" and result_payload is not None:
        try:
            plan_obj = AnalysisPlan.model_validate(envelope["plan"])
            res_obj = ExecutionResult.model_validate(result_payload)
            val_obj = (
                ResultValidationReport.model_validate(validation_payload)
                if validation_payload
                else None
            )
            needs_phase6_upgrade = (
                chart_payload is None
                or "available_chart_types" not in chart_payload
                or (
                    chart_payload.get("chart_type") not in ("kpi", "table")
                    and chart_payload.get("plotly") is None
                    and chart_payload.get("validation_gate") != "failed"
                )
            )
            if needs_phase6_upgrade:
                built_chart = build_chart_payload(plan_obj, res_obj, validation=val_obj)
                chart_payload = built_chart.model_dump() if built_chart else None
            if not explanation_text:
                explanation_text = build_result_explanation(
                    row["question"], plan_obj, res_obj, val_obj
                )
        except Exception:
            pass

    return AnalysisPlanResponse(
        analysis_id=row["id"],
        dataset_id=row["dataset_id"],
        conversation_id=row.get("conversation_id"),
        dataset_filename=row["dataset_filename"],
        question=row["question"],
        parsed_query=envelope["parsed_query"],
        plan=envelope["plan"],
        plan_validation=envelope["plan_validation"],
        status=envelope["status"],
        validation_status=row.get("validation_status", "pending"),
        result=result_payload,
        validation=validation_payload,
        explanation=explanation_text,
        chart=chart_payload,
        execution_error=envelope.get("execution_error"),
        planner_source=envelope.get("planner_source", "gemini"),
        created_at=row["created_at"],
    )


def _format_conversation_title(question: str) -> str:
    """Create a concise conversation title from the opening question."""
    cleaned = " ".join(question.split())
    if not cleaned:
        return "New Analysis"
    return cleaned if len(cleaned) <= 80 else f"{cleaned[:77]}..."


def _ensure_legacy_conversations(conn: Any, dataset_id: str) -> None:
    """Group pre-existing analyses without a conversation_id into a dataset conversation."""
    legacy_rows = conn.execute(
        """
        SELECT id, question, created_at
        FROM analyses
        WHERE dataset_id = ? AND conversation_id IS NULL AND plan_json IS NOT NULL
        ORDER BY created_at ASC, rowid ASC
        """,
        (dataset_id,),
    ).fetchall()
    if not legacy_rows:
        return

    conv_id = str(uuid.uuid4())
    title = _format_conversation_title(legacy_rows[0]["question"] or "Analysis Session")
    created_at = legacy_rows[0]["created_at"]
    updated_at = legacy_rows[-1]["created_at"]
    conn.execute(
        """
        INSERT INTO conversations (id, dataset_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (conv_id, dataset_id, title, created_at, updated_at),
    )
    conn.execute(
        """
        UPDATE analyses
        SET conversation_id = ?
        WHERE dataset_id = ? AND conversation_id IS NULL
        """,
        (conv_id, dataset_id),
    )


def _get_recent_dataset_context(
    dataset_id: str,
    limit: int = 3,
    conversation_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch recent successful analyses for a dataset/conversation to support follow-up questions."""
    with get_db() as conn:
        if conversation_id:
            rows = conn.execute(
                """
                SELECT question, plan_json
                FROM analyses
                WHERE dataset_id = ? AND conversation_id = ? AND plan_json IS NOT NULL
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (dataset_id, conversation_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT question, plan_json
                FROM analyses
                WHERE dataset_id = ? AND plan_json IS NOT NULL
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (dataset_id, limit),
            ).fetchall()

    context: List[Dict[str, Any]] = []
    for row in reversed(rows):
        try:
            env = json.loads(row["plan_json"])
            plan = env.get("plan") or {}
            if not plan.get("supported"):
                continue
            context.append(
                {
                    "previous_question": row["question"],
                    "analysis_type": plan.get("analysis_type"),
                    "group_by": plan.get("group_by", []),
                    "time_column": plan.get("time_column"),
                    "aggregations": plan.get("aggregations", []),
                    "filters": plan.get("filters", []),
                }
            )
        except (json.JSONDecodeError, TypeError):
            continue
    return context


@router.get(
    "/api/dataset/{dataset_id}/suggestions",
    response_model=SuggestedQuestionsResponse,
)
@router.get(
    "/dataset/{dataset_id}/suggestions",
    response_model=SuggestedQuestionsResponse,
    include_in_schema=False,
)
def get_dataset_suggestions(dataset_id: str) -> SuggestedQuestionsResponse:
    """Return natural-language suggested questions tailored to the dataset's schema."""
    profile = get_dataset_profile(dataset_id)
    suggestions = generate_suggested_questions(profile)
    return SuggestedQuestionsResponse(
        dataset_id=dataset_id,
        filename=profile["filename"],
        suggestions=suggestions,
    )


@router.post(
    "/api/dataset/{dataset_id}/query",
    response_model=AnalysisPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/dataset/{dataset_id}/query",
    response_model=AnalysisPlanResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def query_dataset(dataset_id: str, payload: DatasetQueryRequest) -> AnalysisPlanResponse:
    """Parse a natural-language question, generate/validate a Gemini plan, execute, and verify."""
    dataset_row = get_dataset_row_or_404(dataset_id)
    profile = get_dataset_profile(dataset_id)

    try:
        parsed_query = parse_user_question(payload.question, profile)
    except QueryParseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    target_conversation_id = payload.conversation_id
    if target_conversation_id:
        with get_db() as conn:
            existing_conv = conn.execute(
                "SELECT id FROM conversations WHERE id = ? AND dataset_id = ?",
                (target_conversation_id, dataset_id),
            ).fetchone()
        if existing_conv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation '{target_conversation_id}' was not found for this dataset.",
            )

    recent_context = _get_recent_dataset_context(
        dataset_id,
        conversation_id=target_conversation_id,
    )

    try:
        plan, model_used = await call_gemini_generate_plan(
            question=parsed_query.cleaned_question,
            profile=profile,
            parsed_query=parsed_query,
            recent_context=recent_context,
        )
    except PlannerConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except PlannerUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    plan = normalize_analysis_plan(plan, profile)
    plan_validation = validate_analysis_plan(plan, profile)

    analysis_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    csv_path = Path(dataset_row["stored_path"])

    execution_result: Optional[ExecutionResult] = None
    validation_report: Optional[ResultValidationReport] = None
    explanation_text: Optional[str] = None
    chart_payload: Optional[ChartPayload] = None
    execution_error: Optional[str] = None

    if plan_validation.status == "valid":
        try:
            execution_result = execute_analysis_plan(
                plan=plan,
                profile=profile,
                csv_path=csv_path,
            )
            validation_report = validate_execution_result(
                analysis_id=analysis_id,
                plan=plan,
                result=execution_result,
                profile=profile,
                csv_path=csv_path,
            )
            explanation_text = build_result_explanation(
                parsed_query.cleaned_question,
                plan,
                execution_result,
                validation_report,
            )
            chart_payload = build_chart_payload(
                plan,
                execution_result,
                validation=validation_report,
            )
            plan_status = "executed"
            db_validation_status = validation_report.validation_status
        except PlanExecutionError as exc:
            plan_status = "execution_failed"
            db_validation_status = "failed"
            execution_error = str(exc)
    elif plan_validation.status == "unsupported":
        plan_status = "unsupported"
        db_validation_status = "unsupported"
        explanation_text = plan.unsupported_reason or "; ".join(plan_validation.errors)
    else:
        plan_status = "invalid_plan"
        db_validation_status = "invalid_plan"
        explanation_text = "; ".join(plan_validation.errors) if plan_validation.errors else None

    envelope = {
        "parsed_query": parsed_query.model_dump(),
        "plan": plan.model_dump(),
        "plan_validation": plan_validation.model_dump(),
        "status": plan_status,
        "execution_error": execution_error,
        "planner_source": model_used,
    }
    result_json_str = (
        json.dumps(execution_result.model_dump()) if execution_result is not None else None
    )
    validation_json_str = (
        json.dumps(validation_report.model_dump()) if validation_report is not None else None
    )
    chart_json_str = (
        json.dumps(chart_payload.model_dump()) if chart_payload is not None else None
    )

    with get_db() as conn:
        if target_conversation_id:
            conversation_id = target_conversation_id
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (created_at, conversation_id),
            )
        else:
            conversation_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO conversations (id, dataset_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    dataset_id,
                    _format_conversation_title(parsed_query.cleaned_question),
                    created_at,
                    created_at,
                ),
            )

        conn.execute(
            """
            INSERT INTO analyses (
                id, dataset_id, conversation_id, question, plan_json, result_json,
                validation_status, validation_json, chart_json, insight_text, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                dataset_id,
                conversation_id,
                parsed_query.cleaned_question,
                json.dumps(envelope),
                result_json_str,
                db_validation_status,
                validation_json_str,
                chart_json_str,
                explanation_text,
                created_at,
            ),
        )

    return AnalysisPlanResponse(
        analysis_id=analysis_id,
        dataset_id=dataset_id,
        conversation_id=conversation_id,
        dataset_filename=profile["filename"],
        question=parsed_query.cleaned_question,
        parsed_query=parsed_query,
        plan=plan,
        plan_validation=plan_validation,
        status=plan_status,
        validation_status=db_validation_status,
        result=execution_result,
        validation=validation_report,
        explanation=explanation_text,
        chart=chart_payload,
        execution_error=execution_error,
        planner_source=model_used,
        created_at=created_at,
    )


@router.post(
    "/api/analysis/{analysis_id}/execute",
    response_model=AnalysisPlanResponse,
)
@router.post(
    "/analysis/{analysis_id}/execute",
    response_model=AnalysisPlanResponse,
    include_in_schema=False,
)
def execute_saved_analysis(analysis_id: str) -> AnalysisPlanResponse:
    """Execute (or deterministically re-execute) a validated plan and run independent validation."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, d.filename AS dataset_filename, d.stored_path,
                   a.question, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json, a.chart_json, a.insight_text, a.created_at
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None or not row["plan_json"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found.",
        )

    row_dict = dict(row)
    envelope = json.loads(row_dict["plan_json"])
    if not envelope["plan_validation"].get("valid"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only validated analysis plans can be executed.",
        )

    profile = get_dataset_profile(row_dict["dataset_id"])
    plan = AnalysisPlan.model_validate(envelope["plan"])
    csv_path = Path(row_dict["stored_path"])

    try:
        execution_result = execute_analysis_plan(
            plan=plan,
            profile=profile,
            csv_path=csv_path,
        )
    except PlanExecutionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    validation_report = validate_execution_result(
        analysis_id=analysis_id,
        plan=plan,
        result=execution_result,
        profile=profile,
        csv_path=csv_path,
    )

    envelope["status"] = "executed"
    envelope["execution_error"] = None
    result_json_str = json.dumps(execution_result.model_dump())
    validation_json_str = json.dumps(validation_report.model_dump())
    explanation_text = build_result_explanation(
        row_dict["question"], plan, execution_result, validation_report
    )
    chart_payload = build_chart_payload(
        plan,
        execution_result,
        validation=validation_report,
    )
    chart_json_str = json.dumps(chart_payload.model_dump()) if chart_payload is not None else None

    with get_db() as conn:
        conn.execute(
            """
            UPDATE analyses
            SET plan_json = ?, result_json = ?, validation_status = ?, validation_json = ?,
                chart_json = ?, insight_text = ?
            WHERE id = ?
            """,
            (
                json.dumps(envelope),
                result_json_str,
                validation_report.validation_status,
                validation_json_str,
                chart_json_str,
                explanation_text,
                analysis_id,
            ),
        )

    row_dict["plan_json"] = json.dumps(envelope)
    row_dict["result_json"] = result_json_str
    row_dict["validation_status"] = validation_report.validation_status
    row_dict["validation_json"] = validation_json_str
    row_dict["chart_json"] = chart_json_str
    row_dict["insight_text"] = explanation_text
    return _row_to_analysis_response(row_dict)


@router.get(
    "/api/analysis/{analysis_id}/validation",
    response_model=ResultValidationReport,
)
@router.get(
    "/analysis/{analysis_id}/validation",
    response_model=ResultValidationReport,
    include_in_schema=False,
)
def get_analysis_validation(analysis_id: str) -> ResultValidationReport:
    """Return the independent validation report for an executed analysis (computing if uncached)."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.dataset_id, d.stored_path, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None or not row["plan_json"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found.",
        )

    if row["validation_json"]:
        try:
            return ResultValidationReport.model_validate(json.loads(row["validation_json"]))
        except (json.JSONDecodeError, ValueError):
            pass

    if not row["result_json"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Analysis has not been executed yet; execute it before requesting validation.",
        )

    envelope = json.loads(row["plan_json"])
    plan = AnalysisPlan.model_validate(envelope["plan"])
    execution_result = ExecutionResult.model_validate(json.loads(row["result_json"]))
    profile = get_dataset_profile(row["dataset_id"])

    report = validate_execution_result(
        analysis_id=analysis_id,
        plan=plan,
        result=execution_result,
        profile=profile,
        csv_path=Path(row["stored_path"]),
    )
    with get_db() as conn:
        conn.execute(
            "UPDATE analyses SET validation_status = ?, validation_json = ? WHERE id = ?",
            (report.validation_status, json.dumps(report.model_dump()), analysis_id),
        )
    return report


@router.post(
    "/api/analysis/{analysis_id}/validate",
    response_model=AnalysisPlanResponse,
)
@router.post(
    "/analysis/{analysis_id}/validate",
    response_model=AnalysisPlanResponse,
    include_in_schema=False,
)
def validate_saved_analysis(analysis_id: str) -> AnalysisPlanResponse:
    """Run or re-run independent validation on an executed analysis record."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, d.filename AS dataset_filename, d.stored_path,
                   a.question, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json, a.chart_json, a.insight_text, a.created_at
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None or not row["plan_json"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found.",
        )

    if not row["result_json"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Analysis has not been executed yet.",
        )

    row_dict = dict(row)
    envelope = json.loads(row_dict["plan_json"])
    plan = AnalysisPlan.model_validate(envelope["plan"])
    execution_result = ExecutionResult.model_validate(json.loads(row_dict["result_json"]))
    profile = get_dataset_profile(row_dict["dataset_id"])

    report = validate_execution_result(
        analysis_id=analysis_id,
        plan=plan,
        result=execution_result,
        profile=profile,
        csv_path=Path(row_dict["stored_path"]),
    )
    validation_json_str = json.dumps(report.model_dump())
    explanation_text = build_result_explanation(
        row_dict["question"], plan, execution_result, report
    )
    chart_payload = build_chart_payload(plan, execution_result, validation=report)
    chart_json_str = json.dumps(chart_payload.model_dump()) if chart_payload is not None else None

    with get_db() as conn:
        conn.execute(
            """
            UPDATE analyses
            SET validation_status = ?, validation_json = ?, chart_json = ?, insight_text = ?
            WHERE id = ?
            """,
            (
                report.validation_status,
                validation_json_str,
                chart_json_str,
                explanation_text,
                analysis_id,
            ),
        )

    row_dict["validation_status"] = report.validation_status
    row_dict["validation_json"] = validation_json_str
    row_dict["chart_json"] = chart_json_str
    row_dict["insight_text"] = explanation_text
    return _row_to_analysis_response(row_dict)


@router.get(
    "/api/analysis/{analysis_id}/visualization",
    response_model=ChartPayload,
)
@router.get(
    "/analysis/{analysis_id}/visualization",
    response_model=ChartPayload,
    include_in_schema=False,
)
def get_analysis_visualization(
    analysis_id: str,
    chart_type: Optional[ChartType] = None,
) -> ChartPayload:
    """Return a validation-gated Plotly ChartPayload for an executed analysis."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.plan_json, a.result_json, a.validation_json, a.chart_json
            FROM analyses a
            WHERE a.id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None or not row["plan_json"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found.",
        )

    if not row["result_json"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Analysis has not been executed yet; execute it before requesting visualization.",
        )

    envelope = json.loads(row["plan_json"])
    plan = AnalysisPlan.model_validate(envelope["plan"])
    execution_result = ExecutionResult.model_validate(json.loads(row["result_json"]))
    validation_report = (
        ResultValidationReport.model_validate(json.loads(row["validation_json"]))
        if row["validation_json"]
        else None
    )

    payload = build_chart_payload(
        plan=plan,
        result=execution_result,
        validation=validation_report,
        chart_type_override=chart_type,
    )
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No visualizable chart payload is available for this analysis result.",
        )

    if chart_type is None:
        with get_db() as conn:
            conn.execute(
                "UPDATE analyses SET chart_json = ? WHERE id = ?",
                (json.dumps(payload.model_dump()), analysis_id),
            )

    return payload


@router.get(
    "/api/dataset/{dataset_id}/analyses",
    response_model=DatasetAnalysesResponse,
)
@router.get(
    "/dataset/{dataset_id}/analyses",
    response_model=DatasetAnalysesResponse,
    include_in_schema=False,
)
def list_dataset_analyses(dataset_id: str) -> DatasetAnalysesResponse:
    """List persisted analysis plans, results, and validation reports for a dataset."""
    profile = get_dataset_profile(dataset_id)

    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, d.filename AS dataset_filename,
                   a.question, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json, a.chart_json, a.insight_text, a.created_at
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.dataset_id = ? AND a.plan_json IS NOT NULL
            ORDER BY a.created_at DESC, a.rowid DESC
            """,
            (dataset_id,),
        ).fetchall()

    items: List[AnalysisPlanResponse] = []
    for r in rows:
        row_dict = dict(r)
        if not row_dict.get("dataset_filename"):
            row_dict["dataset_filename"] = profile["filename"]
        try:
            items.append(_row_to_analysis_response(row_dict))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue

    return DatasetAnalysesResponse(
        dataset_id=dataset_id,
        analyses=items,
        total=len(items),
    )


@router.get(
    "/api/analysis/{analysis_id}",
    response_model=AnalysisPlanResponse,
)
@router.get(
    "/analysis/{analysis_id}",
    response_model=AnalysisPlanResponse,
    include_in_schema=False,
)
def get_analysis(analysis_id: str) -> AnalysisPlanResponse:
    """Fetch a single persisted analysis record by its ID."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, d.filename AS dataset_filename,
                   a.question, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json, a.chart_json, a.insight_text, a.created_at
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.id = ?
            """,
            (analysis_id,),
        ).fetchone()

    if row is None or not row["plan_json"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found.",
        )

    return _row_to_analysis_response(dict(row))


@router.get(
    "/api/dataset/{dataset_id}/conversations",
    response_model=DatasetConversationsResponse,
)
@router.get(
    "/dataset/{dataset_id}/conversations",
    response_model=DatasetConversationsResponse,
    include_in_schema=False,
)
def list_dataset_conversations(dataset_id: str) -> DatasetConversationsResponse:
    """List persisted chat conversations for a dataset, ordered by most recently updated."""
    get_dataset_row_or_404(dataset_id)

    with get_db() as conn:
        _ensure_legacy_conversations(conn, dataset_id)
        rows = conn.execute(
            """
            SELECT c.id, c.dataset_id, c.title, c.created_at, c.updated_at,
                   COUNT(a.id) AS message_count
            FROM conversations c
            LEFT JOIN analyses a ON a.conversation_id = c.id
            WHERE c.dataset_id = ?
            GROUP BY c.id
            ORDER BY c.updated_at DESC, c.rowid DESC
            """,
            (dataset_id,),
        ).fetchall()

    items = [
        ConversationSummary(
            id=r["id"],
            dataset_id=r["dataset_id"],
            title=r["title"],
            message_count=int(r["message_count"] or 0),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]
    return DatasetConversationsResponse(
        dataset_id=dataset_id,
        conversations=items,
        total=len(items),
    )


@router.get(
    "/api/conversation/{conversation_id}/analyses",
    response_model=DatasetAnalysesResponse,
)
@router.get(
    "/conversation/{conversation_id}/analyses",
    response_model=DatasetAnalysesResponse,
    include_in_schema=False,
)
def list_conversation_analyses(conversation_id: str) -> DatasetAnalysesResponse:
    """List persisted analyses belonging to a specific chat conversation."""
    with get_db() as conn:
        conv = conn.execute(
            "SELECT id, dataset_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if conv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation '{conversation_id}' was not found.",
            )

        rows = conn.execute(
            """
            SELECT a.id, a.dataset_id, a.conversation_id, d.filename AS dataset_filename,
                   a.question, a.plan_json, a.result_json,
                   a.validation_status, a.validation_json, a.chart_json, a.insight_text, a.created_at
            FROM analyses a
            JOIN datasets d ON d.id = a.dataset_id
            WHERE a.conversation_id = ? AND a.plan_json IS NOT NULL
            ORDER BY a.created_at DESC, a.rowid DESC
            """,
            (conversation_id,),
        ).fetchall()

    items: List[AnalysisPlanResponse] = []
    for r in rows:
        try:
            items.append(_row_to_analysis_response(dict(r)))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue

    return DatasetAnalysesResponse(
        dataset_id=conv["dataset_id"],
        analyses=items,
        total=len(items),
    )


@router.patch(
    "/api/conversation/{conversation_id}",
    response_model=ConversationSummary,
    status_code=status.HTTP_200_OK,
)
@router.patch(
    "/conversation/{conversation_id}",
    response_model=ConversationSummary,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def rename_conversation(
    conversation_id: str,
    payload: RenameConversationRequest,
) -> ConversationSummary:
    """Rename a persisted chat conversation title in SQLite."""
    cleaned_title = " ".join(payload.title.split())
    if not cleaned_title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversation title cannot be empty.",
        )

    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation '{conversation_id}' was not found.",
            )

        conn.execute(
            "UPDATE conversations SET title = ? WHERE id = ?",
            (cleaned_title, conversation_id),
        )
        row = conn.execute(
            """
            SELECT c.id, c.dataset_id, c.title, c.created_at, c.updated_at,
                   COUNT(a.id) AS message_count
            FROM conversations c
            LEFT JOIN analyses a ON a.conversation_id = c.id
            WHERE c.id = ?
            GROUP BY c.id
            """,
            (conversation_id,),
        ).fetchone()

    return ConversationSummary(
        id=row["id"],
        dataset_id=row["dataset_id"],
        title=row["title"],
        message_count=int(row["message_count"] or 0),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.delete(
    "/api/conversation/{conversation_id}",
    response_model=DeleteConversationResponse,
    status_code=status.HTTP_200_OK,
)
@router.delete(
    "/conversation/{conversation_id}",
    response_model=DeleteConversationResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
def delete_conversation(conversation_id: str) -> DeleteConversationResponse:
    """Delete a single chat conversation and its persisted analyses from SQLite."""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation '{conversation_id}' was not found.",
            )

        conn.execute("DELETE FROM analyses WHERE conversation_id = ?", (conversation_id,))
        conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    return DeleteConversationResponse(deleted=True, conversation_id=conversation_id)
