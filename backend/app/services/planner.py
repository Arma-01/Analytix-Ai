"""Gemini AI structured analysis planner and deterministic plan validator."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set

import httpx
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.schemas.analysis import (
    AnalysisPlan,
    PlanValidationCheck,
    PlanValidationResult,
    QueryParseResult,
)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

ALLOWED_ANALYSIS_TYPES = {
    "metric",
    "aggregation",
    "ranking",
    "trend",
    "correlation",
    "distribution",
    "comparison",
    "records",
    "missing_values",
    "schema",
    "unsupported",
}
ALLOWED_OPERATIONS = {"mean", "median", "mode", "sum", "min", "max", "count", "nunique"}
ALLOWED_FILTER_OPERATORS = {
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "in",
    "is_null",
    "not_null",
}
ALLOWED_TIME_GRANULARITIES = {"day", "week", "month", "quarter", "year"}
ALLOWED_CHARTS = {"kpi", "table", "bar", "line", "pie", "histogram", "scatter", "box"}

NUMERIC_ONLY_OPS = {"mean", "median", "sum"}
ORDERED_OPS = {"min", "max"}
DISALLOWED_CODE_PATTERNS = (
    r"\bimport\s+",
    r"\bexec\s*\(",
    r"\beval\s*\(",
    r"__import__",
    r"\bos\.system",
    r"\bsubprocess",
)


class PlannerConfigurationError(RuntimeError):
    """Raised when the Gemini API key is missing or still set to a placeholder."""


class PlannerUpstreamError(RuntimeError):
    """Raised when the Gemini API call fails or returns invalid structured output."""


def _sanitize_error_text(message: str, api_key: str) -> str:
    """Ensure API keys never appear in error strings returned or logged."""
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    return message


def _strip_json_fences(raw_text: str) -> str:
    """Remove optional markdown code fences around JSON output."""
    text = raw_text.strip()
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return text


def _summarize_profile_for_prompt(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Build a compact, metadata-only summary of the dataset for the LLM prompt."""
    summarized_columns = []
    for col in profile.get("columns", []):
        entry: Dict[str, Any] = {
            "name": col["name"],
            "inferred_type": col["inferred_type"],
            "missing_count": col.get("missing_count", 0),
            "unique_count": col.get("unique_count", 0),
        }
        if col["inferred_type"] == "numeric":
            entry["min"] = col.get("min")
            entry["max"] = col.get("max")
            entry["mean"] = col.get("mean")
        elif col["inferred_type"] == "datetime":
            entry["min_date"] = col.get("min")
            entry["max_date"] = col.get("max")
        else:
            top_vals = [tv.get("value") for tv in col.get("top_values", [])[:3]]
            if top_vals:
                entry["top_values"] = top_vals
            elif col.get("sample_values"):
                entry["sample_values"] = col["sample_values"][:3]
        summarized_columns.append(entry)

    return {
        "filename": profile.get("filename"),
        "row_count": profile.get("row_count"),
        "column_count": profile.get("column_count"),
        "columns": summarized_columns,
    }


