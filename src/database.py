"""
Database layer for Auto-Reels Pipeline.
SQLite-based job queue with async support.
"""

import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import aiosqlite
import orjson

from .models import Job, JobStatus, QueueMessage, VideoMetadata, Scene, Highlight, Reel, TranscriptionSegment, WordTimestamp


# ============================================================
# Schema
# ============================================================

SCHEMA = """
-- Jobs table: main processing jobs
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    platform TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    priority INTEGER NOT NULL DEFAULT 0,
    metadata TEXT,  -- JSON
    downloaded_video_path TEXT,
    downloaded_audio_path TEXT,
    scenes TEXT,  -- JSON array
    highlights TEXT,  -- JSON array
    reels TEXT,  -- JSON array
    error TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    current_step TEXT,
    progress REAL NOT NULL DEFAULT 0.0,
    config_snapshot TEXT,  -- JSON
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_priority ON jobs(priority DESC, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);

-- Queue messages table: async processing steps
CREATE TABLE IF NOT EXISTS queue_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    step TEXT NOT NULL,
    payload TEXT,  -- JSON
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    processed_at TEXT,
    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_queue_job_step ON queue_messages(job_id, step);
CREATE INDEX IF NOT EXISTS idx_queue_pending ON queue_messages(processed_at IS NULL);

-- Processing logs for debugging
CREATE TABLE IF NOT EXISTS processing_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    step TEXT NOT NULL,
    level TEXT NOT NULL,  -- DEBUG, INFO, WARNING, ERROR
    message TEXT NOT NULL,
    details TEXT,  -- JSON
    created_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_logs_job ON processing_logs(job_id);
CREATE INDEX IF NOT EXISTS idx_logs_created ON processing_logs(created_at);

-- Statistics/metrics
CREATE TABLE IF NOT EXISTS daily_stats (
    date TEXT PRIMARY KEY,  -- YYYY-MM-DD
    jobs_total INTEGER NOT NULL DEFAULT 0,
    jobs_completed INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0,
    total_processing_time REAL NOT NULL DEFAULT 0.0,
    total_video_duration REAL NOT NULL DEFAULT 0.0,
    total_reels_created INTEGER NOT NULL DEFAULT 0,
    total_output_size INTEGER NOT NULL DEFAULT 0
);
"""


# ============================================================
# Database Manager
# ============================================================

