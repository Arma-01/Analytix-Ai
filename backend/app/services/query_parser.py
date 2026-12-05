"""Natural-language query preprocessing, column matching, and dataset-grounded suggestions."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.schemas.analysis import QueryParseResult, TimeGranularity

WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
}

INTENT_PATTERNS = {
    "mean": (r"\b(average|avg|mean)\b",),
    "median": (r"\b(median|50th percentile)\b",),
    "mode": (r"\b(mode|most frequent|most common)\b",),
    "sum": (r"\b(sum|total|overall)\b",),
    "min": (r"\b(min|minimum|lowest|smallest|least)\b",),
    "max": (r"\b(max|maximum|highest|largest|greatest|biggest|most)\b",),
    "count": (r"\b(count|how many|number of|volume)\b",),
    "ranking": (r"\b(top|bottom|rank|ranking|best|worst)\b",),
    "trend": (r"\b(trend|over time|daily|weekly|monthly|quarterly|yearly|annual|time series)\b",),
    "correlation": (r"\b(correlat|relationship|association|versus|vs\.?)\b",),
    "distribution": (r"\b(distribut|histogram|spread|range|outlier|box plot)\b",),
    "comparison": (r"\b(compar|across|by|per|breakdown|group)\b",),
    "missing_values": (r"\b(missing|null|na|nan|blank|empty|incomplete)\b",),
    "schema": (r"\b(column names?|columns|schema|fields|data types?|structure)\b",),
    "filter": (r"\b(where|filter|greater than|less than|more than|above|below|between|only|equal)\b",),
    "records": (r"\b(list|show|display|rows|records|entries|employees|orders)\b",),
}


class QueryParseError(ValueError):
    """Raised when a user natural-language query is empty or invalid."""


def _normalize_identifier(text: str) -> str:
    """Normalize column names or phrases for fuzzy boundary-aware matching."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def clean_question(raw_question: str) -> str:
    """Strip control characters and collapse excessive whitespace."""
    if not raw_question or not isinstance(raw_question, str):
        raise QueryParseError("Please enter a natural-language question about the dataset.")
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", raw_question)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) < 2:
        raise QueryParseError("Question is too short. Please ask a descriptive analytical question.")
    return cleaned


def _extract_requested_limit(lowered: str) -> Optional[int]:
    """Detect explicit top-N / bottom-N limits such as 'top 5' or 'top five'."""
    digit_match = re.search(r"\b(?:top|bottom|first|last)\s+(\d{1,3})\b", lowered)
    if digit_match:
        val = int(digit_match.group(1))
        return max(1, min(val, 500))

    word_match = re.search(
        r"\b(?:top|bottom|first|last)\s+(" + "|".join(WORD_NUMBERS.keys()) + r")\b",
        lowered,
    )
    if word_match:
        return WORD_NUMBERS[word_match.group(1)]

    return None


def _extract_time_granularity(lowered: str) -> Optional[TimeGranularity]:
    """Detect explicit time grouping hints in the question."""
    if re.search(r"\b(daily|per day|by day)\b", lowered):
        return "day"
    if re.search(r"\b(weekly|per week|by week)\b", lowered):
        return "week"
    if re.search(r"\b(monthly|per month|by month)\b", lowered):
        return "month"
    if re.search(r"\b(quarterly|per quarter|by quarter)\b", lowered):
        return "quarter"
    if re.search(r"\b(yearly|annual|annually|per year|by year)\b", lowered):
        return "year"
    return None


def _match_columns(cleaned: str, profile: Dict[str, Any]) -> List[str]:
    """Match dataset column names referenced directly or with spaces/underscores."""
    norm_question = f" {_normalize_identifier(cleaned)} "
    lowered_question = cleaned.lower()
    matched: List[str] = []

    for col in profile.get("columns", []):
        col_name = col.get("name", "")
        if not col_name:
            continue
        norm_col = _normalize_identifier(col_name)
        exact_hit = col_name.lower() in lowered_question
        phrase_hit = bool(norm_col) and f" {norm_col} " in norm_question
        if exact_hit or phrase_hit:
            matched.append(col_name)

    return matched


def parse_user_question(question: str, profile: Dict[str, Any]) -> QueryParseResult:
    """Clean a natural-language question and extract deterministic hints grounded in profile."""
    cleaned = clean_question(question)
    lowered = cleaned.lower()

    detected_intents: List[str] = []
    for intent, patterns in INTENT_PATTERNS.items():
        if any(re.search(pat, lowered) for pat in patterns):
            detected_intents.append(intent)

    matched_columns = _match_columns(cleaned, profile)
    requested_limit = _extract_requested_limit(lowered)
    time_granularity_hint = _extract_time_granularity(lowered)

    return QueryParseResult(
        cleaned_question=cleaned,
        detected_intents=detected_intents,
        matched_columns=matched_columns,
        requested_limit=requested_limit,
        time_granularity_hint=time_granularity_hint,
    )


def generate_suggested_questions(profile: Dict[str, Any]) -> List[str]:
    """Build up to 5 dataset-specific suggested questions from the automated column profile."""
    columns = profile.get("columns", [])
    numeric_cols = [c["name"] for c in columns if c.get("inferred_type") == "numeric"]
    categorical_cols = [
        c["name"]
        for c in columns
        if c.get("inferred_type") in ("categorical", "boolean")
    ]
    datetime_cols = [c["name"] for c in columns if c.get("inferred_type") == "datetime"]
    string_cols = [c["name"] for c in columns if c.get("inferred_type") == "string"]

    group_candidates = categorical_cols or string_cols
    suggestions: List[str] = []

    if numeric_cols:
        num = numeric_cols[0]
        suggestions.append(f"What is the average {num}?")
        if group_candidates:
            cat = group_candidates[0]
            suggestions.append(f"Which {cat} has the highest total {num}?")
            suggestions.append(f"Compare total {num} across {cat}")
        if len(group_candidates) > 1:
            suggestions.append(f"Find the top 5 {group_candidates[1]} by {num}")
        elif group_candidates:
            suggestions.append(f"Find the top 5 {group_candidates[0]} by average {num}")
        if datetime_cols:
            suggestions.append(f"Show monthly {num} trends over {datetime_cols[0]}")
        elif len(numeric_cols) > 1:
            suggestions.append(f"What is the correlation between {numeric_cols[0]} and {numeric_cols[1]}?")
        else:
            suggestions.append(f"What is the distribution of {num}?")
    else:
        if group_candidates:
            cat = group_candidates[0]
            suggestions.append(f"Count records grouped by {cat}")
            suggestions.append(f"Find the top 5 most frequent {cat} values")
        if datetime_cols:
            suggestions.append(f"Show monthly record counts over {datetime_cols[0]}")
        suggestions.append("How many total records are in this dataset?")

    # Preserve order while removing any accidental duplicates
    deduped: List[str] = []
    for item in suggestions:
        if item not in deduped:
            deduped.append(item)
    return deduped[:5]
