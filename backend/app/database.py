"""SQLite database initialization and connection helpers."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator

from app.config import get_settings


def _ensure_parent_dirs(db_path: Path, upload_dir: Path, reports_dir: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    upload_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_db(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row access by column name."""
    settings = get_settings()
    target_path = db_path or settings.resolved_db_path
    target_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(target_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Initialize core SQLite tables if they do not exist."""
    settings = get_settings()
    target_db = db_path or settings.resolved_db_path
    _ensure_parent_dirs(target_db, settings.resolved_upload_dir, settings.resolved_reports_dir)

    with get_db(target_db) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS datasets (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                row_count INTEGER NOT NULL DEFAULT 0,
                column_count INTEGER NOT NULL DEFAULT 0,
                profile_json TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS analyses (
                id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                conversation_id TEXT,
                question TEXT NOT NULL,
                plan_json TEXT,
                result_json TEXT,
                validation_status TEXT NOT NULL DEFAULT 'pending',
                validation_json TEXT,
                chart_json TEXT,
                insight_text TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                analysis_id TEXT,
                title TEXT NOT NULL,
                format TEXT NOT NULL DEFAULT 'pdf',
                status TEXT NOT NULL DEFAULT 'ready',
                sections_json TEXT,
                selected_operation_ids_json TEXT,
                pdf_path TEXT,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE,
                FOREIGN KEY (analysis_id) REFERENCES analyses(id) ON DELETE SET NULL
            );
            """
        )

        # Lightweight schema migration for existing SQLite databases created before conversations
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(analyses)").fetchall()
        }
        if "conversation_id" not in existing_cols:
            conn.execute("ALTER TABLE analyses ADD COLUMN conversation_id TEXT")

        # Migrate legacy reports table (which lacked dataset_id and had NOT NULL analysis_id)
        report_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(reports)").fetchall()
        }
        if "dataset_id" not in report_cols:
            conn.executescript(
                """
                PRAGMA foreign_keys = OFF;
                CREATE TABLE reports_v2 (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    analysis_id TEXT,
                    title TEXT NOT NULL,
                    format TEXT NOT NULL DEFAULT 'pdf',
                    status TEXT NOT NULL DEFAULT 'ready',
                    sections_json TEXT,
                    selected_operation_ids_json TEXT,
                    pdf_path TEXT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE,
                    FOREIGN KEY (analysis_id) REFERENCES analyses(id) ON DELETE SET NULL
                );
                INSERT INTO reports_v2 (id, dataset_id, analysis_id, title, format, status, content, created_at)
                SELECT r.id,
                       COALESCE(a.dataset_id, ''),
                       r.analysis_id,
                       r.title,
                       r.format,
                       'ready',
                       r.content,
                       r.created_at
                FROM reports r
                LEFT JOIN analyses a ON a.id = r.analysis_id
                WHERE a.dataset_id IS NOT NULL;
                DROP TABLE reports;
                ALTER TABLE reports_v2 RENAME TO reports;
                PRAGMA foreign_keys = ON;
                """
            )


def get_database_summary(db_path: Path | None = None) -> Dict[str, object]:
    """Verify SQLite connectivity and return real row counts."""
    with get_db(db_path) as conn:
        conn.execute("SELECT 1").fetchone()
        datasets_count = conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
        analyses_count = conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
        reports_count = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]

    return {
        "connected": True,
        "counts": {
            "datasets": datasets_count,
            "analyses": analyses_count,
            "reports": reports_count,
        },
    }
