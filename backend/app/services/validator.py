"""Independent result validation service using pure-Python cross-checks (no Pandas/NumPy)."""

from __future__ import annotations

import csv
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.analysis import (
    AggregationSpec,
    AnalysisPlan,
    ExecutionResult,
    FilterCondition,
    ResultValidationReport,
    ValidationCheckDetail,
)
from app.services.profiling import validate_and_clean_headers

NA_TOKENS = {
    "",
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NULL",
    "NaN",
    "None",
    "n/a",
    "nan",
    "null",
}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%Y-%m",
)


def _is_missing(raw: Any) -> bool:
    """Return True if a raw CSV cell value represents a missing/null entry."""
    if raw is None:
        return True
    return str(raw).strip() in NA_TOKENS


def _parse_float(raw: Any) -> Optional[float]:
    """Parse a finite float from a cell value, returning None if invalid or non-finite."""
    if _is_missing(raw):
        return None
    try:
        val = float(str(raw).strip())
        return val if math.isfinite(val) else None
    except (TypeError, ValueError):
        return None


def _parse_datetime(raw: Any) -> Optional[datetime]:
    """Parse a datetime from a CSV cell string without Pandas."""
    if _is_missing(raw):
        return None
    text = str(raw).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _bucket_datetime(dt: datetime, granularity: str) -> str:
    """Bucket a datetime object into day/week/month/quarter/year strings."""
    if granularity == "day":
        return dt.strftime("%Y-%m-%d")
    if granularity == "week":
        week_start = dt - timedelta(days=dt.weekday())
        return week_start.strftime("%Y-%m-%d")
    if granularity == "quarter":
        q = (dt.month - 1) // 3 + 1
        return f"{dt.year}Q{q}"
    if granularity == "year":
        return dt.strftime("%Y")
    return dt.strftime("%Y-%m")


def _read_raw_csv_records(
    csv_path: Path,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
) -> List[Dict[str, str]]:
    """Read CSV rows independently using Python's built-in csv.reader."""
    with csv_path.open("r", encoding=encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        try:
            raw_headers = next(reader)
        except StopIteration:
            return []

        headers = validate_and_clean_headers(raw_headers)
        records: List[Dict[str, str]] = []
        for row in reader:
            if not row:
                continue
            record = {
                headers[idx]: (row[idx] if idx < len(row) else "")
                for idx in range(len(headers))
            }
            records.append(record)
    return records


def _matches_filter(
    record: Dict[str, str],
    flt: FilterCondition,
    col_types: Dict[str, str],
) -> bool:
    """Independently evaluate a FilterCondition against a single CSV row dict."""
    raw = record.get(flt.column, "")
    op = flt.operator
    val = flt.value
    inferred = col_types.get(flt.column, "string")

    if op == "is_null":
        return _is_missing(raw)
    if op == "not_null":
        return not _is_missing(raw)

    if op == "contains":
        if val is None or _is_missing(raw):
            return False if val is not None else (str(val) in "")
        return str(val).lower() in str(raw).lower()

    if op == "in":
        if isinstance(val, (list, tuple, set)):
            candidates = list(val)
        elif val is None:
            candidates = []
        else:
            candidates = [item.strip() for item in str(val).split(",") if item.strip()]

        if inferred == "numeric":
            num_val = _parse_float(raw)
            if num_val is None:
                return False
            num_candidates = [_parse_float(c) for c in candidates]
            return any(c is not None and math.isclose(num_val, c, rel_tol=1e-9, abs_tol=1e-9) for c in num_candidates)

        if _is_missing(raw):
            return "" in {str(c).strip() for c in candidates}
        lowered = {str(c).strip().lower() for c in candidates}
        return str(raw).strip().lower() in lowered

    if op in ("gt", "gte", "lt", "lte"):
        if inferred == "numeric":
            left = _parse_float(raw)
            right = _parse_float(val)
            if left is None or right is None:
                return False
        elif inferred == "datetime":
            left_dt = _parse_datetime(raw)
            right_dt = _parse_datetime(val)
            if left_dt is None or right_dt is None:
                return False
            left, right = left_dt, right_dt
        else:
            return False

        if op == "gt":
            return left > right
        if op == "gte":
            return left >= right
        if op == "lt":
            return left < right
        return left <= right

    # eq / neq
    if inferred == "numeric":
        right = _parse_float(val)
        if right is not None:
            left = _parse_float(raw)
            if left is None:
                return op == "neq"
            eq_match = math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)
            return eq_match if op == "eq" else not eq_match

    if inferred == "datetime":
        val_str = str(val).strip() if val is not None else ""
        if len(val_str) == 4 and val_str.isdigit():
            left_dt = _parse_datetime(raw)
            if left_dt is None:
                return op == "neq"
            eq_match = left_dt.year == int(val_str)
            return eq_match if op == "eq" else not eq_match
        if len(val_str) == 7 and val_str[4] in ("-", "/") and val_str[:4].isdigit() and val_str[5:7].isdigit():
            left_dt = _parse_datetime(raw)
            if left_dt is None:
                return op == "neq"
            ym = f"{val_str[:4]}-{val_str[5:7]}"
            eq_match = left_dt.strftime("%Y-%m") == ym
            return eq_match if op == "eq" else not eq_match
        right_dt = _parse_datetime(val)
        if right_dt is not None:
            left_dt = _parse_datetime(raw)
            if left_dt is None:
                return op == "neq"
            eq_match = left_dt == right_dt
            return eq_match if op == "eq" else not eq_match

    if _is_missing(raw):
        return op == "neq"
    target = "" if val is None else str(val).strip().lower()
    eq_match = str(raw).strip().lower() == target
    return eq_match if op == "eq" else not eq_match


