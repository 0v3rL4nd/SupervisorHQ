"""Persistent SQLite background job queue with retry, exponential backoff, and graceful shutdown."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from src.core.config import TZ_ROME
from src.core.db import connection as db_conn

_JOB_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
_WORKER_THREAD: threading.Thread | None = None
_WORKER_LOCK = threading.Lock()
_WAKE_EVENT = threading.Event()
_STOP_EVENT = threading.Event()


def init_jobs_table(conn: sqlite3.Connection) -> None:
    """Ensure the `background_jobs` table and its status index exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS background_jobs (
            job_id TEXT PRIMARY KEY,
            job_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            payload_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT,
            error_msg TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_retries INTEGER NOT NULL DEFAULT 3,
            next_run_at TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bg_jobs_status ON background_jobs(status, next_run_at)")


def _deserialize_job_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json") or "{}")
    item["result"] = json.loads(item["result_json"]) if item.get("result_json") else None
    item.pop("result_json", None)
    return item


def registra_job_handler(job_type: str, handler_fn: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    """Register a synchronous handler callable for a background job type."""
    _JOB_HANDLERS[job_type.strip().upper()] = handler_fn


def accoda_job(
    job_type: str,
    payload: dict[str, Any],
    created_by: str = "sistema",
    max_retries: int = 3,
) -> dict[str, Any]:
    """Enqueue a persistent background job in SQLite and wake the worker thread."""
    avvia_worker_job()
    jtype = job_type.strip().upper()
    job_id = f"JOB-{uuid.uuid4().hex[:10].upper()}"
    now_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")

    with db_conn.get_connection() as conn:
        init_jobs_table(conn)
        conn.execute(
            """
            INSERT INTO background_jobs
                (job_id, job_type, status, payload_json, attempts, max_retries, next_run_at, created_by, created_at, updated_at)
            VALUES (?, ?, 'PENDING', ?, 0, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                jtype,
                json.dumps(payload, ensure_ascii=False, default=str),
                int(max_retries),
                now_iso,
                created_by,
                now_iso,
                now_iso,
            ),
        )
        conn.commit()

    _WAKE_EVENT.set()
    return {
        "job_id": job_id,
        "job_type": jtype,
        "status": "PENDING",
        "created_by": created_by,
        "created_at": now_iso,
    }


def ottieni_job(job_id: str) -> Optional[dict[str, Any]]:
    """Fetch a single job by ID."""
    with db_conn.get_connection() as conn:
        init_jobs_table(conn)
        row = conn.execute("SELECT * FROM background_jobs WHERE job_id = ?", (job_id.strip(),)).fetchone()
        if not row:
            return None
        return _deserialize_job_row(row)


def lista_jobs(limite: int = 30) -> list[dict[str, Any]]:
    """Return the most recently created background jobs."""
    with db_conn.get_connection() as conn:
        init_jobs_table(conn)
        rows = conn.execute(
            "SELECT * FROM background_jobs ORDER BY created_at DESC LIMIT ?",
            (limite,),
        ).fetchall()
        return [_deserialize_job_row(r) for r in rows]


def _processa_singolo_job() -> bool:
    """Claim and execute the next ready PENDING job. Return True if a job was processed."""
    now = datetime.now(TZ_ROME)
    now_iso = now.isoformat(timespec="seconds")

    with db_conn.get_connection() as conn:
        init_jobs_table(conn)
        row = conn.execute(
            """
            SELECT job_id, job_type, payload_json, attempts, max_retries
            FROM background_jobs
            WHERE status = 'PENDING' AND next_run_at <= ?
            ORDER BY created_at ASC
            LIMIT 1
            """,
            (now_iso,),
        ).fetchone()
        if not row:
            return False

        job_id = row["job_id"]
        cur = conn.execute(
            """
            UPDATE background_jobs
            SET status = 'RUNNING', attempts = attempts + 1, updated_at = ?
            WHERE job_id = ? AND status = 'PENDING'
            """,
            (now_iso, job_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return False

    job_type = row["job_type"]
    attempts = int(row["attempts"]) + 1
    max_retries = int(row["max_retries"])
    payload = json.loads(row["payload_json"] or "{}")

    handler = _JOB_HANDLERS.get(job_type)
    if not handler:
        with db_conn.get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = 'FAILED', error_msg = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (
                    f"Nessun handler registrato per '{job_type}'.",
                    datetime.now(TZ_ROME).isoformat(timespec="seconds"),
                    job_id,
                ),
            )
            conn.commit()
        return True

    try:
        result = handler(payload)
        done_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")
        with db_conn.get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = 'DONE', result_json = ?, error_msg = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (json.dumps(result, ensure_ascii=False, default=str), done_iso, job_id),
            )
            conn.commit()
    except Exception as exc:
        err_now = datetime.now(TZ_ROME)
        err_iso = err_now.isoformat(timespec="seconds")
        if attempts < max_retries:
            backoff_sec = 2 ** attempts
            next_iso = (err_now + timedelta(seconds=backoff_sec)).isoformat(timespec="seconds")
            next_status = "PENDING"
        else:
            next_iso = err_iso
            next_status = "FAILED"

        with db_conn.get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = ?, error_msg = ?, next_run_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (next_status, str(exc)[:500], next_iso, err_iso, job_id),
            )
            conn.commit()

    return True


def _worker_loop() -> None:
    while not _STOP_EVENT.is_set():
        try:
            processed = _processa_singolo_job()
            if not processed:
                _WAKE_EVENT.wait(timeout=2.0)
                _WAKE_EVENT.clear()
        except Exception:
            if _STOP_EVENT.wait(timeout=2.0):
                break


def avvia_worker_job() -> None:
    """Idempotently start the background daemon worker thread."""
    global _WORKER_THREAD
    with _WORKER_LOCK:
        if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
            return
        _STOP_EVENT.clear()
        thread = threading.Thread(target=_worker_loop, name="SupervisorHQ-JobWorker", daemon=True)
        thread.start()
        _WORKER_THREAD = thread


def stop_worker_job(timeout: float = 2.0) -> None:
    """Signal the background worker thread to stop cleanly (invoked on FastAPI shutdown)."""
    global _WORKER_THREAD
    with _WORKER_LOCK:
        thread = _WORKER_THREAD
        if thread is None:
            return
        _STOP_EVENT.set()
        _WAKE_EVENT.set()
    if thread.is_alive():
        thread.join(timeout=timeout)
    with _WORKER_LOCK:
        if _WORKER_THREAD is thread and not thread.is_alive():
            _WORKER_THREAD = None
