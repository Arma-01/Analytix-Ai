"""Compatibility wrapper re-exporting Phase 6 visualization & explanation builders."""

from app.services.visualizer import (
    build_chart_payload,
    build_grounded_insights,
    build_result_explanation,
)

__all__ = [
    "build_chart_payload",
    "build_grounded_insights",
    "build_result_explanation",
]