def _compute_independent_agg(values: List[str], operation: str) -> Any:
    """Compute an allow-listed aggregation purely in standard-library Python."""
    non_null = [v for v in values if not _is_missing(v)]

    if operation == "count":
        return len(non_null)
    if operation == "nunique":
        # Normalize numeric representations so e.g. '10' and '10.0' match pandas behavior if numeric
        parsed_nums = [_parse_float(v) for v in non_null]
        if non_null and all(n is not None for n in parsed_nums):
            return len(set(parsed_nums))
        return len({str(v).strip() for v in non_null})

    if not non_null:
        return None

    if operation == "mode":
        parsed_nums = [_parse_float(v) for v in non_null]
        if all(n is not None for n in parsed_nums):
            counts = Counter(parsed_nums)
            val = counts.most_common(1)[0][0]
            return int(val) if float(val).is_integer() else val
        counts = Counter(str(v).strip() for v in non_null)
        return counts.most_common(1)[0][0]

    if operation in ("min", "max"):
        parsed_nums = [_parse_float(v) for v in non_null]
        if all(n is not None for n in parsed_nums):
            val = min(parsed_nums) if operation == "min" else max(parsed_nums)  # type: ignore[type-var]
            return val
        parsed_dts = [_parse_datetime(v) for v in non_null]
        if any(dt is not None for dt in parsed_dts):
            valid_dts = [dt for dt in parsed_dts if dt is not None]
            chosen = min(valid_dts) if operation == "min" else max(valid_dts)
            return chosen.strftime("%Y-%m-%d")
        strs = [str(v).strip() for v in non_null]
        return min(strs) if operation == "min" else max(strs)

    nums = [n for n in (_parse_float(v) for v in non_null) if n is not None]
    if not nums:
        return None
    if operation == "mean":
        return statistics.fmean(nums)
    if operation == "median":
        return statistics.median(nums)
    if operation == "sum":
        return math.fsum(nums)
    return None


def _values_match(expected: Any, actual: Any) -> bool:
    """Compare independently computed values against ExecutionResult outputs."""
    if expected is None and actual is None:
        return True
    if expected is None or actual is None:
        return False
    if isinstance(expected, bool) or isinstance(actual, bool):
        return bool(expected) is bool(actual)
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        exp_f = float(expected)
        act_f = float(actual)
        if not (math.isfinite(exp_f) and math.isfinite(act_f)):
            return False
        return math.isclose(exp_f, act_f, rel_tol=1e-4, abs_tol=1e-4)
    return str(expected).strip() == str(actual).strip()


