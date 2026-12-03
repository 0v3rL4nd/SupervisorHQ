from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from typing import Optional
from zoneinfo import ZoneInfo

# Risale da src/core/db/connection.py fino alla root del progetto
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DB_PATH = os.getenv("SUPERVISOR_DB_PATH", os.path.join(BASE_DIR, "supervisorhq.db"))
TZ_ROME = ZoneInfo("Europe/Rome")


def get_connection() -> sqlite3.Connection:
    """Apre una connessione SQLite con WAL mode, busy_timeout (5s) e foreign_keys attivi."""
    db_file = os.getenv("SUPERVISOR_DB_PATH") or DB_PATH
    conn = sqlite3.connect(db_file, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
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