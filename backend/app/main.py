"""FastAPI entry point for Analytix AI."""

from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database import get_database_summary, init_db
from app.routers import analysis, history, profiling, report, upload


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database and storage directories on startup."""
    init_db()
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        description="Autonomous Data Analysis and Business Intelligence Platform",
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, HTTPException):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred."},
        )

    application.include_router(upload.router)
    application.include_router(profiling.router)
    application.include_router(analysis.router)
    application.include_router(report.router)
    application.include_router(history.router)

    @application.get("/health", tags=["System"])
    def health_check() -> Dict[str, Any]:
        """Return service and SQLite database health status."""
        db_summary = get_database_summary()
        return {
            "status": "ok",
            "app_name": settings.app_name,
            "environment": settings.environment,
            "database": "connected" if db_summary["connected"] else "disconnected",
            "counts": db_summary["counts"],
            "gemini_configured": settings.gemini_configured,
            "phase": "Phase 7 - Reports & Testing",
        }

    @application.get("/api/status", tags=["System"])
    def api_status() -> Dict[str, Any]:
        """Return backend capability and phase readiness for the frontend shell."""
        db_summary = get_database_summary()
        return {
            "status": "ok",
            "app_name": settings.app_name,
            "phase": "Phase 7 - Reports & Testing",
            "database": "connected" if db_summary["connected"] else "disconnected",
            "counts": db_summary["counts"],
            "gemini_configured": settings.gemini_configured,
            "modules": {
                "foundation": "ready",
                "dataset_management": "ready",
                "ai_planner": "ready" if settings.gemini_configured else "needs_api_key",
                "analysis_engine": "ready",
                "validation": "ready",
                "visualization": "ready",
                "reports_and_history": "ready",
            },
        }

    return application


app = create_app()