def _find_non_finite_values(result: ExecutionResult) -> List[str]:
    """Scan all numeric outputs in ExecutionResult for NaN or +/-Infinity."""
    issues: List[str] = []
    for metric in result.metrics:
        if isinstance(metric.value, float) and not math.isfinite(metric.value):
            issues.append(f"Metric '{metric.label}' contains non-finite value.")
    if result.correlation and result.correlation.pearson_r is not None:
        if not math.isfinite(result.correlation.pearson_r):
            issues.append("Correlation coefficient is non-finite.")
    for idx, row in enumerate(result.rows):
        for key, val in row.items():
            if isinstance(val, float) and not math.isfinite(val):
                issues.append(f"Row {idx} column '{key}' contains non-finite value.")
    return issues


def _agg_output_name(agg: AggregationSpec, group_cols: List[str]) -> str:
    """Match executor.py output column resolution for grouped aggregations."""
    base = agg.alias.strip() if agg.alias and agg.alias.strip() else f"{agg.operation}_{agg.column}"
    if base in group_cols:
        return f"{agg.operation}_{base}"
    return base


def _check_sort_consistency(plan: AnalysisPlan, result: ExecutionResult) -> ValidationCheckDetail:
    """Verify that result rows respect sorting and limit constraints."""
    limit = min(plan.limit or 200, 500)
    if len(result.rows) > limit:
        return ValidationCheckDetail(
            name="Ranking & Sort Consistency",
            passed=False,
            status="failed",
            expected=f"<= {limit} rows",
            actual=len(result.rows),
            detail=f"Returned {len(result.rows)} rows which exceeds limit {limit}.",
        )

    if result.result_type not in ("table", "records") or len(result.rows) < 2:
        return ValidationCheckDetail(
            name="Ranking & Sort Consistency",
            passed=True,
            status="passed",
            expected="Ordered within limit",
            actual=f"{len(result.rows)} row(s)",
            detail="Row limit and ordering constraints satisfied.",
        )

    sort_col: Optional[str] = None
    descending = True
    group_cols = ([plan.time_column] if plan.time_column else []) + [
        c for c in plan.group_by if c != plan.time_column
    ]
    if plan.sort and plan.sort.by in result.columns:
        sort_col = plan.sort.by
        descending = plan.sort.direction == "desc"
    elif result.result_type == "table" and plan.time_column and plan.time_column in result.columns:
        sort_col = plan.time_column
        descending = False
    elif result.result_type == "table" and plan.aggregations:
        candidate = _agg_output_name(plan.aggregations[0], group_cols)
        if candidate in result.columns:
            sort_col = candidate
            descending = True

    if not sort_col:
        return ValidationCheckDetail(
            name="Ranking & Sort Consistency",
            passed=True,
            status="passed",
            detail="No explicit sort key applicable; row count is within limit.",
        )

    vals = [row.get(sort_col) for row in result.rows if row.get(sort_col) is not None]
    for prev, curr in zip(vals, vals[1:]):
        try:
            in_order = (prev >= curr) if descending else (prev <= curr)
        except TypeError:
            in_order = (str(prev) >= str(curr)) if descending else (str(prev) <= str(curr))
        if not in_order:
            return ValidationCheckDetail(
                name="Ranking & Sort Consistency",
                passed=False,
                status="failed",
                expected=f"{sort_col} {'DESC' if descending else 'ASC'}",
                actual=f"{prev} followed by {curr}",
                detail=f"Ranking/sort order violation on '{sort_col}': {prev} followed by {curr}.",
            )

    direction_label = "descending" if descending else "ascending"
    return ValidationCheckDetail(
        name="Ranking & Sort Consistency",
        passed=True,
        status="passed",
        expected=f"{sort_col} ({direction_label})",
        actual="Monotonic",
        detail=f"Verified {len(result.rows)} rows are consistently ordered by '{sort_col}' ({direction_label}).",
    )


