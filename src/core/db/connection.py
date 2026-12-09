from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import sys
from typing import Optional
from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DB_PATH = os.getenv("SUPERVISOR_DB_PATH", os.path.join(BASE_DIR, "supervisorhq.db"))
_INITIAL_DB_PATH = DB_PATH
_INITIALIZING_DBS: set[str] = set()
TZ_ROME = ZoneInfo("Europe/Rome")


def _apri_connessione_grezza(db_file: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file, timeout=5.0)
    conn.row_factory = sqlite3.Row
    if db_file != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def get_connection() -> sqlite3.Connection:
    """
    Apre una connessione SQLite con WAL mode, busy_timeout (5s) e foreign_keys attivi,
    propagando eventuali monkeypatch applicati sulla facade `src.core.database` e
    auto-inizializzando nuovi file SQLite creati via `SUPERVISOR_DB_PATH`.
    """
    db_facade = sys.modules.get("src.core.database")
    if db_facade is not None:
        facade_conn_fn = getattr(db_facade, "get_connection", None)
        if callable(facade_conn_fn) and facade_conn_fn is not get_connection:
            return facade_conn_fn()

    facade_db_path = getattr(db_facade, "DB_PATH", None) if db_facade is not None else None
    if facade_db_path and str(facade_db_path) != str(_INITIAL_DB_PATH):
        db_file = str(facade_db_path)
    elif str(DB_PATH) != str(_INITIAL_DB_PATH):
        db_file = str(DB_PATH)
    else:
        db_file = os.getenv("SUPERVISOR_DB_PATH") or str(DB_PATH)

    conn = _apri_connessione_grezza(db_file)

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


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Genera un hash PBKDF2-HMAC-SHA256 con salt casuale (100.000 iterazioni)."""
    if salt is None:
        salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verifica_password(password: str, password_hash: str) -> bool:
    """Verifica la password in tempo costante per prevenire timing attack."""
    try:
        salt, _ = password_hash.split("$")
        return hmac.compare_digest(hash_password(password, salt), password_hash)
    except ValueError:
        return False


def normalizza_ruolo_db(ruolo: str | None) -> str:
    """Normalizza i ruoli salvati su DB sui 3 valori canonici: admin, manager, operatore."""
    raw = (ruolo or "").strip()
    if raw.upper().startswith("ROLE_"):
        raw = raw[5:]
    val = raw.strip().lower()
    return val if val in {"admin", "manager", "operatore"} else "operatore"