def build_planner_prompts(
    question: str,
    profile: Dict[str, Any],
    parsed_query: QueryParseResult,
    recent_context: Optional[List[Dict[str, Any]]] = None,
) -> tuple[str, str]:
    """Create the system instruction and user prompt for Gemini structured planning."""
    system_instruction = (
        "You are the Analytix AI Structured Analysis Planner. "
        "Your ONLY job is to translate a user's natural-language question about a CSV dataset "
        "into a strict, deterministic JSON analysis plan using ONLY the exact column names "
        "and allow-listed operations provided.\n\n"
        "STRICT RULES:\n"
        "1. NEVER generate Python code, SQL queries, shell commands, or arbitrary expressions.\n"
        "2. Use ONLY exact column names present in dataset_metadata.columns.\n"
        "3. Allowed analysis_type values: metric, aggregation, ranking, trend, correlation, distribution, comparison, records, missing_values, schema, unsupported.\n"
        "4. Allowed aggregation operations: mean, median, mode, sum, min, max, count, nunique.\n"
        "5. Allowed filter operators: eq, neq, gt, gte, lt, lte, contains, in, is_null, not_null.\n"
        "6. Allowed time_granularity values: day, week, month, quarter, year (or null).\n"
        "7. Allowed recommended_chart values: kpi, table, bar, line, pie, histogram, scatter, box.\n"
        "8. Numeric operations (mean, median, sum, correlation) may ONLY target columns with inferred_type == 'numeric'.\n"
        "9. HOW TO CHOOSE analysis_type:\n"
        "   - metric / aggregation: overall scalar KPIs across the dataset or filtered rows (aggregations required).\n"
        "   - comparison / aggregation / ranking (grouped): group_by + aggregations + optional sort/limit.\n"
        "   - records: listing, filtering, or top-N/bottom-N individual rows without grouping (e.g., 'show employees in Engineering earning > 90000' or 'top 5 employees by salary'). Set group_by=[], aggregations=[], selected_columns=[relevant columns], plus filters/sort/limit.\n"
        "   - trend: grouping by a datetime time_column with time_granularity (day/week/month/quarter/year) and aggregations. For 'which month recorded the highest sales?', use time_column, time_granularity='month', aggregations=[sum], sort desc by alias, limit=1.\n"
        "   - correlation: exactly 2 numeric columns in correlation_columns.\n"
        "   - distribution: 1 target column in required_columns (histogram for numeric, value counts for categorical).\n"
        "   - missing_values: checking null/missing values across all or specific columns (aggregations=[] allowed).\n"
        "   - schema: listing column names, data types, or dataset structure (aggregations=[] allowed).\n"
        "10. For follow-up questions (e.g., 'break that down by region', 'only for top 3', 'filter by Sales'), use recent_conversation_context to inherit the previous metric/filters/columns on this dataset.\n"
        "11. If the user asks about columns/concepts NOT in dataset_metadata.columns, predictive ML/forecasting, external data, "
        "or unsupported operations, set supported=false, analysis_type='unsupported', and explain clearly in unsupported_reason.\n"
        "12. Return ONLY valid JSON matching the target schema."
    )

    schema_template = {
        "supported": True,
        "unsupported_reason": None,
        "intent_summary": "Short description of the analytical goal",
        "analysis_type": "metric | aggregation | ranking | trend | correlation | distribution | comparison | records | missing_values | schema | unsupported",
        "required_columns": ["exact_column_name"],
        "selected_columns": [],
        "filters": [{"column": "exact_column_name", "operator": "eq", "value": "example"}],
        "group_by": ["exact_column_name"],
        "time_column": None,
        "time_granularity": None,
        "aggregations": [
            {"column": "exact_column_name", "operation": "sum", "alias": "total_example"}
        ],
        "correlation_columns": [],
        "sort": {"by": "total_example", "direction": "desc"},
        "limit": None,
        "recommended_chart": "bar",
        "steps": ["Step 1: ...", "Step 2: ..."],
    }

    payload: Dict[str, Any] = {
        "user_question": parsed_query.cleaned_question,
        "deterministic_query_hints": {
            "detected_intents": parsed_query.detected_intents,
            "matched_columns": parsed_query.matched_columns,
            "requested_limit": parsed_query.requested_limit,
            "time_granularity_hint": parsed_query.time_granularity_hint,
        },
        "dataset_metadata": _summarize_profile_for_prompt(profile),
        "required_json_schema_example": schema_template,
    }
    if recent_context:
        payload["recent_conversation_context"] = recent_context

    user_prompt = (
        "Convert the following analytical question and dataset metadata into a valid JSON AnalysisPlan:\n\n"
        + json.dumps(payload, indent=2)
    )
    return system_instruction, user_prompt


