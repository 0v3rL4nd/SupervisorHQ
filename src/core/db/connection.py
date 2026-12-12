from __future__ import annotations

import os
import sqlite3

from src.core.config import BASE_DIR, DEFAULT_DB_PATH, TZ_ROME

DB_PATH = DEFAULT_DB_PATH
_INITIAL_DB_PATH = DB_PATH
_INITIALIZING_DBS: set[str] = set()


def _open_raw_connection(db_file: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file, timeout=5.0)
    conn.row_factory = sqlite3.Row
    if db_file != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def get_connection() -> sqlite3.Connection:
    """
    Open a SQLite connection with WAL mode, 5s busy_timeout, and foreign_keys enabled.
    Auto-initializes newly created SQLite database files configured via DB_PATH or SUPERVISOR_DB_PATH.
    """
    if str(DB_PATH) != str(_INITIAL_DB_PATH):
        db_file = str(DB_PATH)
    else:
        db_file = os.getenv("SUPERVISOR_DB_PATH") or str(DB_PATH)

    conn = _open_raw_connection(db_file)

    if db_file != ":memory:" and db_file not in _INITIALIZING_DBS:
        has_dipendenti = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dipendenti'"
        ).fetchone()
        if not has_dipendenti:
            _INITIALIZING_DBS.add(db_file)
            try:
                from src.core.db.schema import inizializza_database

                inizializza_database()
            finally:
                _INITIALIZING_DBS.discard(db_file)

    return conn