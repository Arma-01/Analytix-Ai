"""CSV validation, parsing, profiling, and tabular preview services."""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


ALLOWED_DELIMITERS = [",", ";", "\t", "|"]
DELIMITER_LABELS = {
    ",": "Comma (,)",
    ";": "Semicolon (;)",
    "\t": "Tab (\\t)",
    "|": "Pipe (|)",
}
BINARY_SIGNATURES = (
    b"\x89PNG",
    b"%PDF",
    b"PK\x03\x04",  # ZIP / XLSX / DOCX
    b"\xff\xd8\xff",  # JPEG
    b"GIF8",
    b"\x1f\x8b",  # GZIP
)


class CsvValidationError(ValueError):
    """Raised when an uploaded CSV fails format, size, or structural validation."""


def sanitize_filename(raw_filename: Optional[str]) -> str:
    """Return a safe basename for display without path components."""
    if not raw_filename:
        return ""
    name = Path(raw_filename.replace("\\", "/")).name.strip()
    return re.sub(r"[\x00-\x1f\x7f]", "", name)


def validate_upload_metadata(
    filename: Optional[str],
    size_bytes: int,
    max_upload_mb: int,
) -> str:
    """Validate filename extension and file size bounds."""
    clean_name = sanitize_filename(filename)
    if not clean_name:
        raise CsvValidationError("No file was provided. Please select a CSV file to upload.")

    if not clean_name.lower().endswith(".csv"):
        raise CsvValidationError(
            f"Unsupported file format for '{clean_name}'. Only .csv files are accepted."
        )

    if size_bytes <= 0:
        raise CsvValidationError(f"The file '{clean_name}' is empty (0 bytes).")

    max_bytes = max_upload_mb * 1024 * 1024
    if size_bytes > max_bytes:
        size_mb = size_bytes / (1024 * 1024)
        raise CsvValidationError(
            f"File size ({size_mb:.2f} MB) exceeds the maximum allowed limit of {max_upload_mb} MB."
        )

    return clean_name


def _detect_encoding(file_bytes: bytes) -> Tuple[str, str]:
    """Decode raw CSV bytes into text while rejecting binary payloads."""
    for sig in BINARY_SIGNATURES:
        if file_bytes.startswith(sig):
            raise CsvValidationError("The uploaded file appears to be a binary file, not a valid CSV.")

    # Check UTF-16 BOM first
    if file_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = file_bytes.decode("utf-16")
            return text, "utf-16"
        except UnicodeDecodeError as exc:
            raise CsvValidationError("Unable to decode UTF-16 CSV file.") from exc

    # Non-UTF-16 files containing NUL bytes are binary
    if b"\x00" in file_bytes[:8192]:
        raise CsvValidationError("Binary content detected. Please upload a valid text CSV file.")

    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = file_bytes.decode(encoding)
            return text, encoding
        except UnicodeDecodeError:
            continue

    raise CsvValidationError("Unable to decode file text. Please save the CSV using UTF-8 encoding.")


def _detect_delimiter(sample_text: str) -> str:
    """Infer the CSV delimiter from the first few non-empty lines."""
    lines = [line for line in sample_text.splitlines()[:20] if line.strip()]
    if not lines:
        raise CsvValidationError("The CSV file contains no readable lines.")

    sample = "\n".join(lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(ALLOWED_DELIMITERS))
        if dialect.delimiter in ALLOWED_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass

    # Fallback: pick delimiter with highest consistent count in header
    header = lines[0]
    best_delim = ","
    best_count = 0
    for delim in ALLOWED_DELIMITERS:
        count = header.count(delim)
        if count > best_count:
            best_count = count
            best_delim = delim
    return best_delim


def validate_and_clean_headers(raw_columns: List[Any]) -> List[str]:
    """Validate CSV headers and ensure clean, unique column names."""
    if not raw_columns:
        raise CsvValidationError("The CSV file has no columns.")

    cleaned: List[str] = []
    seen: Dict[str, int] = {}
    empty_header_count = 0

    for idx, col in enumerate(raw_columns):
        name = str(col).strip() if col is not None else ""
        if not name or name.startswith("Unnamed:"):
            empty_header_count += 1
            name = f"column_{idx + 1}"

        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        cleaned.append(name)

    if empty_header_count == len(raw_columns):
        raise CsvValidationError(
            "No valid column headers were found in the first row of the CSV file."
        )

    return cleaned


_validate_and_clean_headers = validate_and_clean_headers