def validate_execution_result(
    analysis_id: str,
    plan: AnalysisPlan,
    result: ExecutionResult,
    profile: Dict[str, Any],
    csv_path: Path,
) -> ResultValidationReport:
    """Independently cross-check ExecutionResult against raw CSV data on disk."""
    validated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    checks: List[ValidationCheckDetail] = []
    discrepancies: List[str] = []
    warnings: List[str] = []

    if not csv_path.exists():
        msg = "Underlying CSV file is missing on disk; independent validation cannot run."
        return ResultValidationReport(
            analysis_id=analysis_id,
            validation_status="failed",
            verified=False,
            checks_passed=0,
            checks_total=1,
            checks=[
                ValidationCheckDetail(
                    name="Source Data Availability",
                    passed=False,
                    status="failed",
                    detail=msg,
                )
            ],
            discrepancies=[msg],
            warnings=[],
            validated_at=validated_at,
        )

    encoding = profile.get("encoding", "utf-8-sig")
    delimiter = profile.get("delimiter", ",")
    col_types = {
        col["name"]: col.get("inferred_type", "string")
        for col in profile.get("columns", [])
        if "name" in col
    }

    raw_records = _read_raw_csv_records(csv_path, encoding=encoding, delimiter=delimiter)
    independent_total_rows = len(raw_records)

    # Check 1: Finite & Non-Empty Integrity
    non_finite = _find_non_finite_values(result)
    if non_finite:
        discrepancies.extend(non_finite)
        checks.append(
            ValidationCheckDetail(
                name="Finite & Non-Empty Integrity",
                passed=False,
                status="failed",
                expected="All finite numeric values",
                actual=f"{len(non_finite)} invalid value(s)",
                detail="; ".join(non_finite),
            )
        )
    elif result.result_type == "empty":
        warn = "Zero rows matched the applied filters; no aggregated metrics were produced."
        warnings.append(warn)
        checks.append(
            ValidationCheckDetail(
                name="Finite & Non-Empty Integrity",
                passed=True,
                status="warning",
                expected=">= 1 matching row",
                actual=0,
                detail=warn,
            )
        )
    else:
        checks.append(
            ValidationCheckDetail(
                name="Finite & Non-Empty Integrity",
                passed=True,
                status="passed",
                expected="Finite values & valid bounds",
                actual="All finite",
                detail="All computed metrics and table cells are finite and structurally valid.",
            )
        )

    # Check 2: Filter & Row Count Reconciliation
    if result.result_type == "schema":
        filtered_records = raw_records
    else:
        filtered_records = [
            rec
            for rec in raw_records
            if all(_matches_filter(rec, flt, col_types) for flt in plan.filters)
        ]
    independent_filtered_count = len(filtered_records)

    row_mismatch = (
        independent_total_rows != result.total_input_rows
        or independent_filtered_count != result.filtered_row_count
        or len(result.rows) != result.returned_row_count
    )
    if row_mismatch:
        msg = (
            f"Row count mismatch: independent total={independent_total_rows}, filtered={independent_filtered_count}; "
            f"engine reported total={result.total_input_rows}, filtered={result.filtered_row_count}, "
            f"returned={result.returned_row_count} (rows len={len(result.rows)})."
        )
        discrepancies.append(msg)
        checks.append(
            ValidationCheckDetail(
                name="Filter & Row Count Reconciliation",
                passed=False,
                status="failed",
                expected=f"total={independent_total_rows}, filtered={independent_filtered_count}",
                actual=f"total={result.total_input_rows}, filtered={result.filtered_row_count}",
                detail=msg,
            )
        )
    else:
        checks.append(
            ValidationCheckDetail(
                name="Filter & Row Count Reconciliation",
                passed=True,
                status="passed",
                expected=f"{independent_filtered_count} / {independent_total_rows} rows",
                actual=f"{result.filtered_row_count} / {result.total_input_rows} rows",
                detail=f"Independent CSV scan verified {independent_filtered_count:,} filtered row(s) out of {independent_total_rows:,} total.",
            )
        )

    # Check 3: Independent Calculation Cross-Check
    calc_check = _verify_calculations(
        plan=plan,
        result=result,
        filtered_records=filtered_records,
        col_types=col_types,
        discrepancies=discrepancies,
        warnings=warnings,
    )
    checks.append(calc_check)

    # Check 4: Ranking & Sort Consistency
    sort_check = _check_sort_consistency(plan, result)
    if not sort_check.passed:
        discrepancies.append(sort_check.detail)
    checks.append(sort_check)

    if result.truncated:
        warnings.append(
            f"Output was truncated to top {result.returned_row_count:,} rows based on plan limit."
        )

    checks_passed = sum(1 for c in checks if c.passed)
    checks_total = len(checks)

    if discrepancies:
        validation_status = "failed"
    elif warnings:
        validation_status = "needs_review"
    else:
        validation_status = "passed"

    return ResultValidationReport(
        analysis_id=analysis_id,
        validation_status=validation_status,
        verified=(validation_status == "passed"),
        checks_passed=checks_passed,
        checks_total=checks_total,
        checks=checks,
        discrepancies=discrepancies,
        warnings=warnings,
        validated_at=validated_at,
    )