async def call_gemini_generate_plan(
    question: str,
    profile: Dict[str, Any],
    parsed_query: QueryParseResult,
    settings: Settings | None = None,
    recent_context: Optional[List[Dict[str, Any]]] = None,
) -> tuple[AnalysisPlan, str]:
    """Call Google Gemini API and parse its structured JSON response into an AnalysisPlan."""
    cfg = settings or get_settings()
    if not cfg.gemini_configured:
        raise PlannerConfigurationError(
            "Gemini API key is not configured on the backend. Set GEMINI_API_KEY in backend/.env."
        )

    api_key = cfg.gemini_api_key.strip()
    model = cfg.gemini_model.strip() or "gemini-3.5-flash-lite"
    endpoint = f"{GEMINI_API_BASE}/{model}:generateContent"

    system_instruction, user_prompt = build_planner_prompts(
        question, profile, parsed_query, recent_context=recent_context
    )
    request_body = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                endpoint,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                json=request_body,
            )
    except httpx.TimeoutException as exc:
        raise PlannerUpstreamError(
            "Gemini AI planner timed out while generating the analysis plan. Please try again."
        ) from exc
    except httpx.HTTPError as exc:
        safe_msg = _sanitize_error_text(str(exc), api_key)
        raise PlannerUpstreamError(f"Failed to reach Gemini API: {safe_msg}") from exc

    if response.status_code != 200:
        detail = ""
        try:
            err_json = response.json()
            detail = err_json.get("error", {}).get("message", "")
        except ValueError:
            detail = response.text[:300]
        safe_detail = _sanitize_error_text(detail, api_key)
        raise PlannerUpstreamError(
            f"Gemini API returned status {response.status_code}: {safe_detail or 'Unknown upstream error.'}"
        )

    try:
        data = response.json()
        candidates = data.get("candidates") or []
        parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    except (ValueError, IndexError, AttributeError, TypeError) as exc:
        raise PlannerUpstreamError("Gemini API returned an unexpected response structure.") from exc

    if not raw_text.strip():
        raise PlannerUpstreamError("Gemini API returned an empty analysis plan.")

    cleaned_json = _strip_json_fences(raw_text)
    try:
        plan_dict = json.loads(cleaned_json)
        plan = AnalysisPlan.model_validate(plan_dict)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise PlannerUpstreamError(
            f"Gemini API returned an invalid JSON analysis plan: {exc}"
        ) from exc

    return plan, model


def _contains_disallowed_code(text: str) -> bool:
    """Detect code-like snippets in descriptive plan fields."""
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in DISALLOWED_CODE_PATTERNS)


def _resolve_exact_column_name(raw_name: str, valid_cols: List[str]) -> str:
    """Resolve case/spacing-normalized exact column names while leaving unknown names intact."""
    if not raw_name or raw_name in valid_cols:
        return raw_name
    stripped = raw_name.strip()
    if stripped in valid_cols:
        return stripped
    lower_map = {col.lower(): col for col in valid_cols}
    if stripped.lower() in lower_map:
        return lower_map[stripped.lower()]
    norm_target = re.sub(r"[^a-z0-9]+", "_", stripped.lower()).strip("_")
    norm_map: Dict[str, List[str]] = {}
    for col in valid_cols:
        key = re.sub(r"[^a-z0-9]+", "_", col.lower()).strip("_")
        norm_map.setdefault(key, []).append(col)
    if norm_target in norm_map and len(norm_map[norm_target]) == 1:
        return norm_map[norm_target][0]
    return raw_name