def parse_and_validate_csv(
    file_bytes: bytes,
) -> Tuple[pd.DataFrame, str, str, List[Dict[str, Any]]]:
    """Decode, validate, and parse CSV bytes into a DataFrame plus validation checks."""
    text, encoding = _detect_encoding(file_bytes)
    if not text.strip():
        raise CsvValidationError("The CSV file is empty or contains only whitespace.")

    delimiter = _detect_delimiter(text)

    try:
        df = pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            engine="python",
            on_bad_lines="error",
        )
    except pd.errors.EmptyDataError as exc:
        raise CsvValidationError("The CSV file contains no columns or data.") from exc
    except pd.errors.ParserError as exc:
        raise CsvValidationError(f"Malformed CSV structure: {exc}") from exc
    except Exception as exc:
        raise CsvValidationError(f"Failed to parse CSV file: {exc}") from exc

    if df.shape[1] == 0:
        raise CsvValidationError("The CSV file contains zero columns.")

    if df.shape[0] == 0:
        raise CsvValidationError(
            "The CSV file contains column headers but zero data rows. Please upload a dataset with at least 1 row."
        )

    df.columns = _validate_and_clean_headers(list(df.columns))

    type_breakdown = _compute_type_breakdown(df)
    delim_label = DELIMITER_LABELS.get(delimiter, delimiter)

    validation_checks = [
        {
            "name": "Delimiter & Encoding",
            "passed": True,
            "detail": f"{delim_label}, {encoding.upper()}",
        },
        {
            "name": "Header Integrity",
            "passed": True,
            "detail": f"{df.shape[1]} validated column headers",
        },
        {
            "name": "Type Inference",
            "passed": True,
            "detail": _format_type_breakdown(type_breakdown),
        },
    ]

    return df, encoding, delimiter, validation_checks


def to_json_safe(value: Any) -> Any:
    """Convert pandas/numpy scalars and non-finite floats to JSON-safe Python values."""
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp,)):
        if pd.isna(value):
            return None
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        num = float(value)
        if not math.isfinite(num):
            return None
        return round(num, 6)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


_to_json_safe = to_json_safe


def _looks_like_datetime_series(series: pd.Series) -> bool:
    """Check whether a non-numeric string series predominantly represents dates/timestamps."""
    non_null = series.dropna()
    if non_null.empty:
        return False

    sample = non_null.astype(str).str.strip().head(50)
    # Reject pure numbers or single-token words that aren't dates
    date_pattern = re.compile(
        r"^\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?$|^\d{4}[-/]\d{1,2}[-/]\d{1,2}|^\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
    )
    if not sample.apply(lambda v: bool(date_pattern.match(v))).mean() >= 0.8:
        return False

    parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
    return float(parsed.notna().mean()) >= 0.8


def _infer_column_type(series: pd.Series, total_rows: int) -> str:
    """Classify a Series into numeric, datetime, boolean, categorical, or string."""
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"

    non_null = series.dropna()
    if not non_null.empty and _looks_like_datetime_series(non_null):
        return "datetime"

    unique_count = int(non_null.nunique(dropna=True))
    if total_rows > 0 and unique_count > 0:
        if unique_count <= 20 or (unique_count / max(len(non_null), 1)) <= 0.25:
            return "categorical"

    return "string"


def _compute_type_breakdown(df: pd.DataFrame) -> Dict[str, int]:
    """Count inferred column types across a DataFrame."""
    counts: Counter[str] = Counter()
    total_rows = len(df)
    for col in df.columns:
        inferred = _infer_column_type(df[col], total_rows)
        counts[inferred] += 1
    return {
        "numeric": counts.get("numeric", 0),
        "datetime": counts.get("datetime", 0),
        "categorical": counts.get("categorical", 0),
        "string": counts.get("string", 0),
        "boolean": counts.get("boolean", 0),
    }


def _format_type_breakdown(breakdown: Dict[str, int]) -> str:
    """Build concise human-readable type summary string."""
    parts = [f"{count} {kind}" for kind, count in breakdown.items() if count > 0]
    return ", ".join(parts) if parts else "0 columns"