def _normalize_group_token(raw_val: Any, col_type: str) -> str:
    """Normalize group keys consistently across string and float-with-NaN representations."""
    if raw_val is None or _is_missing(raw_val):
        return "__MISSING__"
    if col_type == "numeric":
        num = _parse_float(raw_val)
        if num is not None:
            return str(int(num)) if float(num).is_integer() else str(round(num, 6))
    return str(raw_val).strip()


def _verify_calculations(
    plan: AnalysisPlan,
    result: ExecutionResult,
    filtered_records: List[Dict[str, str]],
    col_types: Dict[str, str],
    discrepancies: List[str],
    warnings: List[str],
) -> ValidationCheckDetail:
    """Recompute aggregations, correlation, distributions, missing values, schema, or records independently."""
    if result.result_type == "empty":
        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="warning",
            expected=0,
            actual=0,
            detail="No matching rows to aggregate.",
        )

    # Missing-values verification
    if result.result_type == "missing_values":
        total_rows = len(filtered_records)
        for row in result.rows:
            col = str(row.get("column", ""))
            expected_missing = sum(1 for rec in filtered_records if _is_missing(rec.get(col, "")))
            expected_non_null = total_rows - expected_missing
            actual_missing = row.get("missing_count")
            actual_non_null = row.get("non_null_count")
            if actual_missing != expected_missing or actual_non_null != expected_non_null:
                msg = (
                    f"Missing-count mismatch for '{col}': expected missing={expected_missing}, "
                    f"non_null={expected_non_null}; got missing={actual_missing}, non_null={actual_non_null}."
                )
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected=expected_missing,
                    actual=actual_missing,
                    detail=msg,
                )
        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            expected=f"{len(result.rows)} column(s) checked",
            actual=f"{len(result.rows)} matched",
            detail=f"Independently verified missing and non-null counts for {len(result.rows)} column(s).",
        )

    # Schema verification
    if result.result_type == "schema":
        available_cols = set(filtered_records[0].keys()) if filtered_records else set(col_types.keys())
        for row in result.rows:
            col = str(row.get("column", ""))
            if available_cols and col not in available_cols:
                msg = f"Schema column '{col}' not found in CSV headers."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected="Existing header",
                    actual=col,
                    detail=msg,
                )
            vals = [rec.get(col, "") for rec in filtered_records]
            expected_missing = sum(1 for v in vals if _is_missing(v))
            expected_non_null = len(vals) - expected_missing
            if row.get("missing_count") != expected_missing or row.get("non_null_count") != expected_non_null:
                msg = f"Schema counts mismatch for '{col}'."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected=expected_non_null,
                    actual=row.get("non_null_count"),
                    detail=msg,
                )
        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            expected=f"{len(result.rows)} column(s)",
            actual=f"{len(result.rows)} matched",
            detail=f"Independently verified schema metadata for {len(result.rows)} column(s).",
        )

    # Row-level records verification
    if result.result_type == "records":
        for idx, row in enumerate(result.rows):
            matched_any = False
            for rec in filtered_records:
                row_matches = True
                for col, val in row.items():
                    raw_cell = rec.get(col, "")
                    if val is None:
                        if not _is_missing(raw_cell):
                            row_matches = False
                            break
                    elif col_types.get(col) == "numeric":
                        parsed_cell = _parse_float(raw_cell)
                        if not _values_match(parsed_cell, val):
                            row_matches = False
                            break
                    elif col_types.get(col) == "boolean":
                        if str(raw_cell).strip().lower() not in (str(val).strip().lower(), "1" if val is True else "0"):
                            row_matches = False
                            break
                    else:
                        if str(raw_cell).strip() != str(val).strip():
                            row_matches = False
                            break
                if row_matches:
                    matched_any = True
                    break
            if not matched_any:
                msg = f"Returned record at index {idx} could not be matched to any filtered CSV row."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected="Exact CSV row match",
                    actual=f"Row {idx} unmatched",
                    detail=msg,
                )
        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            expected=f"{len(result.rows)} row(s) verified",
            actual=f"{len(result.rows)} matched",
            detail=f"Independently verified all {len(result.rows)} returned record(s) against raw CSV rows.",
        )

    # Correlation verification
    if result.result_type == "correlation" and len(plan.correlation_columns) == 2:
        col_x, col_y = plan.correlation_columns
        pairs: List[Tuple[float, float]] = []
        for rec in filtered_records:
            vx = _parse_float(rec.get(col_x, ""))
            vy = _parse_float(rec.get(col_y, ""))
            if vx is not None and vy is not None:
                pairs.append((vx, vy))

        n = len(pairs)
        indep_r: Optional[float] = None
        if n >= 2:
            mean_x = statistics.fmean(p[0] for p in pairs)
            mean_y = statistics.fmean(p[1] for p in pairs)
            num = math.fsum((px - mean_x) * (py - mean_y) for px, py in pairs)
            den_x = math.fsum((px - mean_x) ** 2 for px, _ in pairs)
            den_y = math.fsum((py - mean_y) ** 2 for _, py in pairs)
            if den_x > 0 and den_y > 0:
                indep_r = num / math.sqrt(den_x * den_y)

        actual_n = result.correlation.sample_count if result.correlation else None
        actual_r = result.correlation.pearson_r if result.correlation else None
        if actual_n != n or not _values_match(indep_r, actual_r):
            msg = f"Correlation mismatch: expected r={indep_r}, n={n}; got r={actual_r}, n={actual_n}."
            discrepancies.append(msg)
            return ValidationCheckDetail(
                name="Independent Calculation Cross-Check",
                passed=False,
                status="failed",
                expected=f"r={indep_r}, n={n}",
                actual=f"r={actual_r}, n={actual_n}",
                detail=msg,
            )

        if indep_r is None:
            warn = "Correlation could not be computed (fewer than 2 valid pairs or zero variance)."
            warnings.append(warn)
            return ValidationCheckDetail(
                name="Independent Calculation Cross-Check",
                passed=True,
                status="warning",
                expected=f"n={n}",
                actual=f"n={actual_n}",
                detail=warn,
            )

        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            expected=f"r={round(indep_r, 6)}, n={n}",
            actual=f"r={actual_r}, n={actual_n}",
            detail=f"Independent Pearson correlation verified (r={actual_r}, n={n}).",
        )

    # Distribution verification
    if result.result_type == "distribution":
        target_col = plan.aggregations[0].column if plan.aggregations else plan.required_columns[0]
        raw_vals = [rec.get(target_col, "") for rec in filtered_records]
        non_null_vals = [v for v in raw_vals if not _is_missing(v)]
        if result.columns and result.columns[0] == "bin_range":
            nums = [n for n in (_parse_float(v) for v in non_null_vals) if n is not None]
            bin_sum = sum(int(r.get("count", 0)) for r in result.rows)
            if bin_sum != len(nums):
                msg = f"Histogram bin counts sum to {bin_sum}, expected {len(nums)}."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected=len(nums),
                    actual=bin_sum,
                    detail=msg,
                )
            return ValidationCheckDetail(
                name="Independent Calculation Cross-Check",
                passed=True,
                status="passed",
                expected=f"{len(nums)} values",
                actual=f"{bin_sum} binned",
                detail=f"Histogram bin counts sum exactly to {len(nums):,} valid numeric values.",
            )

        counts = Counter(str(v).strip() for v in non_null_vals)
        for row in result.rows:
            cat_val = str(row.get(target_col, ""))
            if counts.get(cat_val, 0) != row.get("count"):
                msg = f"Frequency count mismatch for '{cat_val}': expected {counts.get(cat_val, 0)}, got {row.get('count')}."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected=counts.get(cat_val, 0),
                    actual=row.get("count"),
                    detail=msg,
                )
        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            detail=f"Verified frequency counts for {len(result.rows)} category values.",
        )

    # Grouped / Time-Series verification
    if result.result_type == "table":
        group_cols: List[str] = []
        if plan.time_column:
            group_cols.append(plan.time_column)
        for col in plan.group_by:
            if col not in group_cols:
                group_cols.append(col)

        granularity = plan.time_granularity or "month"
        buckets: Dict[Tuple[str, ...], List[Dict[str, str]]] = defaultdict(list)

        for rec in filtered_records:
            key_parts: List[str] = []
            valid_row = True
            for gcol in group_cols:
                raw_val = rec.get(gcol, "")
                if plan.time_column and gcol == plan.time_column:
                    dt = _parse_datetime(raw_val)
                    if dt is None:
                        valid_row = False
                        break
                    key_parts.append(_bucket_datetime(dt, granularity))
                else:
                    key_parts.append(_normalize_group_token(raw_val, col_types.get(gcol, "string")))
            if valid_row:
                buckets[tuple(key_parts)].append(rec)

        if not result.truncated and len(buckets) != result.returned_row_count:
            msg = f"Group count mismatch: expected {len(buckets)} groups, got {result.returned_row_count}."
            discrepancies.append(msg)
            return ValidationCheckDetail(
                name="Independent Calculation Cross-Check",
                passed=False,
                status="failed",
                expected=len(buckets),
                actual=result.returned_row_count,
                detail=msg,
            )

        for row in result.rows:
            row_key = tuple(
                _normalize_group_token(row.get(gcol), col_types.get(gcol, "string"))
                for gcol in group_cols
            )
            group_records = buckets.get(row_key)
            if group_records is None:
                msg = f"Unexpected group key {row_key} not found in independent CSV grouping."
                discrepancies.append(msg)
                return ValidationCheckDetail(
                    name="Independent Calculation Cross-Check",
                    passed=False,
                    status="failed",
                    expected="Existing group key",
                    actual=str(row_key),
                    detail=msg,
                )

            for agg in plan.aggregations:
                out_name = _agg_output_name(agg, group_cols)
                col_vals = [r.get(agg.column, "") for r in group_records]
                expected_val = _compute_independent_agg(col_vals, agg.operation)
                actual_val = row.get(out_name)
                if not _values_match(expected_val, actual_val):
                    msg = (
                        f"Aggregation mismatch for group {row_key} field '{out_name}': "
                        f"expected {expected_val}, got {actual_val}."
                    )
                    discrepancies.append(msg)
                    return ValidationCheckDetail(
                        name="Independent Calculation Cross-Check",
                        passed=False,
                        status="failed",
                        expected=expected_val,
                        actual=actual_val,
                        detail=msg,
                    )

        return ValidationCheckDetail(
            name="Independent Calculation Cross-Check",
            passed=True,
            status="passed",
            expected=f"{len(result.rows)} group(s) verified",
            actual=f"{len(result.rows)} matched",
            detail=f"Independently verified all {len(plan.aggregations)} aggregation(s) across {len(result.rows)} returned group(s).",
        )

    # Scalar verification
    for agg, metric in zip(plan.aggregations, result.metrics):
        col_vals = [r.get(agg.column, "") for r in filtered_records]
        expected_val = _compute_independent_agg(col_vals, agg.operation)
        if not _values_match(expected_val, metric.value):
            msg = (
                f"Metric mismatch for {agg.operation}({agg.column}): "
                f"expected {expected_val}, got {metric.value}."
            )
            discrepancies.append(msg)
            return ValidationCheckDetail(
                name="Independent Calculation Cross-Check",
                passed=False,
                status="failed",
                expected=expected_val,
                actual=metric.value,
                detail=msg,
            )

    return ValidationCheckDetail(
        name="Independent Calculation Cross-Check",
        passed=True,
        status="passed",
        expected=f"{len(plan.aggregations)} metric(s) verified",
        actual=f"{len(result.metrics)} matched",
        detail=f"Independently recomputed and verified {len(result.metrics)} scalar metric(s) against raw CSV.",
    )