def normalize_analysis_plan(plan: AnalysisPlan, profile: Dict[str, Any]) -> AnalysisPlan:
    """Canonicalize exact column casing, redundant time/group fields, and sort aliases."""
    if not plan.supported or plan.analysis_type == "unsupported":
        return plan

    col_map: Dict[str, Dict[str, Any]] = {
        col["name"]: col for col in profile.get("columns", []) if "name" in col
    }
    valid_cols = list(col_map.keys())
    updated = plan.model_copy(deep=True)

    updated.required_columns = [_resolve_exact_column_name(c, valid_cols) for c in updated.required_columns]
    updated.selected_columns = [_resolve_exact_column_name(c, valid_cols) for c in updated.selected_columns]
    updated.group_by = [_resolve_exact_column_name(c, valid_cols) for c in updated.group_by]
    updated.correlation_columns = [_resolve_exact_column_name(c, valid_cols) for c in updated.correlation_columns]
    if updated.time_column:
        updated.time_column = _resolve_exact_column_name(updated.time_column, valid_cols)
    for flt in updated.filters:
        flt.column = _resolve_exact_column_name(flt.column, valid_cols)
    for agg in updated.aggregations:
        agg.column = _resolve_exact_column_name(agg.column, valid_cols)

    # Promote datetime column from group_by if time_granularity is set without time_column
    if updated.time_granularity and not updated.time_column:
        for col in updated.group_by:
            if col in col_map and col_map[col].get("inferred_type") == "datetime":
                updated.time_column = col
                break

    # Deduplicate time_column from group_by if both are identical
    if updated.time_column and updated.time_column in updated.group_by:
        updated.group_by = [c for c in updated.group_by if c != updated.time_column]

    # Normalize row-level filter/sort/limit plans without aggregations into 'records'
    if (
        not updated.aggregations
        and not updated.group_by
        and not updated.time_column
        and not updated.correlation_columns
        and updated.analysis_type in ("ranking", "metric", "aggregation", "comparison")
        and (updated.filters or updated.sort or updated.limit or updated.selected_columns)
    ):
        updated.analysis_type = "records"

    # Resolve sort.by against aliases or resolved aggregation output names
    if updated.sort:
        sort_by = updated.sort.by.strip()
        aliases = {agg.alias.strip(): agg.alias.strip() for agg in updated.aggregations if agg.alias and agg.alias.strip()}
        output_names = {
            (agg.alias.strip() if agg.alias and agg.alias.strip() else f"{agg.operation}_{agg.column}")
            for agg in updated.aggregations
        }
        if sort_by in aliases or sort_by in output_names:
            updated.sort.by = sort_by
        else:
            resolved_col = _resolve_exact_column_name(sort_by, valid_cols)
            if (updated.group_by or updated.time_column) and len(updated.aggregations) == 1:
                only_agg = updated.aggregations[0]
                expected_out = (
                    only_agg.alias.strip()
                    if only_agg.alias and only_agg.alias.strip()
                    else f"{only_agg.operation}_{only_agg.column}"
                )
                if resolved_col == only_agg.column and resolved_col not in updated.group_by:
                    updated.sort.by = expected_out
                else:
                    updated.sort.by = resolved_col
            else:
                updated.sort.by = resolved_col

    # Ensure required_columns covers all columns referenced in plan steps
    if not updated.required_columns and updated.analysis_type not in ("missing_values", "schema"):
        inferred_req: List[str] = []
        for col in [
            *updated.selected_columns,
            *(f.column for f in updated.filters),
            *updated.group_by,
            *([updated.time_column] if updated.time_column else []),
            *(a.column for a in updated.aggregations),
            *updated.correlation_columns,
        ]:
            if col and col not in inferred_req:
                inferred_req.append(col)
        updated.required_columns = inferred_req

    return updated