def profile_dataframe(
    df: pd.DataFrame,
    dataset_id: str,
    filename: str,
    file_size_bytes: int,
    encoding: str,
    delimiter: str,
    created_at: str,
) -> Dict[str, Any]:
    """Generate a deterministic, JSON-safe profile dictionary for a DataFrame."""
    row_count = int(df.shape[0])
    column_count = int(df.shape[1])
    total_cells = row_count * column_count

    columns_profile: List[Dict[str, Any]] = []
    empty_columns: List[str] = []
    constant_columns: List[str] = []
    warnings: List[str] = []
    type_counts: Counter[str] = Counter()
    total_missing = 0

    for col in df.columns:
        series = df[col]
        missing_count = int(series.isna().sum())
        total_missing += missing_count
        missing_pct = round((missing_count / row_count) * 100, 2) if row_count > 0 else 0.0

        non_null = series.dropna()
        unique_count = int(non_null.nunique(dropna=True))
        inferred_type = _infer_column_type(series, row_count)
        type_counts[inferred_type] += 1

        if missing_count == row_count and row_count > 0:
            empty_columns.append(str(col))
        elif unique_count == 1 and row_count > 1:
            constant_columns.append(str(col))

        sample_values = [_to_json_safe(v) for v in non_null.head(3).tolist()]

        col_entry: Dict[str, Any] = {
            "name": str(col),
            "dtype": str(series.dtype),
            "inferred_type": inferred_type,
            "missing_count": missing_count,
            "missing_pct": missing_pct,
            "unique_count": unique_count,
            "sample_values": sample_values,
            "mean": None,
            "median": None,
            "std": None,
            "min": None,
            "max": None,
            "q25": None,
            "q75": None,
            "mode": None,
            "top_values": [],
        }

        if not non_null.empty:
            mode_series = non_null.mode(dropna=True)
            if not mode_series.empty:
                col_entry["mode"] = _to_json_safe(mode_series.iloc[0])

            if inferred_type == "numeric":
                numeric_series = pd.to_numeric(non_null, errors="coerce").dropna()
                if not numeric_series.empty:
                    col_entry["mean"] = _to_json_safe(numeric_series.mean())
                    col_entry["median"] = _to_json_safe(numeric_series.median())
                    col_entry["std"] = _to_json_safe(
                        numeric_series.std(ddof=1) if len(numeric_series) > 1 else 0.0
                    )
                    col_entry["min"] = _to_json_safe(numeric_series.min())
                    col_entry["max"] = _to_json_safe(numeric_series.max())
                    col_entry["q25"] = _to_json_safe(numeric_series.quantile(0.25))
                    col_entry["q75"] = _to_json_safe(numeric_series.quantile(0.75))
            elif inferred_type == "datetime":
                parsed_dates = pd.to_datetime(non_null, errors="coerce", format="mixed").dropna()
                if not parsed_dates.empty:
                    col_entry["min"] = parsed_dates.min().strftime("%Y-%m-%d")
                    col_entry["max"] = parsed_dates.max().strftime("%Y-%m-%d")
            else:
                vc = non_null.astype(str).value_counts().head(3)
                col_entry["top_values"] = [
                    {"value": str(idx), "count": int(cnt)} for idx, cnt in vc.items()
                ]

        if missing_count > 0:
            warnings.append(
                f"Column '{col}' has {missing_count:,} missing value(s) ({missing_pct:.2f}%)."
            )

        columns_profile.append(col_entry)

    duplicate_rows = int(df.duplicated().sum())
    duplicate_pct = round((duplicate_rows / row_count) * 100, 2) if row_count > 0 else 0.0
    missing_pct_total = round((total_missing / total_cells) * 100, 2) if total_cells > 0 else 0.0

    if duplicate_rows > 0:
        warnings.append(f"{duplicate_rows:,} duplicate row(s) detected ({duplicate_pct:.2f}%).")
    if empty_columns:
        warnings.append(f"Empty column(s) with 100% missing values: {', '.join(empty_columns)}.")
    if constant_columns:
        warnings.append(
            f"Constant column(s) with only 1 unique value: {', '.join(constant_columns)}."
        )

    quality_status = "needs_review" if warnings else "passed"

    return {
        "dataset_id": dataset_id,
        "filename": filename,
        "file_size_bytes": file_size_bytes,
        "row_count": row_count,
        "column_count": column_count,
        "encoding": encoding,
        "delimiter": delimiter,
        "type_breakdown": {
            "numeric": type_counts.get("numeric", 0),
            "datetime": type_counts.get("datetime", 0),
            "categorical": type_counts.get("categorical", 0),
            "string": type_counts.get("string", 0),
            "boolean": type_counts.get("boolean", 0),
        },
        "quality": {
            "status": quality_status,
            "total_cells": total_cells,
            "missing_cells": total_missing,
            "missing_pct": missing_pct_total,
            "duplicate_rows": duplicate_rows,
            "duplicate_pct": duplicate_pct,
            "empty_columns": empty_columns,
            "constant_columns": constant_columns,
            "warnings": warnings,
        },
        "columns": columns_profile,
        "created_at": created_at,
    }


def read_stored_csv(csv_path: Path, encoding: str = "utf-8-sig", delimiter: str = ",") -> pd.DataFrame:
    """Load a stored CSV file from disk using its recorded encoding and delimiter."""
    df = pd.read_csv(
        csv_path,
        encoding=encoding,
        sep=delimiter,
        engine="python",
    )
    df.columns = _validate_and_clean_headers(list(df.columns))
    return df


def build_preview_payload(
    dataset_id: str,
    filename: str,
    csv_path: Path,
    encoding: str,
    delimiter: str,
    offset: int = 0,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return a paginated, JSON-safe slice of rows from a stored CSV file."""
    df = read_stored_csv(csv_path, encoding=encoding, delimiter=delimiter)
    total_rows = int(df.shape[0])
    total_columns = int(df.shape[1])
    columns = [str(col) for col in df.columns]

    sliced = df.iloc[offset : offset + limit]
    rows: List[Dict[str, Any]] = []
    for record in sliced.to_dict(orient="records"):
        rows.append({str(k): _to_json_safe(v) for k, v in record.items()})

    return {
        "dataset_id": dataset_id,
        "filename": filename,
        "total_rows": total_rows,
        "total_columns": total_columns,
        "offset": offset,
        "limit": limit,
        "columns": columns,
        "rows": rows,
    }