class Database:
    """Async SQLite database manager for job queue."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._pool: Optional[aiosqlite.Connection] = None
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize database and create tables."""
        if self._initialized:
            return

        # Ensure directory exists
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        # Create connection
        self._pool = await aiosqlite.connect(self.db_path)
        self._pool.row_factory = aiosqlite.Row

        # Enable WAL mode for better concurrency
        await self._pool.execute("PRAGMA journal_mode=WAL")
        await self._pool.execute("PRAGMA synchronous=NORMAL")
        await self._pool.execute("PRAGMA cache_size=-32768")  # 32MB cache
        await self._pool.execute("PRAGMA temp_store=MEMORY")

        # Create schema
        await self._pool.executescript(SCHEMA)
        await self._pool.commit()

        self._initialized = True

    async def close(self) -> None:
        """Close database connection."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            self._initialized = False

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[aiosqlite.Connection, None]:
        """Context manager for database transactions."""
        if not self._initialized:
            await self.initialize()
        async with self._pool:  # aiosqlite connection acts as transaction context
            yield self._pool

    # ============================================================
    # Job Operations
    # ============================================================

    async def create_job(self, job: Job) -> Job:
        """Insert a new job."""
        async with self.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO jobs (
                    id, url, platform, status, priority, metadata,
                    downloaded_video_path, downloaded_audio_path,
                    scenes, highlights, reels, error, retry_count,
                    current_step, progress, config_snapshot,
                    created_at, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.id,
                    job.url,
                    job.platform.value,
                    job.status.value,
                    job.priority,
                    orjson.dumps(job.metadata.to_dict()) if job.metadata else None,
                    job.downloaded_video_path,
                    job.downloaded_audio_path,
                    orjson.dumps([s.to_dict() for s in job.scenes]).decode(),
                    orjson.dumps([h.to_dict() for h in job.highlights]).decode(),
                    orjson.dumps([r.to_dict() for r in job.reels]).decode(),
                    job.error,
                    job.retry_count,
                    job.current_step,
                    job.progress,
                    orjson.dumps(job.config_snapshot).decode(),
                    job.created_at.isoformat(),
                    job.started_at.isoformat() if job.started_at else None,
                    job.completed_at.isoformat() if job.completed_at else None,
                )
            )
            await conn.commit()
        return job

    async def get_job(self, job_id: str) -> Optional[Job]:
        """Get job by ID."""
        async with self.transaction() as conn:
            cursor = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
            row = await cursor.fetchone()
            if row:
                return self._row_to_job(row)
            return None

    async def update_job(self, job: Job) -> Job:
        """Update existing job."""
        async with self.transaction() as conn:
            await conn.execute(
                """
                UPDATE jobs SET
                    url = ?, platform = ?, status = ?, priority = ?,
                    metadata = ?, downloaded_video_path = ?, downloaded_audio_path = ?,
                    scenes = ?, highlights = ?, reels = ?, error = ?, retry_count = ?,
                    current_step = ?, progress = ?, config_snapshot = ?,
                    started_at = ?, completed_at = ?
                WHERE id = ?
                """,
                (
                    job.url,
                    job.platform.value,
                    job.status.value,
                    job.priority,
                    orjson.dumps(job.metadata.to_dict()) if job.metadata else None,
                    job.downloaded_video_path,
                    job.downloaded_audio_path,
                    orjson.dumps([s.to_dict() for s in job.scenes]).decode(),
                    orjson.dumps([h.to_dict() for h in job.highlights]).decode(),
                    orjson.dumps([r.to_dict() for r in job.reels]).decode(),
                    job.error,
                    job.retry_count,
                    job.current_step,
                    job.progress,
                    orjson.dumps(job.config_snapshot).decode(),
                    job.started_at.isoformat() if job.started_at else None,
                    job.completed_at.isoformat() if job.completed_at else None,
                    job.id,
                )
            )
            await conn.commit()
        return job

    async def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        current_step: Optional[str] = None,
        progress: Optional[float] = None,
        error: Optional[str] = None,
    ) -> bool:
        """Quick status update."""
        async with self.transaction() as conn:
            updates = ["status = ?"]
            params = [status.value]

            if current_step is not None:
                updates.append("current_step = ?")
                params.append(current_step)
            if progress is not None:
                updates.append("progress = ?")
                params.append(progress)
            if error is not None:
                updates.append("error = ?")
                params.append(error)
            if status == JobStatus.COMPLETED or status == JobStatus.FAILED:
                updates.append("completed_at = ?")
                params.append(datetime.now().isoformat())
            elif status == JobStatus.DOWNLOADING and not await self._has_started_at(job_id):
                updates.append("started_at = ?")
                params.append(datetime.now().isoformat())

            params.append(job_id)
            await conn.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE id = ?", params)
            await conn.commit()
        return True

    async def _has_started_at(self, job_id: str) -> bool:
        async with self.transaction() as conn:
            cursor = await conn.execute("SELECT started_at FROM jobs WHERE id = ?", (job_id,))
            row = await cursor.fetchone()
            return row and row["started_at"] is not None

    async def list_jobs(
        self,
        status: Optional[JobStatus] = None,
        limit: int = 100,
        offset: int = 0,
        order_by: str = "priority DESC, created_at ASC",
    ) -> List[Job]:
        """List jobs with optional filter."""
        async with self.transaction() as conn:
            query = f"SELECT * FROM jobs"
            params = []
            if status:
                query += " WHERE status = ?"
                params.append(status.value)
            query += f" ORDER BY {order_by} LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cursor = await conn.execute(query, params)
            rows = await cursor.fetchall()
            return [self._row_to_job(row) for row in rows]

    async def get_pending_jobs(self, limit: int = 10) -> List[Job]:
        """Get pending jobs ordered by priority."""
        return await self.list_jobs(status=JobStatus.PENDING, limit=limit)

    async def get_processing_jobs(self) -> List[Job]:
        """Get all jobs currently being processed."""
        statuses = [
            JobStatus.DOWNLOADING,
            JobStatus.DETECTING_SCENES,
            JobStatus.SEGMENTING,
            JobStatus.TRANSCRIBING,
            JobStatus.COMPOSING,
            JobStatus.UPLOADING,
        ]
        placeholders = ",".join("?" * len(statuses))
        async with self.transaction() as conn:
            cursor = await conn.execute(
                f"SELECT * FROM jobs WHERE status IN ({placeholders}) ORDER BY priority DESC",
                [s.value for s in statuses],
            )
            rows = await cursor.fetchall()
            return [self._row_to_job(row) for row in rows]

    async def delete_job(self, job_id: str) -> bool:
        """Delete job and related data."""
        async with self.transaction() as conn:
            await conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            await conn.execute("DELETE FROM queue_messages WHERE job_id = ?", (job_id,))
            await conn.execute("DELETE FROM processing_logs WHERE job_id = ?", (job_id,))
            await conn.commit()
        return True

    async def cleanup_old_jobs(self, days: int = 30) -> int:
        """Delete completed/failed jobs older than N days."""
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        async with self.transaction() as conn:
            cursor = await conn.execute(
                "DELETE FROM jobs WHERE status IN (?, ?) AND completed_at < ?",
                (JobStatus.COMPLETED.value, JobStatus.FAILED.value, cutoff),
            )
            await conn.commit()
            return cursor.rowcount

    def _row_to_job(self, row: aiosqlite.Row) -> Job:
        """Convert database row to Job object."""
        return Job(
            id=row["id"],
            url=row["url"],
            platform=row["platform"],
            status=JobStatus(row["status"]),
            priority=row["priority"],
            metadata=VideoMetadata.from_dict(orjson.loads(row["metadata"])) if row["metadata"] else None,
            downloaded_video_path=row["downloaded_video_path"] or "",
            downloaded_audio_path=row["downloaded_audio_path"] or "",
            scenes=[Scene.from_dict(s) for s in orjson.loads(row["scenes"])] if row["scenes"] else [],
            highlights=[Highlight.from_dict(h) for h in orjson.loads(row["highlights"])] if row["highlights"] else [],
            reels=[Reel.from_dict(r) for r in orjson.loads(row["reels"])] if row["reels"] else [],
            error=row["error"] or "",
            retry_count=row["retry_count"],
            current_step=row["current_step"] or "",
            progress=row["progress"] or 0.0,
            config_snapshot=orjson.loads(row["config_snapshot"]) if row["config_snapshot"] else {},
            created_at=datetime.fromisoformat(row["created_at"]),
            started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
            completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
        )

    # ============================================================
    # Queue Operations
    # ============================================================

    async def enqueue(self, message: QueueMessage) -> int:
        """Add message to processing queue."""
        async with self.transaction() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO queue_messages (job_id, step, payload, attempts, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    message.job_id,
                    message.step,
                    orjson.dumps(message.payload).decode(),
                    message.attempts,
                    message.created_at.isoformat(),
                )
            )
            await conn.commit()
            return cursor.lastrowid

    async def dequeue(self, steps: List[str], limit: int = 10) -> List[QueueMessage]:
        """Get next pending messages for given steps."""
        placeholders = ",".join("?" * len(steps))
        async with self.transaction() as conn:
            cursor = await conn.execute(
                f"""
                SELECT * FROM queue_messages
                WHERE step IN ({placeholders}) AND processed_at IS NULL
                ORDER BY created_at ASC
                LIMIT ?
                """,
                [*steps, limit],
            )
            rows = await cursor.fetchall()
            return [self._row_to_message(row) for row in rows]

    async def mark_processed(self, message_id: int) -> bool:
        """Mark message as processed."""
        async with self.transaction() as conn:
            await conn.execute(
                "UPDATE queue_messages SET processed_at = ? WHERE id = ?",
                (datetime.now().isoformat(), message_id),
            )
            await conn.commit()
        return True

    async def increment_attempts(self, message_id: int) -> bool:
        """Increment attempt counter."""
        async with self.transaction() as conn:
            await conn.execute(
                "UPDATE queue_messages SET attempts = attempts + 1 WHERE id = ?",
                (message_id,),
            )
            await conn.commit()
        return True

    def _row_to_message(self, row: aiosqlite.Row) -> QueueMessage:
        return QueueMessage(
            job_id=row["job_id"],
            step=row["step"],
            payload=orjson.loads(row["payload"]) if row["payload"] else {},
            attempts=row["attempts"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    # ============================================================
    # Logging
    # ============================================================

    async def log(
        self,
        job_id: str,
        step: str,
        level: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Add processing log entry."""
        async with self.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO processing_logs (job_id, step, level, message, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    step,
                    level.upper(),
                    message,
                    orjson.dumps(details).decode() if details else None,
                    datetime.now().isoformat(),
                )
            )
            await conn.commit()

    async def get_logs(self, job_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Get logs for a job."""
        async with self.transaction() as conn:
            cursor = await conn.execute(
                "SELECT * FROM processing_logs WHERE job_id = ? ORDER BY created_at DESC LIMIT ?",
                (job_id, limit),
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    # ============================================================
    # Statistics
    # ============================================================

    async def get_stats(self, days: int = 7) -> Dict[str, Any]:
        """Get processing statistics."""
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        async with self.transaction() as conn:
            # Overall counts
            cursor = await conn.execute(
                """
                SELECT
                    status,
                    COUNT(*) as count
                FROM jobs
                WHERE created_at >= ?
                GROUP BY status
                """,
                (cutoff,),
            )
            status_counts = {row["status"]: row["count"] for row in await cursor.fetchall()}

            # Completed jobs details
            cursor = await conn.execute(
                """
                SELECT
                    COUNT(*) as total,
                    AVG(julianday(completed_at) - julianday(started_at)) * 86400 as avg_processing_time,
                    SUM(metadata->>'$.duration') as total_video_duration,
                    SUM(json_array_length(reels)) as total_reels,
                    SUM(json_array_length(reels) * (json_extract(reels, '$[0].file_size'))) as total_output_size
                FROM jobs
                WHERE status = ? AND completed_at >= ?
                """,
                (JobStatus.COMPLETED.value, cutoff),
            )
            # Simpler query since JSON extraction is complex in SQLite
            cursor = await conn.execute(
                "SELECT COUNT(*) as total FROM jobs WHERE status = ? AND completed_at >= ?",
                (JobStatus.COMPLETED.value, cutoff),
            )
            completed = (await cursor.fetchone())["total"]

            return {
                "period_days": days,
                "status_counts": status_counts,
                "jobs_completed": completed,
                "jobs_pending": status_counts.get("pending", 0),
                "jobs_failed": status_counts.get("failed", 0),
            }

    async def record_daily_stats(self) -> None:
        """Record daily statistics (run via cron)."""
        today = datetime.now().strftime("%Y-%m-%d")
        stats = await self.get_stats(days=1)
        async with self.transaction() as conn:
            await conn.execute(
                """
                INSERT OR REPLACE INTO daily_stats (
                    date, jobs_total, jobs_completed, jobs_failed,
                    total_processing_time, total_video_duration,
                    total_reels_created, total_output_size
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    today,
                    sum(stats["status_counts"].values()),
                    stats["jobs_completed"],
                    stats["jobs_failed"],
                    0.0,  # Would need more complex query
                    0.0,
                    0,
                    0,
                )
            )
            await conn.commit()


# ============================================================
# Logging
# ============================================================

import logging

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("auto-reels")


# ============================================================
# Global Instance
# ============================================================

_db: Optional[Database] = None


async def get_database(db_path: Optional[str] = None) -> Database:
    """Get global database instance."""
    global _db
    if _db is None:
        from .config import get_config
        config = get_config()
        path = db_path or config.paths.db_path
        _db = Database(path)
        await _db.initialize()
    return _db


async def close_database() -> None:
    """Close global database."""
    global _db
    if _db:
        await _db.close()
        _db = None