def validate_analysis_plan(
    plan: AnalysisPlan,
    profile: Dict[str, Any],
) -> PlanValidationResult:
    """Deterministically validate an LLM-generated AnalysisPlan against dataset metadata."""
    checks: List[PlanValidationCheck] = []
    errors: List[str] = []
    warnings: List[str] = []

    col_map: Dict[str, Dict[str, Any]] = {
        col["name"]: col for col in profile.get("columns", []) if "name" in col
    }
    valid_col_names: Set[str] = set(col_map.keys())

    # 1. Support & intent check
    if not plan.supported or plan.analysis_type == "unsupported":
        reason = plan.unsupported_reason or "This query is outside supported analytical capabilities."
        checks.append(
            PlanValidationCheck(
                name="Supported Capability",
                passed=False,
                detail=reason,
            )
        )
        return PlanValidationResult(
            valid=False,
            status="unsupported",
            checks=checks,
            errors=[reason],
            warnings=[],
        )

    checks.append(
        PlanValidationCheck(
            name="Supported Capability",
            passed=True,
            detail=f"Analysis type '{plan.analysis_type}' is supported.",
        )
    )

    # 2. Allow-listed operations, operators, chart, and granularity
    bad_ops: List[str] = []
    if plan.analysis_type not in ALLOWED_ANALYSIS_TYPES:
        bad_ops.append(f"analysis_type '{plan.analysis_type}'")
    for agg in plan.aggregations:
        if agg.operation not in ALLOWED_OPERATIONS:
            bad_ops.append(f"aggregation '{agg.operation}'")
    for flt in plan.filters:
        if flt.operator not in ALLOWED_FILTER_OPERATORS:
            bad_ops.append(f"filter operator '{flt.operator}'")
    if plan.time_granularity and plan.time_granularity not in ALLOWED_TIME_GRANULARITIES:
        bad_ops.append(f"time_granularity '{plan.time_granularity}'")
    if plan.recommended_chart not in ALLOWED_CHARTS:
        bad_ops.append(f"recommended_chart '{plan.recommended_chart}'")

    if bad_ops:
        msg = f"Disallowed operation(s): {', '.join(bad_ops)}."
        errors.append(msg)
        checks.append(PlanValidationCheck(name="Allow-Listed Operations", passed=False, detail=msg))
    else:
        checks.append(
            PlanValidationCheck(
                name="Allow-Listed Operations",
                passed=True,
                detail="All planned operations, filters, and chart hints are allow-listed.",
            )
        )

    # 3. Column existence check across all plan fields
    aliases: Set[str] = {agg.alias.strip() for agg in plan.aggregations if agg.alias and agg.alias.strip()}
    output_names: Set[str] = {
        (agg.alias.strip() if agg.alias and agg.alias.strip() else f"{agg.operation}_{agg.column}")
        for agg in plan.aggregations
    }
    referenced_cols: List[str] = []
    referenced_cols.extend(plan.required_columns)
    referenced_cols.extend(plan.selected_columns)
    referenced_cols.extend(flt.column for flt in plan.filters)
    referenced_cols.extend(plan.group_by)
    if plan.time_column:
        referenced_cols.append(plan.time_column)
    referenced_cols.extend(agg.column for agg in plan.aggregations)
    referenced_cols.extend(plan.correlation_columns)

    missing_cols = sorted({col for col in referenced_cols if col not in valid_col_names})
    if (
        plan.sort
        and plan.sort.by not in valid_col_names
        and plan.sort.by not in aliases
        and plan.sort.by not in output_names
    ):
        missing_cols = sorted(set(missing_cols) | {plan.sort.by})

    if missing_cols:
        msg = f"Referenced column(s) do not exist in dataset: {', '.join(missing_cols)}."
        errors.append(msg)
        checks.append(PlanValidationCheck(name="Column Existence", passed=False, detail=msg))
    else:
        checks.append(
            PlanValidationCheck(
                name="Column Existence",
                passed=True,
                detail="All referenced columns exist in the dataset schema.",
            )
        )

    # 4. Data-type compatibility check
    type_errors: List[str] = []
    for agg in plan.aggregations:
        col_info = col_map.get(agg.column)
        if not col_info:
            continue
        col_type = col_info.get("inferred_type")
        if agg.operation in NUMERIC_ONLY_OPS and col_type != "numeric":
            type_errors.append(
                f"Operation '{agg.operation}' requires a numeric column, but '{agg.column}' is '{col_type}'."
            )
        elif agg.operation in ORDERED_OPS and col_type not in ("numeric", "datetime"):
            type_errors.append(
                f"Operation '{agg.operation}' requires numeric or datetime values, but '{agg.column}' is '{col_type}'."
            )

    if plan.time_column and plan.time_column in col_map:
        tc_type = col_map[plan.time_column].get("inferred_type")
        if tc_type != "datetime":
            type_errors.append(
                f"Time column '{plan.time_column}' must be datetime, but has inferred type '{tc_type}'."
            )

    if plan.analysis_type == "correlation" or plan.correlation_columns:
        if len(plan.correlation_columns) < 2:
            type_errors.append("Correlation analysis requires exactly two numeric columns.")
        else:
            for c_col in plan.correlation_columns:
                if c_col in col_map and col_map[c_col].get("inferred_type") != "numeric":
                    type_errors.append(
                        f"Correlation column '{c_col}' must be numeric, but is '{col_map[c_col].get('inferred_type')}'."
                    )

    for flt in plan.filters:
        col_info = col_map.get(flt.column)
        if not col_info:
            continue
        col_type = col_info.get("inferred_type")
        if flt.operator in ("gt", "gte", "lt", "lte") and col_type not in ("numeric", "datetime"):
            type_errors.append(
                f"Range filter '{flt.operator}' on '{flt.column}' requires a numeric or datetime column (found '{col_type}')."
            )
        if flt.operator == "contains" and col_type == "numeric":
            warnings.append(
                f"Substring filter 'contains' applied to numeric column '{flt.column}'."
            )

    if type_errors:
        errors.extend(type_errors)
        checks.append(
            PlanValidationCheck(
                name="Column Type Compatibility",
                passed=False,
                detail=" ".join(type_errors),
            )
        )
    else:
        checks.append(
            PlanValidationCheck(
                name="Column Type Compatibility",
                passed=True,
                detail="All operations and filters are compatible with column data types.",
            )
        )

    # 5. Operation completeness check
    completeness_errors: List[str] = []
    if plan.analysis_type == "correlation":
        if len(plan.correlation_columns) != 2 or len(set(plan.correlation_columns)) != 2:
            completeness_errors.append("Correlation requires two distinct numeric columns.")
    elif plan.analysis_type == "distribution":
        if not plan.aggregations and not plan.required_columns:
            completeness_errors.append("Distribution plan must specify a target column.")
    elif plan.analysis_type in ("missing_values", "schema"):
        pass
    elif plan.analysis_type == "records":
        if (
            not plan.filters
            and not plan.sort
            and not plan.limit
            and not plan.selected_columns
            and not plan.required_columns
        ):
            completeness_errors.append(
                "Record listing plan must specify filters, sorting, limit, or columns."
            )
    else:
        if not plan.aggregations:
            completeness_errors.append(
                "Analysis plan must include at least one aggregation specification."
            )

    if plan.time_granularity and not plan.time_column:
        completeness_errors.append("time_granularity cannot be set without time_column.")

    if completeness_errors:
        errors.extend(completeness_errors)
        checks.append(
            PlanValidationCheck(
                name="Plan Completeness",
                passed=False,
                detail=" ".join(completeness_errors),
            )
        )
    else:
        checks.append(
            PlanValidationCheck(
                name="Plan Completeness",
                passed=True,
                detail="Plan contains complete parameters for deterministic execution.",
            )
        )

    # 6. No-code-execution safety & required_columns consistency check
    text_fields = [plan.intent_summary, *plan.steps, *(a.alias or "" for a in plan.aggregations)]
    if any(_contains_disallowed_code(txt) for txt in text_fields if txt):
        msg = "Plan text contains disallowed code-execution patterns."
        errors.append(msg)
        checks.append(PlanValidationCheck(name="Execution Safety", passed=False, detail=msg))
    else:
        checks.append(
            PlanValidationCheck(
                name="Execution Safety",
                passed=True,
                detail="No unrestricted code or expression injection detected.",
            )
        )

    used_cols = {
        *(flt.column for flt in plan.filters),
        *plan.group_by,
        *([plan.time_column] if plan.time_column else []),
        *(agg.column for agg in plan.aggregations),
        *plan.correlation_columns,
    }
    unlisted = sorted(used_cols - set(plan.required_columns))
    if unlisted:
        warnings.append(
            f"Columns used in steps but omitted from required_columns: {', '.join(unlisted)}."
        )

    is_valid = len(errors) == 0
    return PlanValidationResult(
        valid=is_valid,
        status="valid" if is_valid else "invalid",
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
