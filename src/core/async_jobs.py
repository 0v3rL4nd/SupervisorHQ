from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from src.core.db.connection import TZ_ROME, get_connection

_JOB_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
_WORKER_STARTED = False
_WORKER_LOCK = threading.Lock()
_WAKE_EVENT = threading.Event()


def init_async_and_idempotency_tables(conn: sqlite3.Connection) -> None:
    """Crea le tabelle SQLite per la coda job asincroni e il registro Idempotency-Key."""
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

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS idempotency_keys (
            idem_key TEXT NOT NULL,
            endpoint_signature TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (idem_key, endpoint_signature)
        )
        """
    )


# ==============================================================================
# IDEMPOTENCY STORE (HTTP HEADER `Idempotency-Key`)
# ==============================================================================
def leggi_risposta_idempotente(idem_key: str, endpoint_signature: str) -> Optional[tuple[int, dict[str, Any]]]:
    """Restituisce (status_code, body_dict) se la chiave è già stata elaborata e non è scaduta."""
    key_clean = (idem_key or "").strip()
    if not key_clean:
        return None

    now_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")
    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
        conn.execute("DELETE FROM idempotency_keys WHERE expires_at <= ?", (now_iso,))
        row = conn.execute(
            """
            SELECT status_code, response_json
            FROM idempotency_keys
            WHERE idem_key = ? AND endpoint_signature = ?
            """,
            (key_clean, endpoint_signature),
        ).fetchone()
        conn.commit()
        if not row:
            return None
        return int(row["status_code"]), json.loads(row["response_json"] or "{}")


def salva_risposta_idempotente(
    idem_key: str,
    endpoint_signature: str,
    status_code: int,
    response_body: dict[str, Any],
    ttl_ore: int = 24,
) -> None:
    """Salva l'esito di una richiesta POST/PUT per replay deterministico."""
    key_clean = (idem_key or "").strip()
    if not key_clean:
        return

    now = datetime.now(TZ_ROME)
    now_iso = now.isoformat(timespec="seconds")
    exp_iso = (now + timedelta(hours=ttl_ore)).isoformat(timespec="seconds")
    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO idempotency_keys
                (idem_key, endpoint_signature, status_code, response_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                key_clean,
                endpoint_signature,
                int(status_code),
                json.dumps(response_body, ensure_ascii=False, default=str),
                now_iso,
                exp_iso,
            ),
        )
        conn.commit()


# ==============================================================================
# CODA ASINCRONA PERSISTENTE CON RETRY & EXPONENTIAL BACKOFF
# ==============================================================================
def registra_job_handler(job_type: str, handler_fn: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    _JOB_HANDLERS[job_type.strip().upper()] = handler_fn


def accoda_job(
    job_type: str,
    payload: dict[str, Any],
    created_by: str = "sistema",
    max_retries: int = 3,
) -> dict[str, Any]:
    """Inserisce un nuovo job asincrono su SQLite e sveglia il worker."""
    avvia_worker_job()
    jtype = job_type.strip().upper()
    job_id = f"JOB-{uuid.uuid4().hex[:10].upper()}"
    now_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")

    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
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
    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
        row = conn.execute("SELECT * FROM background_jobs WHERE job_id = ?", (job_id.strip(),)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        item["result"] = json.loads(item["result_json"]) if item.get("result_json") else None
        item.pop("result_json", None)
        return item


def lista_jobs(limite: int = 30) -> list[dict[str, Any]]:
    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
        rows = conn.execute(
            "SELECT * FROM background_jobs ORDER BY created_at DESC LIMIT ?",
            (limite,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["payload"] = json.loads(item.pop("payload_json") or "{}")
            item["result"] = json.loads(item["result_json"]) if item.get("result_json") else None
            item.pop("result_json", None)
            out.append(item)
        return out


def _processa_singolo_job() -> bool:
    """Estrae ed esegue il prossimo job PENDING pronto; restituisce True se ha lavorato un job."""
    now = datetime.now(TZ_ROME)
    now_iso = now.isoformat(timespec="seconds")

    with get_connection() as conn:
        init_async_and_idempotency_tables(conn)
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
        with get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = 'FAILED', error_msg = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (f"Nessun handler registrato per '{job_type}'.", datetime.now(TZ_ROME).isoformat(timespec="seconds"), job_id),
            )
            conn.commit()
        return True

    try:
        risultato = handler(payload)
        done_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")
        with get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = 'DONE', result_json = ?, error_msg = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (json.dumps(risultato, ensure_ascii=False, default=str), done_iso, job_id),
            )
            conn.commit()
    except Exception as exc:
        err_now = datetime.now(TZ_ROME)
        err_iso = err_now.isoformat(timespec="seconds")
        if attempts < max_retries:
            backoff_sec = 2 ** attempts
            next_iso = (err_now + timedelta(seconds=backoff_sec)).isoformat(timespec="seconds")
            stato_nuovo = "PENDING"
        else:
            next_iso = err_iso
            stato_nuovo = "FAILED"

        with get_connection() as conn:
            conn.execute(
                """
                UPDATE background_jobs
                SET status = ?, error_msg = ?, next_run_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (stato_nuovo, str(exc)[:500], next_iso, err_iso, job_id),
            )
            conn.commit()

    return True


def _worker_loop() -> None:
    while True:
        try:
            processed = _processa_singolo_job()
            if not processed:
                _WAKE_EVENT.wait(timeout=2.0)
                _WAKE_EVENT.clear()
        except Exception:
            time.sleep(2.0)


def avvia_worker_job() -> None:
    """Avvia in modo idempotente il thread worker daemon per la coda asincrona."""
    global _WORKER_STARTED
    with _WORKER_LOCK:
        if _WORKER_STARTED:
            return
        t = threading.Thread(target=_worker_loop, name="SupervisorHQ-JobWorker", daemon=True)
        t.start()
        _WORKER_STARTED = True